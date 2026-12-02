"""Check DIST-1 selection and fail-closed VM publication without a real VM."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from scripts import publish_vm_bundle, vm_delivery


@pytest.fixture
def selected(tmp_path, monkeypatch):
    candidate = "ng-" + "1" * 40
    bundle = tmp_path / ".artifacts/dist1/candidates" / candidate / "linux-x86_64"
    bundle.mkdir(parents=True, mode=0o700)
    bundle.parent.chmod(0o700)
    (bundle / "payload").write_text("sealed runtime and installer fixture")
    checksum = hashlib.sha256((bundle / "payload").read_bytes()).hexdigest()
    runtime = bundle / "runtime/cpython-3.12.16+20261124.tar.gz"
    runtime.parent.mkdir()
    runtime.write_bytes(b"standalone runtime fixture")
    runtime_checksum = hashlib.sha256(runtime.read_bytes()).hexdigest()
    (bundle / "SHA256SUMS").write_text(f"{checksum}  payload\n{runtime_checksum}  runtime/{runtime.name}\n")
    digest = hashlib.sha256((bundle / "SHA256SUMS").read_bytes()).hexdigest()
    record = {"candidate": candidate, "source_commit": "1" * 40, "format": 4,
              "target": {"architecture": "x86_64"}, "path": "linux-x86_64", "sha256": digest}
    (bundle.parent / "release.json").write_text(json.dumps([record]))
    identity = dict(record)
    monkeypatch.setattr(vm_delivery.legacy, "verify", lambda *args: identity)

    def verify(path, expected):
        assert path == bundle
        assert expected == digest
        publish_vm_bundle._verify_bundle(path, expected)
        return {**record, "path": str(path)}

    monkeypatch.setattr(vm_delivery.release, "verify", verify)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "publish_vm_bundle.py").write_text("# Transport helper fixture")
    return tmp_path, bundle, record


def test_selected_identity_and_integrity(selected):
    project, bundle, _ = selected
    assert vm_delivery.selected_bundle(project)["path"] == str(bundle)
    (bundle / "payload").write_text("corrupted")
    with pytest.raises(ValueError, match="corrupted"):
        vm_delivery.selected_bundle(project)


@pytest.mark.parametrize("change", ["identity", "duplicate", "missing", "format"])
def test_invalid_release_record_is_rejected(selected, change):
    project, bundle, record = selected
    if change == "identity":
        record["source_commit"] = "2" * 40
    elif change == "format":
        record["format"] = 3
    records = [] if change == "missing" else [record] * (2 if change == "duplicate" else 1)
    (bundle.parent / "release.json").write_text(json.dumps(records))
    with pytest.raises(ValueError):
        vm_delivery.selected_bundle(project)


def test_transfer_preserves_previous_and_rejects_corruption(selected, monkeypatch):
    project, bundle, record = selected
    destination = project / "vm/bundle_for_testing"
    monkeypatch.setattr(vm_delivery.legacy, "REMOTE_BUNDLE", destination)
    monkeypatch.setattr(publish_vm_bundle, "_validate_next_ancestors", lambda _: None)
    calls = []
    corrupt = False
    changed = False
    stage = None

    def transport(command, **options):
        nonlocal stage
        calls.append(command)
        if command[0] == "scp":
            shutil.copytree(bundle, stage, dirs_exist_ok=True)
            if corrupt:
                (stage / "payload").write_text("corrupted in transit")
            if changed:
                monkeypatch.setattr(vm_delivery, "selected_bundle", lambda _: {**record, "sha256": "0" * 64})
        elif " - stage " in command[-1]:
            stage = publish_vm_bundle.stage(destination, next_delivery=True)
            return subprocess.CompletedProcess(command, 0, stdout=f"{stage}\n".encode())
        else:
            publish_vm_bundle.publish(destination, stage, record["sha256"], next_delivery=True)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(vm_delivery.subprocess, "run", transport)
    assert vm_delivery.transfer(project, "user@vm", print_only=True)["sha256"] == record["sha256"]
    assert not calls
    vm_delivery.transfer(project, "user@vm")
    vm_delivery.transfer(project, "user@vm")
    assert len(list(destination.parent.glob("bundle_for_testing_history/*/bundle_for_testing"))) == 1
    assert (destination / ".next-transfer-sha256").read_text() == f"{record['sha256']}  SHA256SUMS\n"
    corrupt = True
    with pytest.raises(ValueError, match="corrupted"):
        vm_delivery.transfer(project, "user@vm")
    assert (destination / "payload").read_bytes() == (bundle / "payload").read_bytes()
    corrupt = False
    changed = True
    with pytest.raises(ValueError, match="changed during transfer"):
        vm_delivery.transfer(project, "user@vm")


def test_invalid_host_rejected_before_selection(monkeypatch):
    monkeypatch.setattr(vm_delivery, "selected_bundle", lambda _: pytest.fail("must validate host first"))
    with pytest.raises(ValueError, match="SSH host"):
        vm_delivery.transfer(Path("/unused"), "-oProxyCommand=x")


@pytest.mark.parametrize("legacy", [False, True])
def test_cli_dispatch(legacy, monkeypatch, capsys):
    def transfer(*args, **kwargs):
        assert kwargs == {"print_only": True}
        assert args[-1] == "user@vm"
        return {"legacy": legacy}

    monkeypatch.setattr(vm_delivery, "transfer", transfer if not legacy else lambda *a, **kw: pytest.fail("DIST-1"))
    monkeypatch.setattr(vm_delivery.legacy, "transfer", transfer if legacy else lambda *a, **kw: pytest.fail("legacy"))
    monkeypatch.setattr("sys.argv", ["vm_delivery.py", "--host", "user@vm", "--print", *(["--legacy-next"] if legacy else [])])
    assert vm_delivery.main() == 0
    assert json.loads(capsys.readouterr().out) == {"legacy": legacy}
