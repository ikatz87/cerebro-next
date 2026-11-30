"""Focused tests for reusing PORT-4 transport with sealed DIST-1 ARM64 payloads."""

import json
import os
from pathlib import Path
import shutil
import tarfile
from uuid import uuid4

import pytest

from scripts import dist1_pi_acceptance as dist

transport = dist.transport
remote = transport.receiver


@pytest.fixture
def owned_root():
    token = uuid4().hex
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


@pytest.mark.parametrize("acceptance_exit", [0, 17])
def test_receiver_runs_system_python_in_private_environment_and_cleans(owned_root, tmp_path, monkeypatch, capsys,
                                                                      acceptance_exit):
    root, token = owned_root
    archive = root / "payload.tar.gz"
    archive.write_bytes(b"transport fixture")
    sentinel = tmp_path / "existing-workspace"
    sentinel.write_text("preserve")

    def extract(archive, destination):
        final = list(remote.DIST1_BUNDLES)[1]
        script = destination / "payload/releases" / final / "linux-aarch64/dist_acceptance.py"
        script.parent.mkdir(parents=True)
        script.write_text("# Sealed acceptance fixture\n")

    monkeypatch.setattr(remote, "extract_payload", extract)
    monkeypatch.setattr(remote, "inspect_host", lambda: {"architecture": "aarch64", "bootstrap_python": "3.11.2"})
    monkeypatch.setattr(remote, "extract_runtime", lambda *args: pytest.fail("DIST-1 must use its bundled lifecycle"))
    monkeypatch.setenv("PYTHONPATH", "/untrusted")
    monkeypatch.setenv("LD_PRELOAD", "/untrusted")
    calls = []

    class Child:
        def wait(self, timeout):
            assert timeout == 1800
            return acceptance_exit

        def poll(self):
            return acceptance_exit

    def popen(arguments, **kwargs):
        calls.append(arguments)
        assert arguments[:3] == ["/usr/bin/python3", "-I", "-B"]
        assert arguments[3].endswith("linux-aarch64/dist_acceptance.py")
        assert arguments[arguments.index("--sha256") + 1] == next(iter(remote.DIST1_BUNDLES.values()))
        assert arguments[-1] == list(remote.DIST1_BUNDLES.values())[1]
        assert kwargs["start_new_session"] and kwargs["cwd"] == root
        environment = kwargs["env"]
        assert "PYTHONPATH" not in environment and "LD_PRELOAD" not in environment
        assert environment["PIP_CONFIG_FILE"] == os.devnull
        for name in ("HOME", "TMPDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            assert Path(environment[name]).is_relative_to(root)
        return Child()

    monkeypatch.setattr(remote.subprocess, "Popen", popen)
    assert remote.run(str(root), token, remote.sha(archive), suite="dist1") == (0 if acceptance_exit == 0 else 1)
    assert len(calls) == 1 and not root.exists()
    assert sentinel.read_text() == "preserve"
    result = json.loads(next(line.removeprefix("DIST1_RESULT ") for line in capsys.readouterr().out.splitlines()
                             if line.startswith("DIST1_RESULT ")))
    assert result["acceptance_exit"] == acceptance_exit and result["cleanup"]
    assert result["runtime_exit"] is None


@pytest.mark.parametrize("change", ["source", "format", "architecture", "wheel"])
def test_local_identity_and_shared_wheel_mismatch_rejected(tmp_path, monkeypatch, change):
    calls = []

    def verify(bundle, digest):
        candidate = bundle.parent.name
        calls.append((bundle, digest))
        value = {"candidate": candidate, "source_commit": candidate.removeprefix("ng-"), "format": 4,
                 "target": {"architecture": "aarch64"}, "wheel_sha256": "a" * 64}
        if change == "source":
            value["source_commit"] = "f" * 40
        elif change == "format":
            value["format"] = 3
        elif change == "architecture":
            value["target"]["architecture"] = "x86_64"
        elif change == "wheel" and len(calls) == 2:
            value["wheel_sha256"] = "b" * 64
        return value

    monkeypatch.setattr(transport.release, "verify", verify)
    with pytest.raises(ValueError, match="identity|application wheel"):
        dist.validate_local(tmp_path)
    assert all(path.name == "linux-aarch64" for path, _ in calls)


def test_payload_only_contains_two_arm64_bundles_and_reverifies_snapshot(tmp_path, monkeypatch):
    candidates = tmp_path / "candidates"
    for candidate in dist.BUNDLES:
        arm = candidates / candidate / "linux-aarch64"
        arm.mkdir(parents=True)
        (arm / "dist_acceptance.py").write_text("# unchanged acceptance\n")
        (arm / "runtime.tar.gz").write_bytes(b"bundled runtime fixture")
        x86 = candidates / candidate / "linux-x86_64"
        x86.mkdir()
        (x86 / "must-not-transfer").touch()
    monkeypatch.setattr(dist, "CANDIDATES", candidates)
    verified = []

    def validate(root):
        verified.append(root)
        assert root != candidates
        for candidate in dist.BUNDLES:
            assert (root / candidate / "linux-aarch64/dist_acceptance.py").read_text() == "# unchanged acceptance\n"

    monkeypatch.setattr(dist, "validate_local", validate)
    work = tmp_path / "transport"
    work.mkdir()
    archive, digest = dist.package(work)
    assert digest == remote.sha(archive) and verified == [work / "payload/releases"]
    with tarfile.open(archive) as stream:
        names = stream.getnames()
    assert not any("linux-x86_64" in name for name in names)
    for candidate in dist.BUNDLES:
        assert f"payload/releases/{candidate}/linux-aarch64/dist_acceptance.py" in names
        assert (candidates / candidate / "linux-aarch64/dist_acceptance.py").read_text() == "# unchanged acceptance\n"


@pytest.mark.parametrize("mode,expected", [("success", 0), ("acceptance", 1), ("transfer", 1),
                                           ("cleanup", 1), ("wrong-result", 1)])
def test_shared_transport_dist1_evidence_and_failure_cleanup(tmp_path, monkeypatch, mode, expected):
    monkeypatch.setattr(transport, "PROJECT", tmp_path)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/port4_pi_remote.py").write_text("# Receiver fixture\n")
    monkeypatch.setattr(dist, "validate_local", lambda: None)

    def package(destination):
        archive = destination / "payload.tar.gz"
        archive.write_bytes(b"fixture")
        return archive, "a" * 64

    monkeypatch.setattr(dist, "package", package)
    stages = []

    def command(arguments, *, payload, stdout, stderr, timeout):
        if arguments[0] == "scp":
            stages.append("transfer")
            assert timeout == 600
            return 1 if mode == "transfer" else 0
        action = arguments[-1]
        if "cleanup-token" in action:
            stages.append("cleanup")
            return 1 if mode == "cleanup" else 0
        if "create" in action:
            stages.append("create")
            token = action.split()[-1]
            stdout.write(f"/tmp/cerebro-port4-{token}-abcdefgh\n".encode())
            return 0
        assert "run-dist1" in action and timeout == 2100
        stages.append("acceptance")
        result = {"acceptance_exit": 7 if mode == "acceptance" else 0, "cleanup": True, "error": None}
        prefix = "PORT4_RESULT " if mode == "wrong-result" else "DIST1_RESULT "
        stdout.write((prefix + json.dumps(result) + "\n").encode())
        stderr.write(b"captured acceptance stderr\n")
        return 1 if mode == "acceptance" else 0

    monkeypatch.setattr(transport, "command", command)
    assert transport.perform("micasa@100.87.152.94", plan=dist.plan()) == expected
    status_path, = (tmp_path / ".artifacts/dist1/pi-acceptance").glob("*/status.json")
    status = json.loads(status_path.read_text())
    assert status["scope"] == "DIST-1" and status["exit_status"] == expected
    assert stages[-1] == "cleanup"
    assert not list(status_path.parent.glob(".transport-*"))
    if mode == "transfer":
        assert status["ssh_exit"] is None and status["remote_result"] is None
        assert "acceptance" not in stages
    elif mode == "wrong-result":
        assert "unambiguous" in status["error"]
    else:
        assert status["remote_result"]["acceptance_exit"] == (7 if mode == "acceptance" else 0)
        assert (status_path.parent / "acceptance.stderr.log").read_text() == "captured acceptance stderr\n"


def test_dist1_preflight_failure_never_contacts_ssh(tmp_path, monkeypatch):
    monkeypatch.setattr(transport, "PROJECT", tmp_path)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/port4_pi_remote.py").write_text("# Receiver fixture\n")
    monkeypatch.setattr(dist, "validate_local", lambda: (_ for _ in ()).throw(ValueError("corrupt sealed bundle")))
    monkeypatch.setattr(transport, "command", lambda *args, **kwargs: pytest.fail("SSH must not run"))
    assert transport.perform("micasa@100.87.152.94", plan=dist.plan()) == 1
    status_path, = (tmp_path / ".artifacts/dist1/pi-acceptance").glob("*/status.json")
    status = json.loads(status_path.read_text())
    assert not status["local_integrity"] and status["scp_exit"] is None and status["cleanup_exit"] is None
