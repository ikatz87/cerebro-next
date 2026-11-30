"""Verify disposable transport integrity, ownership boundaries and failure reporting."""

import io
import json
import os
from pathlib import Path
import shutil
import tarfile
from uuid import uuid4

import pytest

from scripts import port4_pi_acceptance as transport, port4_pi_remote as remote


def archive_file(path, name, *, link=None):
    with tarfile.open(path, "w:gz") as archive:
        member = tarfile.TarInfo(name)
        member.mode = 0o700
        if link is None:
            member.size = 4
            archive.addfile(member, io.BytesIO(b"test"))
        else:
            member.type = tarfile.SYMTYPE
            member.linkname = link
            archive.addfile(member)


@pytest.mark.parametrize("name,link", [
    ("../outside", None), ("/absolute", None), ("payload/../../outside", None),
    ("payload/link", "/etc"), ("wrong/file", None),
])
def test_payload_extraction_rejects_unsafe_members(tmp_path, name, link):
    archive = tmp_path / "payload.tar.gz"
    archive_file(archive, name, link=link)
    with pytest.raises(RuntimeError, match="Unsafe"):
        remote.extract_payload(archive, tmp_path)
    assert not (tmp_path / "outside").exists()


@pytest.mark.parametrize("name,link", [
    ("python/link", "/etc/passwd"), ("python/link", "../../outside"),
    ("../outside", None), ("payload/file", None),
])
def test_runtime_extraction_rejects_escaping_links(tmp_path, name, link):
    archive = tmp_path / "runtime.tar.gz"
    archive_file(archive, name, link=link)
    with pytest.raises(RuntimeError, match="runtime|Runtime"):
        remote.extract_runtime(archive, tmp_path)


@pytest.fixture
def owned_root():
    token = uuid4().hex
    # create() normally runs under the receiver's private umask.
    old_mask = os.umask(0o077)
    try:
        root = Path(remote.create(token))
    finally:
        os.umask(old_mask)
    try:
        yield root, token
    finally:
        if root.is_dir() and not root.is_symlink():
            shutil.rmtree(root)
        elif root.is_symlink():
            root.unlink()


def test_cleanup_rejects_foreign_marker_and_preserves_other_data(owned_root, tmp_path):
    root, token = owned_root
    sentinel = tmp_path / "existing-user-data"
    sentinel.write_text("preserve")
    (root / ".run-id").write_text("wrong token\n")
    with pytest.raises(RuntimeError, match="marker mismatch"):
        remote.cleanup(str(root), token)
    assert root.exists() and sentinel.read_text() == "preserve"


def test_cleanup_refuses_active_run(owned_root):
    root, token = owned_root
    fd = remote.lock_root(root)
    try:
        with pytest.raises(RuntimeError, match="still active"):
            remote.cleanup(str(root), token)
        assert root.exists()
    finally:
        os.close(fd)
    remote.cleanup(str(root), token)
    assert not root.exists()
    remote.cleanup(str(root), token)  # Idempotent retry after successful cleanup.


def test_cleanup_refuses_symlink_root(owned_root, tmp_path):
    root, token = owned_root
    shutil.rmtree(root)
    root.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(RuntimeError, match="unsafe"):
        remote.cleanup(str(root), token)
    assert tmp_path.is_dir()


def test_transfer_corruption_fails_and_cleans_only_own_root(owned_root, tmp_path, capsys):
    root, token = owned_root
    sentinel = tmp_path / "preserve"
    sentinel.write_text("user data")
    (root / "payload.tar.gz").write_bytes(b"corrupt")
    assert remote.run(str(root), token, "0" * 64) == 1
    assert not root.exists() and sentinel.read_text() == "user data"
    lines = capsys.readouterr().out.splitlines()
    result = json.loads(next(line.removeprefix("PORT4_RESULT ") for line in lines if line.startswith("PORT4_RESULT ")))
    assert result["acceptance_exit"] is None and result["cleanup"]
    assert "SHA-256 mismatch" in result["error"]


def test_preflight_failure_never_contacts_ssh(tmp_path, monkeypatch):
    monkeypatch.setattr(transport, "PROJECT", tmp_path)
    monkeypatch.setattr(transport, "validate_local", lambda: (_ for _ in ()).throw(ValueError("corrupted artifact")))
    monkeypatch.setattr(transport, "command", lambda *args, **kw: pytest.fail("SSH must not run"))
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/port4_pi_remote.py").write_text("# Receiver fixture\n")
    assert transport.perform("micasa@100.87.152.94") == 1
    status_path, = (tmp_path / ".artifacts/port4/pi-acceptance").glob("*/status.json")
    result = json.loads(status_path.read_text())
    assert not result["local_integrity"] and result["ssh_exit"] is None
    assert "corrupted artifact" in result["error"]


