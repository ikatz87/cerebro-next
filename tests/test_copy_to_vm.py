"""Verify explicit legacy Next transfer through the root dispatcher using local SSH/SCP substitutes."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
VM_PARENT = "/home/ilija/profiles/ilija/cerebro_next"
SOURCE_COMMIT = "a" * 40
CANDIDATE = f"ng-{SOURCE_COMMIT}"


@dataclass
class Transfer:
    project: Path
    bundle: Path
    remote: Path
    log: Path
    env: dict

    def invoke(self, *args, **overrides):
        return subprocess.run(
            ["sh", self.project / "copy_to_vm.sh", "--legacy-next", *args], cwd=self.remote.parent.parent,
            env={**self.env, **overrides}, text=True, capture_output=True, timeout=10,
        )

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def checksums(self):
        contents = []
        for file in sorted(path for path in self.bundle.rglob("*") if path.is_file() and path.name != "SHA256SUMS"):
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            contents.append(f"{digest}  {file.relative_to(self.bundle).as_posix()}")
        payload = ("\n".join(contents) + "\n").encode("ascii")
        (self.bundle / "SHA256SUMS").write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        pointer = self.bundle.parent.parent / "current.json"
        pointer.write_text(json.dumps({"candidate": CANDIDATE, "sha256": digest}))
        pointer.chmod(0o600)
        return digest


@pytest.fixture
def transfer(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    shutil.copyfile(ROOT / "copy_to_vm.sh", project / "copy_to_vm.sh")
    scripts = project / "scripts"
    scripts.mkdir()
    for name in ("vm_delivery.py", "multiarch_bundle.py", "private_runtime.py",
                 "next_candidate.py", "next_install.py", "publish_vm_bundle.py"):
        shutil.copyfile(ROOT / "scripts" / name, scripts / name)
    artifacts = project / ".artifacts/next"
    artifacts.mkdir(parents=True, mode=0o700)
    (artifacts / "candidates").mkdir(mode=0o700)
    bundle = artifacts / "candidates" / CANDIDATE
    bundle.mkdir(mode=0o700)
    (bundle / "wheels").mkdir()
    wheel = "cerebro_next-0.4.28-py3-none-any.whl"
    (bundle / "wheels" / wheel).write_text("wheel")
    wheel_hash = hashlib.sha256(b"wheel").hexdigest()
    requirements = f"cerebro-next==0.4.28 --hash=sha256:{wheel_hash}\n"
    (bundle / "requirements.txt").write_text(requirements)
    (bundle / "candidate.json").write_text(json.dumps({
        "format": 2, "channel": "cerebro-next-development", "candidate": CANDIDATE, "source_commit": SOURCE_COMMIT,
        "distribution": "cerebro-next", "version": "0.4.28", "wheel": wheel, "wheel_sha256": wheel_hash,
        "requirements_sha256": hashlib.sha256(requirements.encode()).hexdigest(),
    }))
    (bundle / "docs").mkdir()
    (bundle / "docs" / "tester.md").write_text("approved tester context\n")
    for name in ("install.sh", "next_install.py", "uninstall.sh"):
        (bundle / name).touch()
    (bundle / "install.sh").chmod(0o775)
    (bundle / "docs").chmod(0o775)
    (bundle / "docs/tester.md").chmod(0o664)
    commands = tmp_path / "commands"
    commands.mkdir()
    log = tmp_path / "calls.jsonl"
    remote = tmp_path / "remote" / "tester" / "bundle_for_testing"
    remote.parent.parent.mkdir(mode=0o700)
    stub = f"""#!{sys.executable}
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

program = Path(sys.argv[0]).name
with open(os.environ["TRANSFER_LOG"], "a") as stream:
    stream.write(json.dumps([program, *sys.argv[1:]]) + '\\n')

fixed_parent = {VM_PARENT!r}
local_parent = str(Path(os.environ["TRANSFER_REMOTE"]).parent)

if program == "ssh":
    assert sys.argv[-2] == "ilija@192.168.122.86"
    command = shlex.split(sys.argv[-1])
    assert command[:3] == ["python3", "-I", "-"]
    if command[3] == "stage" and os.environ.get("RETURN_UNSAFE_STAGE"):
        print(fixed_parent + "/.cerebro-incoming-invalid;bad")
        sys.exit(0)
    command = [sys.executable, *[arg.replace(fixed_parent, local_parent) for arg in command[1:]]]
    # Model the VM's root ownership where the sandbox maps it to 65534.
    helper = sys.stdin.buffer.read().rsplit(b'if __name__ == "__main__":', 1)[0]
    helper += b'''
from types import SimpleNamespace
def _ancestor_stat(path):
    info = path.lstat()
    if path in {{Path("/"), Path("/tmp")}} and info.st_uid == 65534:
        return SimpleNamespace(st_uid=0, st_mode=info.st_mode)
    return info
raise SystemExit(main())
'''
    result = subprocess.run(command, input=helper, capture_output=True)
    sys.stdout.buffer.write(result.stdout.replace(local_parent.encode(), fixed_parent.encode()))
    sys.stderr.buffer.write(result.stderr)
    sys.exit(result.returncode)

