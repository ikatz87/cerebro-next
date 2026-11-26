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
    from scripts.build_bundle import TESTING_FILES
    source = Path(__file__).resolve().parents[1]
    (project / "scripts").mkdir()
    shutil.copyfile(source / "scripts/build_bundle.py", project / "scripts/build_bundle.py")
    shutil.copytree(source / "docs", project / "docs")
    shutil.copytree(source / "cerebro/skills", project / "cerebro/skills")
    for name in TESTING_FILES:
        (project / name).write_text(f"current {name}\n")
        (bundle / name).write_text(f"old {name}\n")
    (bundle / "TESTER_README.md").write_text("old tester guide\n")
    (bundle / "docs").mkdir()
    (bundle / "docs/marker.md").write_text("preserve existing material\n")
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
import shutil
with open(os.environ['TRANSFER_LOG'], 'a') as stream:
    stream.write(json.dumps([Path(sys.argv[0]).name, *sys.argv[1:]]) + '\\n')
if Path(sys.argv[0]).name == 'ssh':
    command = sys.argv[2].replace('/home/ilija/profiles/ilija/cerebro_tester',
                                  str(Path(os.environ['TRANSFER_REMOTE']).parent))
    sys.exit(subprocess.run(['sh', '-c', command]).returncode)
else:
    destination = Path(os.environ['TRANSFER_REMOTE'])
    for entry in Path(sys.argv[2]).iterdir():
        if entry.is_dir():
            shutil.copytree(entry, destination / entry.name, dirs_exist_ok=True)
        else:
            shutil.copyfile(entry, destination / entry.name)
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
    assert (remote / "REAL_TEST.txt").read_text() == "current REAL_TEST.txt\n"
    assert (remote / "TESTER_README.md").read_bytes() == (bundle.parent.parent / "docs/testing/TESTER_README.md").read_bytes()
    assert (remote / "docs/graph/RELATIONSHIPS.md").is_file()
    skill = bundle.parent.parent / "cerebro/skills/application.md"
    assert (remote / "docs/skills/cerebro-application/SKILL.md").read_bytes() == skill.read_bytes()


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
    _, bundle, remote, log, _ = transfer
    before = (bundle / "REAL_TEST.txt").read_bytes()
    result = invoke(transfer, "--print")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("ssh ")
    assert "\nscp -r " in result.stdout
    assert not remote.exists()
    assert not log.exists()
    assert (bundle / "REAL_TEST.txt").read_bytes() == before



def test_missing_tester_context_blocks_transfer_before_ssh(transfer):
    _, bundle, _, log, _ = transfer
    (bundle / "REAL_TEST.txt").unlink()
    result = invoke(transfer)
    assert result.returncode == 1 and not log.exists()


def test_missing_source_context_blocks_transfer_before_ssh(transfer):
    script, _, _, log, _ = transfer
    (script.parent / "REAL_TEST.txt").unlink()
    result = invoke(transfer)
    assert result.returncode == 1 and not log.exists()
    assert "documentation is incomplete" in result.stderr


def test_expected_bundle_matches_preview_and_transfer(transfer):
    _, bundle, remote, log, _ = transfer
    preview = invoke(transfer, "--expect-bundle", bundle.name, "--print")
    assert preview.returncode == 0, preview.stderr
    assert f"{bundle}/." in preview.stdout
    assert not log.exists() and not remote.exists()
    result = invoke(transfer, "--expect-bundle", bundle.name)
    assert result.returncode == 0, result.stderr
    assert (remote / "install.sh").is_file()


def test_expected_bundle_mismatch_fails_before_refresh_or_transfer(transfer):
    _, bundle, remote, log, _ = transfer
    result = invoke(transfer, "--expect-bundle", "another-worktree-bundle")
    assert result.returncode == 1
    assert all(name in result.stderr for name in ("another-worktree-bundle", bundle.name))
    assert (bundle / "REAL_TEST.txt").read_text() == "old REAL_TEST.txt\n"
    assert not log.exists() and not remote.exists()
