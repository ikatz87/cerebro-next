"""Transfer the pinned PORT-3 runtime and sealed PORT-4 bundles for disposable Pi acceptance."""

import argparse
from collections.abc import Callable
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
from uuid import uuid4

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import multiarch_bundle as release  # noqa: E402
import port4_pi_remote as receiver  # noqa: E402


PROJECT = Path(__file__).resolve().parents[1]
COMMIT = "67a5f80c53fe35bf972bf4ed7beebc7b6b67a209"
RUNTIME = (PROJECT / ".artifacts/arm64-runtime-verification/20261124-cpython-3.12.16"
           / "cpython-3.12.16+20261124-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz")
RELEASE = PROJECT / f".artifacts/port4/releases/ng-{COMMIT}"
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=10", "-o", "UpdateHostKeys=no",
               "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3"]


def validate_local(runtime=RUNTIME, bundles=RELEASE):
    receiver.regular(runtime)
    if receiver.sha(runtime) != receiver.RUNTIME_SHA:
        raise ValueError("The exact verified PORT-3 runtime is missing or corrupted")
    records = [release.verify(bundles / name, digest) for name, digest in receiver.BUNDLE_SHAS.items()]
    if any(record["source_commit"] != COMMIT for record in records):
        raise ValueError("Unexpected PORT-4 source identity")
    if len({record["wheel_sha256"] for record in records}) != 1:
        raise ValueError("Application wheels differ across architectures")


def copy_snapshot(source, destination):
    copied = release.installer._copy_regular(source, destination)
    Path(destination).chmod(Path(source).lstat().st_mode & 0o700)
    return copied


def package(destination):
    """Create a transport envelope; never rebuild or modify a release artifact."""
    payload = destination / "payload"
    payload.mkdir(mode=0o700)
    runtime = payload / "runtime.tar.gz"
    release.installer._copy_regular(RUNTIME, runtime)
    for name in receiver.BUNDLE_SHAS:
        shutil.copytree(RELEASE / name, payload / "release" / name, symlinks=True,
                        copy_function=copy_snapshot)
    # Revalidate the private snapshot, so the archive cannot contain unchecked source changes.
    validate_local(runtime, payload / "release")
    archive = destination / "payload.tar.gz"
    with tarfile.open(archive, "w:gz") as stream:
        stream.add(payload, arcname="payload")
    return archive, receiver.sha(archive)


@dataclass(frozen=True)
class TransportPlan:
    validate: Callable
    package: Callable
    label: str = "PORT-4"
    evidence_directory: str = ".artifacts/port4/pi-acceptance"
    run_action: str = "run"
    result_prefix: str = "PORT4_RESULT "
    transfer_timeout: int = 300
    run_timeout: int = 1200


def command(arguments, *, payload=None, stdout=None, stderr=None, timeout=60):
    child = subprocess.Popen(arguments, stdin=subprocess.PIPE if payload is not None else subprocess.DEVNULL,
                             stdout=stdout, stderr=stderr, start_new_session=True)
    try:
        child.communicate(input=payload, timeout=timeout)
        return child.returncode
    finally:
        if child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()


def ssh(host, action):
    return ["ssh", *SSH_OPTIONS, "--", host,
            shlex.join(["/usr/bin/python3", "-I", "-B", "-", *action])]


