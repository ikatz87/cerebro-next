#!/usr/bin/env python3
"""Run bounded, rootless-only Hermes integration operations; no host mounts."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

IMAGE = "localhost/cerebro-hermes-lab:0.22.2-d923a5eb487a"
BASE = "docker.io/library/python@sha256:608322fe51a9b889eee5ed6015c854e77dc44d00c116435f56b69bf6f14c88f4"
ROOT = Path(__file__).resolve().parent
LABEL = "io.cerebro.hermes-lab=true"
ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(Path.home()),
       "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", "LANG": "C.UTF-8"}


def podman(*args, capture=True):
    return subprocess.run(["podman", *args], env=ENV, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None)


def rootless():
    if os.geteuid() == 0:
        raise ValueError("Run as an ordinary user, never sudo.")
    info = json.loads(podman("info", "--format", "json").stdout)
    if info["host"]["security"]["rootless"] is not True:
        raise ValueError("Rootless Podman is required.")


def run(args):
    fixtures = ROOT / "fixtures"
    if not (fixtures / "runtime_test.py").is_file():
        raise ValueError("Prepare the explicit runtime fixture first.")
    if ({path.name for path in fixtures.iterdir()} != {"runtime_test.py", "inventory.py"}
            or any(path.is_symlink() or not path.is_file() for path in fixtures.iterdir())):
        raise ValueError("Fixture transfer must contain only the two reviewed Python files.")
    candidate = args.candidate.resolve(strict=True)
    metadata = json.loads((candidate / "candidate.json").read_text())
    if candidate.name != metadata["candidate"]:
        raise ValueError("Candidate directory and manifest disagree.")
    # The standalone release verifier rejects symlinks and unexpected bundle files.
    sys.dont_write_bytecode = True
    # This trusted verifier is staged from scripts/next_install.py, not imported
    # from the candidate under test. Verification never writes into a bundle.
    import next_install
    digest = hashlib.sha256((candidate / "SHA256SUMS").read_bytes()).hexdigest()
    next_install.verify_bundle(candidate, digest)
    name = f"cerebro-hermes-lab-{time.time_ns()}"
    evidence = ROOT / "evidence" / name
    evidence.mkdir(mode=0o700, parents=True)
    command = ["create", "--name", name, "--label", LABEL, "--pull=never",
               "--network=none", "--http-proxy=false", "--pid=private", "--ipc=private", "--read-only",
               "--cap-drop=all", "--security-opt=no-new-privileges",
               "--pids-limit=256", "--memory=2g", "--cpus=2",
               "--tmpfs=/lab:rw,nosuid,nodev,mode=1777,size=2g",
               "--tmpfs=/tmp:rw,nosuid,nodev,mode=1777,size=512m",
               IMAGE, args.mode, "--bundle", "/fixtures/candidate", "--sha256", digest]
    podman(*command)
    try:
        inspection = json.loads(podman("inspect", name).stdout)[0]
        config = inspection["HostConfig"]
        assert config["NetworkMode"] == "none" and config["Privileged"] is False
        assert config["PidMode"] == "private" and config["IpcMode"] == "private"
        assert config["ReadonlyRootfs"] is True and not config.get("Binds")
        assert "no-new-privileges" in config["SecurityOpt"]
        assert not inspection.get("Mounts")
        (evidence / "isolation.json").write_text(json.dumps(inspection, indent=2) + "\n")
        (evidence / "image.json").write_text(podman("image", "inspect", IMAGE).stdout)
        (evidence / "fixtures.json").write_text(json.dumps({
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in [ROOT / "lab.py", ROOT / "build/Containerfile", *sorted(fixtures.iterdir())]
        }, indent=2) + "\n")
        podman("cp", str(fixtures) + "/.", name + ":/fixtures")
        podman("cp", str(candidate), name + ":/fixtures/candidate")
        # Selected pinned upstream source is evidence for CLI compatibility only.
        upstream = evidence / "upstream"
        upstream.mkdir()
        for source in ("hermes_cli/config.py", "hermes_cli/config_section_guard.py",
                       "hermes_cli/cli_init_mixin.py", "hermes_cli/cli_agent_setup_mixin.py",
                       "hermes_cli/plugins_cmd.py", "hermes_cli/plugins_cmd_install.py",
                       "hermes_cli/plugins_admission.py", "pm/cli.py", "pm/paths.py", "pm/config.py",
                       "pm/install.py", "pm/__init__.py",
                       "hermes_cli/main.py", "hermes_cli/tools_config.py",
                       "hermes_cli/plugins.py", "hermes_cli/pm.py", "hermes_cli/profiles.py",
                       "tools/__init__.py", "tools/registry.py", "tools/tool_search.py",
                       "tools/tool_search/config.py", "model_tools.py", "toolsets.py", "cli.py"):
            result = subprocess.run(["podman", "cp", f"{name}:/opt/lab-seed/hermes/{source}",
                                     str(upstream / source.replace("/", "_"))], env=ENV,
                                    text=True, capture_output=True)
            if result.returncode:
                (upstream / "unavailable.txt").open("a").write(source + "\n")
        with (evidence / "runtime.log").open("w") as stream:
            result = subprocess.run(["podman", "start", "--attach", name], env=ENV,
                                    stdout=stream, stderr=subprocess.STDOUT, text=True)
        print((evidence / "runtime.log").read_text(), end="")
        status = json.loads(podman("inspect", name).stdout)[0]["State"]["ExitCode"]
        (evidence / "result.json").write_text(json.dumps({
            "candidate": metadata, "sha256": digest, "mode": args.mode,
            "exit_code": status, "attach_exit_code": result.returncode,
        }, indent=2) + "\n")
        print(f"Evidence: {evidence}")
        if status or result.returncode:
            raise SystemExit(status or result.returncode)
    finally:
        podman("rm", name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("build")
    test = commands.add_parser("run")
    test.add_argument("--candidate", required=True, type=Path)
    test.add_argument("--mode", choices=("probe", "reproduce", "lifecycle", "session"), default="lifecycle")
    commands.add_parser("reset")
    commands.add_parser("remove")
    args = parser.parse_args()
    rootless()
    if args.operation == "build":
        (ROOT / "evidence/build-help.txt").write_text(podman("build", "--help").stdout)
        podman("build", "--cap-drop=all", "--security-opt=no-new-privileges",
               "--network=slirp4netns:allow_host_loopback=false", "--pid=container", "--ipc=container",
               "--http-proxy=false",
               "--label", LABEL, "--tag", IMAGE, "--file", str(ROOT / "build/Containerfile"),
               str(ROOT / "build"), capture=False)
        (ROOT / "evidence/base-image.json").write_text(
            podman("image", "inspect", BASE).stdout)
    elif args.operation == "run":
        run(args)
    else:
        # Reset only this lab's stopped containers; never prune shared Podman state.
        containers = json.loads(podman("ps", "--all", "--filter", f"label={LABEL}", "--format", "json").stdout)
        for item in containers:
            if item["State"] == "running":
                raise ValueError("A lab container is running; refuse removal.")
        for item in containers:
            podman("rm", item["Id"])
        if args.operation == "remove":
            podman("rmi", IMAGE)
        print("Disposable containers removed; evidence and release artifacts preserved.")


if __name__ == "__main__":
    main()