@pytest.mark.parametrize("acceptance_exit,ssh_exit,cleanup_exit,expected", [
    (7, 1, 0, 1), (0, 0, 0, 0), (0, 0, 1, 1),
])
def test_transport_captures_result_and_retries_cleanup(tmp_path, monkeypatch,
                                                       acceptance_exit, ssh_exit, cleanup_exit, expected):
    monkeypatch.setattr(transport, "PROJECT", tmp_path)
    monkeypatch.setattr(transport, "validate_local", lambda: None)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/port4_pi_remote.py").write_text("# Receiver fixture\n")

    def package(destination):
        archive = destination / "payload.tar.gz"
        archive.write_bytes(b"fixture")
        return archive, "a" * 64

    stages = []

    def command(arguments, *, payload, stdout, stderr, timeout):
        stages.append(arguments[0])
        if arguments[0] == "scp":
            return 0
        if "cleanup-token" in arguments[-1]:
            return cleanup_exit
        if "create" in arguments[-1]:
            token = arguments[-1].split()[-1]
            stdout.write(f"/tmp/cerebro-port4-{token}-abcdefgh\n".encode())
            return 0
        stderr.write(b"native probe failed\n")
        result = {"acceptance_exit": acceptance_exit, "cleanup": True, "error": None}
        stdout.write(("PORT4_RESULT " + json.dumps(result) + "\n").encode())
        return ssh_exit

    monkeypatch.setattr(transport, "package", package)
    monkeypatch.setattr(transport, "command", command)
    assert transport.perform("micasa@100.87.152.94") == expected
    status_path, = (tmp_path / ".artifacts/port4/pi-acceptance").glob("*/status.json")
    status = json.loads(status_path.read_text())
    assert status["remote_result"]["acceptance_exit"] == acceptance_exit
    assert status["ssh_exit"] == ssh_exit and status["cleanup_exit"] == cleanup_exit
    assert (status_path.parent / "acceptance.stderr.log").read_text() == "native probe failed\n"
    assert stages == ["ssh", "scp", "ssh", "ssh"]
    assert not list(status_path.parent.glob(".transport-*"))


@pytest.mark.parametrize("host", ["-oProxyCommand=bad", "user@host;touch /tmp/file", "user@-option"])
def test_transport_rejects_ssh_option_injection(host):
    with pytest.raises(ValueError, match="user@"):
        transport.perform(host)


def test_transport_timeout_stops_only_its_child_group(monkeypatch):
    import subprocess
    import signal

    killed = []

    class Child:
        pid = 123456
        finished = False

        def communicate(self, **kwargs):
            raise subprocess.TimeoutExpired("ssh", 1)

        def poll(self):
            return 0 if self.finished else None

        def wait(self):
            self.finished = True

    def popen(arguments, **kwargs):
        assert kwargs["start_new_session"]
        return Child()

    monkeypatch.setattr(transport.subprocess, "Popen", popen)
    monkeypatch.setattr(transport.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(subprocess.TimeoutExpired):
        transport.command(["ssh", "fixture"], timeout=1)
    assert killed == [(123456, signal.SIGKILL)]


def test_receiver_sets_private_runtime_and_records_acceptance_exit(owned_root, monkeypatch, capsys):
    root, token = owned_root
    archive = root / "payload.tar.gz"
    archive.write_bytes(b"transport fixture")
    runtime_bytes = b"exact runtime fixture"
    import hashlib

    def extract_payload(archive, destination):
        payload = destination / "payload"
        payload.mkdir()
        (payload / "runtime.tar.gz").write_bytes(runtime_bytes)

    monkeypatch.setattr(remote, "extract_payload", extract_payload)
    monkeypatch.setattr(remote, "RUNTIME_SHA", hashlib.sha256(runtime_bytes).hexdigest())
    monkeypatch.setattr(remote, "inspect_host", lambda: {"model": "Raspberry Pi 5"})
    monkeypatch.setattr(remote, "extract_runtime", lambda *args: None)
    calls = []

    class Child:
        def __init__(self, code):
            self.returncode = code

        def wait(self, timeout):
            return self.returncode

        def poll(self):
            return self.returncode

    def popen(arguments, **kwargs):
        calls.append(arguments)
        assert kwargs["start_new_session"]
        environment = kwargs["env"]
        assert environment["PORT4_PYTHON"] == str(root / "work/python/bin/python3.12")
        for key in ("HOME", "TMPDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            assert Path(environment[key]).is_relative_to(root)
        return Child(0 if len(calls) == 1 else 17)

    monkeypatch.setattr(remote.subprocess, "Popen", popen)
    assert remote.run(str(root), token, remote.sha(archive)) == 1
    assert not root.exists()
    assert calls[1][0] == str(root / "work/python/bin/python3.12")
    assert calls[1][3].endswith("linux-aarch64/port4_acceptance.py")
    output = capsys.readouterr().out.splitlines()
    result = json.loads(next(line.removeprefix("PORT4_RESULT ") for line in output if line.startswith("PORT4_RESULT ")))
    assert result["acceptance_exit"] == 17 and result["runtime_exit"] == 0 and result["cleanup"]