mode = os.environ.get("COPY_BEHAVIOR")
destination = Path(sys.argv[-1].split(":", 1)[1].replace(fixed_parent, local_parent))
assert sys.argv[-4:-2] == ["-r", "--"]
assert destination.name.startswith(".cerebro-incoming-")
if mode == "copy-fail":
    (destination / "partial").touch()
    sys.exit(1)
bundle = Path(sys.argv[-2])
shutil.copytree(bundle, destination, dirs_exist_ok=True)
(destination / "install.sh").chmod(0o660)
if mode == "redesignated":
    alternate = bundle.parent / ("ng-" + "b" * 40)
    shutil.copytree(bundle, alternate)
    manifest = json.loads((alternate / "candidate.json").read_text())
    manifest.update(candidate=alternate.name, source_commit="b" * 40)
    payload = json.dumps(manifest).encode()
    (alternate / "candidate.json").write_bytes(payload)
    import hashlib
    sums = alternate / "SHA256SUMS"
    contents = sums.read_text().splitlines(keepends=True)
    contents[0] = hashlib.sha256(payload).hexdigest() + "  candidate.json\\n"
    sums.write_text("".join(contents))
    pointer = bundle.parent.parent / "current.json"
    pointer.write_text(json.dumps({{"candidate": alternate.name, "sha256": hashlib.sha256(sums.read_bytes()).hexdigest()}}))
elif mode == "tamper":
    (destination / "wheels/cerebro_next-0.4.28-py3-none-any.whl").write_text("tampered")
elif mode == "tamper-manifest":
    (destination / "SHA256SUMS").write_bytes(b"f" * 64 + b"  requirements.txt\\n")
elif mode == "missing":
    (destination / "install.sh").unlink()
elif mode == "extra":
    (destination / "unexpected").touch()
elif mode == "symlink":
    (destination / "install.sh").unlink()
    (destination / "install.sh").symlink_to(destination / "requirements.txt")
