"""Verify the root transfer script and Linux publication with a local SSH/SCP substitute."""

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
VM_PARENT = "/home/ilija/profiles/ilija/cerebro_tester"
CANDIDATE = "cerebro-0.4.28-integrated-bundle-test"
SOURCE_COMMIT = "a" * 40


@dataclass
class Transfer:
    project: Path
    bundle: Path
    remote: Path
    log: Path
    env: dict

    def invoke(self, *args, **overrides):
        return subprocess.run(
            ["sh", self.project / "copy_to_vm.sh", *args], cwd=self.remote.parent.parent,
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
        return hashlib.sha256(payload).hexdigest()


@pytest.fixture
def transfer(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    shutil.copyfile(ROOT / "copy_to_vm.sh", project / "copy_to_vm.sh")
    scripts = project / "scripts"
    scripts.mkdir()
    shutil.copyfile(ROOT / "scripts/publish_vm_bundle.py", scripts / "publish_vm_bundle.py")
    # The release verifier has its own tests. Here stub its interface to exercise
    # the actual staged checksum validation and directory exchange independently.
    (scripts / "release_candidate.py").write_text(f"""
import hashlib
import os
from pathlib import Path
import sys

assert sys.argv[1:] == ["verify"]
if os.environ.get("REJECT_AUTHORITY"):
    raise SystemExit("Authoritative candidate missing or invalid.")
bundle = Path(__file__).resolve().parents[1] / "dist" / {CANDIDATE!r}
digest = hashlib.sha256((bundle / "SHA256SUMS").read_bytes()).hexdigest()
commit = {"d" * 40!r} if (bundle.parent / "redesignated").is_file() else {SOURCE_COMMIT!r}
print(f"{CANDIDATE}|0.4.28|{{commit}}|{'b' * 64}|{'c' * 64}|{{digest}}|Assets 1.3.0, Projects 1.4.0")
""")
    bundle = project / "dist" / CANDIDATE
    (bundle / "wheels").mkdir(parents=True)
    (bundle / "wheels" / "cerebro_engine-0.4.28-py3-none-any.whl").write_text("wheel")
    (bundle / "docs").mkdir()
    (bundle / "docs" / "tester.md").write_text("approved tester context\n")
    for name in ("install.sh", "install_cli.py", "requirements.txt", "uninstall.sh"):
        (bundle / name).touch()
    (bundle / "install.sh").chmod(0o775)
    (bundle / "docs").chmod(0o775)
    (bundle / "docs/tester.md").chmod(0o664)
    commands = tmp_path / "commands"
    commands.mkdir()
    log = tmp_path / "calls.jsonl"
    remote = tmp_path / "remote" / "tester" / "bundle_for_testing"
    remote.parent.parent.mkdir()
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
    command = shlex.split(sys.argv[2])
    assert command[:3] == ["python3", "-I", "-"]
    if command[3] == "stage" and os.environ.get("RETURN_UNSAFE_STAGE"):
        print(fixed_parent + "/.cerebro-incoming-invalid;bad")
        sys.exit(0)
    command = [sys.executable, *[arg.replace(fixed_parent, local_parent) for arg in command[1:]]]
    result = subprocess.run(command, input=sys.stdin.buffer.read(), capture_output=True)
    sys.stdout.buffer.write(result.stdout.replace(local_parent.encode(), fixed_parent.encode()))
    sys.stderr.buffer.write(result.stderr)
    sys.exit(result.returncode)

mode = os.environ.get("COPY_BEHAVIOR")
destination = Path(sys.argv[3].split(":", 1)[1].replace(fixed_parent, local_parent))
assert sys.argv[1] == "-r"
assert destination.name.startswith(".cerebro-incoming-")
if mode == "copy-fail":
    (destination / "partial").touch()
    sys.exit(1)
bundle = Path(sys.argv[2])
shutil.copytree(bundle, destination, dirs_exist_ok=True)
(destination / "install.sh").chmod(0o660)
if mode == "redesignated":
    (bundle.parent / "redesignated").touch()
elif mode == "tamper":
    (destination / "wheels/cerebro_engine-0.4.28-py3-none-any.whl").write_text("tampered")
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
    assert result.stdout.splitlines()[:4] == [
        "Engine 0.4.28", "Modules Assets 1.3.0, Projects 1.4.0", f"Bundle {CANDIDATE}", f"Source commit {SOURCE_COMMIT}",
    ]
    assert f"Bundle checksum manifest SHA-256 {digest}" in result.stdout
    assert str(transfer.bundle) in result.stdout
    assert VM_PARENT + "/bundle_for_testing" in result.stdout
    assert not transfer.remote.parent.exists()
    assert not transfer.calls()
    assert (transfer.bundle / "SHA256SUMS").read_bytes() == before


def test_first_transfer_validates_and_publishes_the_staged_bundle(transfer):
    result = transfer.invoke()
    assert result.returncode == 0, result.stderr
    assert [call[0] for call in transfer.calls()] == ["ssh", "scp", "ssh"]
    assert transfer.calls()[1][1:3] == ["-r", f"{transfer.bundle}/."]
    assert transfer.calls()[1][3].startswith(f"ilija@192.168.122.86:{VM_PARENT}/.cerebro-incoming-")
    assert not list(transfer.remote.parent.glob(".cerebro-incoming-*"))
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
    assert "Invalid VM staging path" in result.stderr
    assert [call[0] for call in transfer.calls()] == ["ssh"]


@pytest.mark.parametrize("arguments", [(), ("--print",)])
def test_candidate_verification_failure_stops_without_fallback_or_network(transfer, arguments):
    unrelated = transfer.bundle.parent / "cerebro-99.1.0-unrelated"
    unrelated.mkdir()
    result = transfer.invoke(*arguments, REJECT_AUTHORITY="1")
    assert result.returncode == 1 and not transfer.calls()
    assert "Authoritative candidate missing or invalid" in result.stderr


def test_candidate_redesignation_after_copy_preserves_active_vm_bundle(transfer):
    transfer.remote.parent.mkdir(mode=0o700)
    transfer.remote.mkdir(mode=0o700)
    existing = transfer.remote / "receiving-sentinel"
    existing.write_text("previous bundle")
    result = transfer.invoke(COPY_BEHAVIOR="redesignated")
    assert result.returncode == 1
    assert "authoritative candidate changed during transfer" in result.stderr
    assert [call[0] for call in transfer.calls()] == ["ssh", "scp"]
    assert existing.read_text() == "previous bundle"


def test_manual_candidate_selection_is_unavailable(transfer):
    result = transfer.invoke("--expect-bundle", CANDIDATE)
    assert result.returncode == 2 and not transfer.calls()
