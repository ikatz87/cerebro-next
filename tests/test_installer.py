"""Installer checks that never write to system locations."""

import os
from pathlib import Path
import subprocess


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_installer_shell_syntax():
    result = subprocess.run(
        ["/bin/bash", "-n", str(PROJECT_ROOT / "install.sh")],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_missing_python_aborts_before_mutating_commands(tmp_path):
    source = tmp_path / "source"
    (source / "cerebro" / "core").mkdir(parents=True)
    commands = tmp_path / "commands"
    commands.mkdir()
    calls = tmp_path / "calls"
    for name in ("sudo", "mkdir", "cp", "env", "tee", "chmod", "touch", "systemctl"):
        executable = commands / name
        executable.write_text(
            '#!/bin/bash\nprintf "%s\\n" "$0" >> "$QA_CALLS"\nexit 99\n',
            encoding="utf-8",
        )
        executable.chmod(0o755)
    target = tmp_path / "installation"
    environment = {
        **os.environ,
        "PATH": str(commands),
        "QA_CALLS": str(calls),
        "CEREBRO_INSTALL_DIR": str(target),
    }
    result = subprocess.run(
        ["/bin/bash", str(PROJECT_ROOT / "install.sh")],
        cwd=source,
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0
    assert "Python 3.12" in result.stderr
    assert not calls.exists(), "Incomplete installer invoked a mutating command"
    assert not target.exists()


def test_repository_installer_help_runs_from_unrelated_directory(tmp_path):
    result = subprocess.run(
        [str(PROJECT_ROOT / "install.sh"), "--help"], cwd=tmp_path,
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "--prefix" in result.stdout
    assert list(tmp_path.iterdir()) == []