def perform(host, *, check_only=False, plan=None):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*", host):
        raise ValueError("Use user@hostname or user@IPv4 without SSH options")
    plan = plan or TransportPlan(validate_local, package)
    token = uuid4().hex
    evidence = PROJECT / plan.evidence_directory / token
    evidence.mkdir(mode=0o700, parents=True)
    status = {"host": host, "run_id": token, "local_integrity": False, "archive_sha256": None,
              "scp_exit": None, "ssh_exit": None, "remote_result": None, "cleanup_exit": None,
              "remote_directory": None, "exit_status": 1, "error": None, "check_only": check_only, "scope": plan.label}
    helper = (PROJECT / "scripts/port4_pi_remote.py").read_bytes()
    created = False

    def invoke(stage, arguments, *, payload=None, timeout=60):
        with (evidence / f"{stage}.stdout.log").open("wb") as stdout, (evidence / f"{stage}.stderr.log").open("wb") as stderr:
            return command(arguments, payload=payload, stdout=stdout, stderr=stderr, timeout=timeout)

    print("EVIDENCE " + str(evidence), flush=True)
    try:
        plan.validate()
        status["local_integrity"] = True
        print("PASS local " + plan.label + " sealed artifact integrity", flush=True)
        with tempfile.TemporaryDirectory(prefix=".transport-", dir=evidence) as temporary:
            archive, digest = plan.package(Path(temporary))
            status["archive_sha256"] = digest
            if check_only:
                status["exit_status"] = 0
            else:
                # Cleanup by the unique identity also covers loss of the create response.
                created = True
                if invoke("create", ssh(host, ["create", token]), payload=helper, timeout=30):
                    raise RuntimeError("Remote disposable directory creation failed")
                remote = (evidence / "create.stdout.log").read_text().strip()
                if (not receiver.ROOT_PATTERN.fullmatch(remote)
                        or not Path(remote).name.startswith("cerebro-port4-" + token + "-")):
                    raise RuntimeError("SSH returned an unrecognized disposable directory")
                status["remote_directory"] = remote
                print("TRANSFER " + remote, flush=True)
                status["scp_exit"] = invoke("transfer", ["scp", *SSH_OPTIONS, "--", str(archive),
                                                           f"{host}:{remote}/payload.tar.gz"], timeout=plan.transfer_timeout)
                if status["scp_exit"] != 0:
                    raise RuntimeError("SCP transfer failed")
                print("RUN independent " + plan.label + " acceptance", flush=True)
                status["ssh_exit"] = invoke("acceptance", ssh(host, [plan.run_action, remote, token, digest]),
                                            payload=helper, timeout=plan.run_timeout)
                lines = (evidence / "acceptance.stdout.log").read_text(errors="replace").splitlines()
                results = [json.loads(line[len(plan.result_prefix):]) for line in lines if line.startswith(plan.result_prefix)]
                if len(results) != 1:
                    raise RuntimeError("Missing unambiguous remote acceptance result")
                status["remote_result"] = results[0]
                if (status["ssh_exit"] != 0 or results[0]["acceptance_exit"] != 0
                        or not results[0]["cleanup"] or results[0]["error"] is not None):
                    raise RuntimeError("Remote acceptance or disposable cleanup failed")
                status["exit_status"] = 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        status["error"] = f"{type(error).__name__}: {error}"
        status["exit_status"] = 1
    finally:
        if created:
            try:
                status["cleanup_exit"] = invoke("cleanup", ssh(host, ["cleanup-token", token]),
                                                payload=helper, timeout=30)
                if status["cleanup_exit"] != 0:
                    status["error"] = "Remote disposable cleanup could not be confirmed; inspect cleanup.stderr.log"
                    status["exit_status"] = 1
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                status["error"] = f"Remote cleanup could not be confirmed: {error}"
                status["exit_status"] = 1
        (evidence / "status.json").write_text(json.dumps(status, sort_keys=True, indent=2) + "\n")
    print("CHECK PASS" if check_only and status["exit_status"] == 0
          else "OVERALL PASS" if status["exit_status"] == 0 else "OVERALL FAIL", flush=True)
    if status["error"]:
        print(status["error"], file=sys.stderr, flush=True)
    print("STATUS " + str(evidence / "status.json"), flush=True)
    return status["exit_status"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="micasa@100.87.152.94")
    parser.add_argument("--check", action="store_true", help="Verify and package locally without opening SSH connections.")
    args = parser.parse_args()
    os.umask(0o077)

    def interrupted(signum, frame):
        raise KeyboardInterrupt(f"Interrupted by signal {signum}")

    for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, interrupted)
    try:
        return perform(args.host, check_only=args.check)
    except (OSError, ValueError) as error:
        print(f"PORT-4 transport failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