"""
    for name in ("ssh", "scp"):
        executable = commands / name
        executable.write_text(stub)
        executable.chmod(0o755)
    env = dict(os.environ, PATH=f"{commands}:{os.environ['PATH']}",
               TRANSFER_LOG=str(log), TRANSFER_REMOTE=str(remote))
    report = Transfer(project, bundle, remote, log, env)
    report.checksums()
    return report


def test_preview_reports_verified_identity_without_network_or_writes(transfer):
    digest = transfer.checksums()
    before = (transfer.bundle / "SHA256SUMS").read_bytes()
    result = transfer.invoke("--print")
    assert result.returncode == 0, result.stderr
    record = json.loads(result.stdout)
    assert record["candidate"] == CANDIDATE
    assert record["source_commit"] == SOURCE_COMMIT
    assert record["sha256"] == digest
    assert record["path"] == str(transfer.bundle)
    assert record["destination"] == VM_PARENT + "/bundle_for_testing"
    assert not transfer.remote.parent.exists()
    assert not transfer.calls()
    assert (transfer.bundle / "SHA256SUMS").read_bytes() == before


def test_first_transfer_validates_and_publishes_the_staged_bundle(transfer):
    result = transfer.invoke()
    assert result.returncode == 0, result.stderr
    assert [call[0] for call in transfer.calls()] == ["ssh", "scp", "ssh"]
    assert transfer.calls()[1][-2] == f"{transfer.bundle}/."
    assert transfer.calls()[1][-1].startswith(f"ilija@192.168.122.86:{VM_PARENT}/.cerebro-incoming-")
    assert not list(transfer.remote.parent.glob(".cerebro-incoming-*"))
    receipt = transfer.remote / ".next-transfer-sha256"
    assert receipt.read_text() == f"{transfer.checksums()}  SHA256SUMS\n"
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert transfer.remote.stat().st_mode & 0o777 == 0o700
    assert (transfer.remote / "docs/tester.md").read_bytes() == (transfer.bundle / "docs/tester.md").read_bytes()
    assert (transfer.remote / "docs/tester.md").stat().st_mode & 0o022 == 0
    assert (transfer.remote / "docs").stat().st_mode & 0o022 == 0
    assert (transfer.remote / "install.sh").stat().st_mode & 0o777 == 0o700
    assert (transfer.remote / "uninstall.sh").stat().st_mode & 0o777 == 0o700


def test_repeated_transfers_keep_all_predecessors_for_rollback(transfer):
    versions = ("first", "second", "third")
    for version in versions:
        (transfer.bundle / "docs/tester.md").write_text(version)
        transfer.checksums()
        result = transfer.invoke()
        assert result.returncode == 0, result.stderr
        assert (transfer.remote / "docs/tester.md").read_text() == version

    legacy = transfer.remote.parent / "bundle_for_testing_history"
    assert sorted(file.read_text() for file in legacy.glob("previous-*/bundle_for_testing/docs/tester.md")) == sorted(versions[:-1])
    assert not list(transfer.remote.parent.glob(".cerebro-incoming-*"))


@pytest.mark.parametrize("behavior", ["copy-fail", "tamper", "tamper-manifest", "missing", "extra", "symlink"])
def test_incomplete_or_corrupted_transfer_does_not_replace_the_previous_bundle(transfer, behavior):
    transfer.remote.parent.mkdir(mode=0o700)
    transfer.remote.mkdir(mode=0o700)
    (transfer.remote / "receiving-sentinel").write_text("existing bundle")
    result = transfer.invoke(COPY_BEHAVIOR=behavior)
    assert result.returncode == 1
    assert (transfer.remote / "receiving-sentinel").read_text() == "existing bundle"
    assert not (transfer.remote.parent / "bundle_for_testing_history").exists()
    assert list(transfer.remote.parent.glob(".cerebro-incoming-*"))


@pytest.mark.parametrize("existing", ["file", "symlink", "blocked-parent"])
def test_unsafe_vm_paths_are_preserved_before_copy(transfer, existing):
    if existing != "blocked-parent":
        transfer.remote.parent.mkdir(mode=0o700)
    if existing == "file":
        transfer.remote.write_text("preserve")
    elif existing == "symlink":
        transfer.remote.symlink_to(transfer.remote.parent / "missing")
    else:
        transfer.remote.parent.write_text("preserve")
    result = transfer.invoke()
    assert result.returncode == 1
    assert [call[0] for call in transfer.calls()] == ["ssh"]
    if existing == "file":
        assert transfer.remote.read_text() == "preserve"
    elif existing == "symlink":
        assert transfer.remote.is_symlink()
    else:
        assert transfer.remote.parent.read_text() == "preserve"


def test_unexpected_staging_location_is_rejected_before_copy(transfer):
    result = transfer.invoke(RETURN_UNSAFE_STAGE="1")
    assert result.returncode == 1
    assert "invalid Next staging directory" in result.stderr
    assert [call[0] for call in transfer.calls()] == ["ssh"]


def test_writable_vm_ancestor_is_rejected_before_staging(transfer):
    transfer.remote.parent.parent.chmod(0o770)
    result = transfer.invoke()
    assert result.returncode == 1
    assert "Unsafe Next VM bundle ancestor" in result.stderr
    assert not transfer.remote.parent.exists()
    assert [call[0] for call in transfer.calls()] == ["ssh"]


@pytest.mark.parametrize("arguments", [(), ("--print",)])
def test_candidate_verification_failure_stops_without_fallback_or_network(transfer, arguments):
    unrelated = transfer.project / "dist" / "cerebro-99.1.0-unrelated"
    unrelated.mkdir(parents=True)
    (transfer.bundle.parent.parent / "current.json").unlink()
    result = transfer.invoke(*arguments)
    assert result.returncode == 1 and not transfer.calls()
    assert "current.json" in result.stderr


def test_candidate_redesignation_after_copy_preserves_active_vm_bundle(transfer):
    transfer.remote.parent.mkdir(mode=0o700)
    transfer.remote.mkdir(mode=0o700)
    existing = transfer.remote / "receiving-sentinel"
    existing.write_text("previous bundle")
    result = transfer.invoke(COPY_BEHAVIOR="redesignated")
    assert result.returncode == 1
    assert "selected Next candidate changed during transfer" in result.stderr
    assert [call[0] for call in transfer.calls()] == ["ssh", "scp"]
    assert existing.read_text() == "previous bundle"


def test_manual_candidate_selection_is_unavailable(transfer):
    result = transfer.invoke("--expect-bundle", CANDIDATE)
    assert result.returncode == 2 and not transfer.calls()
