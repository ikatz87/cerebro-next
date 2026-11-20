"""Verify single-command bundle installation with a disposable home directory."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts.build_bundle import build_bundle
from scripts.install_cli import install


@pytest.mark.parametrize("entrypoint", ["python", "shell"])
def test_single_command_install_with_default_destinations(tmp_path, entrypoint, installer_path_rejection):
    project = Path(__file__).resolve().parents[1]
    wheels = Path(os.environ.get("CEREBRO_TEST_WHEEL_SOURCE", project / ".artifacts/wheels"))
    bundle = tmp_path / "bundle with spaces"
    build_bundle(bundle, wheels.resolve())
    home = tmp_path / "home with spaces"
    home.mkdir(mode=0o700)
    environment = {**os.environ, "HOME": str(home)}
    command = (
        ["bash", str(bundle / "install.sh")]
        if entrypoint == "shell" else [sys.executable, "-I", str(bundle / "install_cli.py")]
    )
    help_result = subprocess.run(
        [*command, "--help"], cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=30,
    )
    assert help_result.returncode == 0, help_result.stderr
    assert "--prefix" in help_result.stdout
    assert not (home / ".local").exists()
    result = subprocess.run(
        command, env=environment, cwd=tmp_path, capture_output=True, text=True, timeout=120, umask=0o002,
    )
    if installer_path_rejection is not None:
        assert result.returncode == 1, result.stderr
        assert f"CLI installation failed: {installer_path_rejection}" in result.stderr
        assert not (home / ".local").exists()
        pytest.skip(f"Real installer refused an unmapped system owner: {installer_path_rejection}")
    assert result.returncode == 0, result.stderr
    launcher = home / ".local/bin/cerebro"
    assert launcher.is_file()
    for directory in (home / ".local", home / ".local/share", home / ".local/bin"):
        assert directory.stat().st_mode & 0o777 == 0o700
    assert "export PATH=" in result.stdout
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    for arguments in (["--version"], ["modules", "install", "contacts", "--yes"], ["modules", "contacts", "list"]):
        check = subprocess.run(
            [str(launcher), *arguments], cwd=workspace, env=environment,
            capture_output=True, text=True, timeout=30,
        )
        assert check.returncode == 0, check.stderr
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    original = database.read_bytes()
    repeated = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=30)
    assert repeated.returncode == 0
    assert "already_installed" in repeated.stdout
    assert database.read_bytes() == original


@pytest.mark.usefixtures("model_system_ancestor_ownership")
def test_invalid_layout_does_not_create_directories(tmp_path):
    prefix = tmp_path / "application"
    with pytest.raises(ValueError, match="outside the installation prefix"):
        install(tmp_path, prefix, prefix / "commands")
    assert not prefix.exists()
