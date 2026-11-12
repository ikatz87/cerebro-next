"""Verify VM destination preparation using local SSH/SCP substitutes."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.fixture
def transfer(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    script = project / "copy_to_vm.sh"
    shutil.copyfile(Path(__file__).resolve().parents[1] / script.name, script)
    bundle = project / "dist/test-bundle"
    (bundle / "wheels").mkdir(parents=True)
    for name in ("install.sh", "install_cli.py", "requirements.txt"):
        (bundle / name).touch()
    commands = tmp_path / "commands"
    commands.mkdir()
    log = tmp_path / "calls.jsonl"
    remote = tmp_path / "remote/profiles/tester/bundle_for_testing"
    stub = f"""#!{sys.executable}
import json
import os
from pathlib import Path
import subprocess
import sys
with open(os.environ['TRANSFER_LOG'], 'a') as stream:
    stream.write(json.dumps([Path(sys.argv[0]).name, *sys.argv[1:]]) + '\\n')
if Path(sys.argv[0]).name == 'ssh':
    command = sys.argv[2].replace('/home/ilija/profiles/ilija/cerebro_tester',
                                  str(Path(os.environ['TRANSFER_REMOTE']).parent))
    sys.exit(subprocess.run(['sh', '-c', command]).returncode)
"""
    for name in ("ssh", "scp"):
        executable = commands / name
        executable.write_text(stub)
        executable.chmod(0o755)
    env = dict(os.environ, PATH=f"{commands}:{os.environ['PATH']}",
               TRANSFER_LOG=str(log), TRANSFER_REMOTE=str(remote))
    return script, bundle, remote, log, env


def invoke(transfer, *arguments):
    script, _, _, _, env = transfer
    return subprocess.run(["sh", str(script), *arguments], env=env, capture_output=True, text=True, timeout=10)


def test_missing_vm_destination_is_created_before_scp(transfer):
    _, bundle, remote, log, _ = transfer
    result = invoke(transfer)
    assert result.returncode == 0, result.stderr
    assert remote.is_dir()
    assert remote.stat().st_mode & 0o777 == 0o700
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert [call[0] for call in calls] == ["ssh", "scp"]
    assert calls[0][1] == "ilija@192.168.122.86"
    assert calls[1] == ["scp", "-r", str(bundle) + "/.",
                        "ilija@192.168.122.86:/home/ilija/profiles/ilija/cerebro_tester/bundle_for_testing/"]


@pytest.mark.parametrize("existing", ["directory", "file", "symlink", "blocked-parent"])
def test_failed_vm_preparation_prevents_scp_and_preserves_existing_data(transfer, existing):
    _, _, remote, log, _ = transfer
    remote.parent.mkdir(parents=True)
    if existing == "directory":
        remote.mkdir()
        (remote / "sentinel").write_text("preserve")
    elif existing == "file":
        remote.write_text("preserve")
    elif existing == "symlink":
        remote.symlink_to(remote.parent / "missing")
    else:
        remote.parent.rmdir()
        remote.parent.write_text("preserve")
    result = invoke(transfer)
    assert result.returncode == 1
    assert "will not be overwritten" in result.stderr
    assert [json.loads(line)[0] for line in log.read_text().splitlines()] == ["ssh"]
    if existing == "directory":
        assert (remote / "sentinel").read_text() == "preserve"
    elif existing == "symlink":
        assert remote.is_symlink()
    else:
        assert (remote if existing == "file" else remote.parent).read_text() == "preserve"


def test_print_does_not_connect_or_create_directories(transfer):
    _, _, remote, log, _ = transfer
    result = invoke(transfer, "--print")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("ssh ")
    assert "\nscp -r " in result.stdout
    assert not remote.exists()
    assert not log.exists()
