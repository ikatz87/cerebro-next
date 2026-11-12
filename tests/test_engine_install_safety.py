"""PATH setup preserves unrelated settings and rejects unsafe targets before writes."""

import os
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import install_cli


@pytest.fixture
def shell_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("SHELL", "/bin/bash")
    original = Path.lstat

    def system_ownership(path):
        info = original(path)
        if path in (Path("/"), Path("/tmp")) and info.st_uid == 65534:
            values = list(info)
            values[4] = 0
            return os.stat_result(values)
        return info

    monkeypatch.setattr(Path, "lstat", system_ownership)
    return home


def test_path_setup_preserves_content_and_is_idempotent(shell_home):
    rc = shell_home / ".bashrc"
    rc.write_text("# Existing user setting\nexport EXAMPLE=value\n")
    rc.chmod(0o600)
    commands = shell_home / ".local/bin"
    assert install_cli.configure_path(commands)
    first = {name: (shell_home / name).read_bytes() for name in (".profile", ".bashrc")}
    assert not install_cli.configure_path(commands)
    assert first == {name: (shell_home / name).read_bytes() for name in first}
    assert rc.read_text().startswith("# Existing user setting\nexport EXAMPLE=value\n")
    assert rc.read_text().count("# Cerebro CLI PATH") == 1


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "writable"])
def test_unsafe_shell_file_is_rejected_before_any_path_write(shell_home, kind):
    source = shell_home / "unrelated"
    source.write_text("preserve\n")
    source.chmod(0o600)
    rc = shell_home / ".bashrc"
    if kind == "symlink":
        rc.symlink_to(source)
    elif kind == "hardlink":
        os.link(source, rc)
    else:
        rc.write_text("preserve\n")
        rc.chmod(0o666)
    with pytest.raises(ValueError, match="Cannot safely"):
        install_cli.configure_path(shell_home / ".local/bin")
    assert source.read_text() == "preserve\n"
    assert not (shell_home / ".profile").exists()


def test_path_preflight_rejects_before_engine_install(shell_home, monkeypatch):
    (shell_home / ".bashrc").symlink_to(shell_home / "absent")
    engine = Mock()
    monkeypatch.setattr(install_cli, "install", engine)
    monkeypatch.setattr(install_cli.sys, "argv", ["install_cli.py", "--bundle", str(shell_home)])
    with pytest.raises(SystemExit) as error:
        install_cli.main()
    assert error.value.code == 1
    engine.assert_not_called()
    assert not (shell_home / ".local").exists()


def test_existing_command_path_needs_no_shell_changes(shell_home, monkeypatch):
    commands = shell_home / "bin"
    monkeypatch.setenv("PATH", f"{commands}:/usr/bin")
    assert not install_cli.configure_path(commands)
    assert list(shell_home.iterdir()) == []


def test_bash_login_file_and_zsh_startup_are_supported(shell_home, monkeypatch):
    login = shell_home / ".bash_profile"
    login.write_text("# Existing login settings\n")
    login.chmod(0o600)
    assert install_cli.configure_path(shell_home / "bin")
    assert "# Existing login settings" in login.read_text()
    assert not (shell_home / ".profile").exists()
    monkeypatch.setenv("SHELL", "/bin/zsh")
    assert install_cli.configure_path(shell_home / "bin")
    assert (shell_home / ".zshrc").is_file()
