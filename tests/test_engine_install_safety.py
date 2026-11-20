"""PATH setup preserves unrelated settings and rejects unsafe targets before writes."""

import hashlib
import json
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


@pytest.mark.parametrize("failure", ["module", "ensurepip", "system_exit", "pip"])
def test_dependency_probe_explains_missing_venv_and_leaves_home_untouched(shell_home, monkeypatch, failure):
    import subprocess

    if failure == "module":
        monkeypatch.setattr(install_cli, "venv", None)
    elif failure == "system_exit":
        monkeypatch.setattr(install_cli.venv, "EnvBuilder", Mock(side_effect=SystemExit(1)))
    elif failure == "ensurepip":
        monkeypatch.setattr(install_cli.venv, "EnvBuilder", Mock(side_effect=ValueError(
            "The virtual environment was not created successfully because ensurepip is not available.")))
    else:
        monkeypatch.setattr(install_cli.subprocess, "run", Mock(side_effect=subprocess.CalledProcessError(
            1, ["pip"], stderr="No module named pip")))
    with pytest.raises(ValueError, match="sudo apt install python3-venv"):
        install_cli.check_dependencies()
    assert list(shell_home.iterdir()) == []


@pytest.mark.parametrize("answer,accepted", [("y", True), ("yes", True), ("n", False), ("", False)])
def test_path_setup_requires_explicit_consent(shell_home, monkeypatch, answer, accepted):
    monkeypatch.setattr("builtins.input", lambda: answer)
    assert install_cli._confirm_path(install_cli._path_updates(shell_home / "bin")) is accepted
    assert list(shell_home.iterdir()) == []


def test_path_eof_declines(shell_home, monkeypatch):
    monkeypatch.setattr("builtins.input", Mock(side_effect=EOFError))
    assert not install_cli._confirm_path(install_cli._path_updates(shell_home / "bin"))


@pytest.mark.parametrize("entry", ['export PATH="$HOME/.local/bin:$PATH"',
                                   'PATH="${HOME}/.local/bin:$PATH"', 'export PATH=~/.local/bin:$PATH'])
def test_existing_user_path_line_is_not_duplicated(shell_home, entry):
    for name in (".profile", ".bashrc"):
        (shell_home / name).write_text(entry + "\n")
        (shell_home / name).chmod(0o600)
    assert not install_cli.configure_path(shell_home / ".local/bin")
    assert (shell_home / ".bashrc").read_text() == entry + "\n"


def test_partial_path_configuration_rolls_back(shell_home, monkeypatch):
    rc = shell_home / ".bashrc"
    rc.write_text("# user configuration\n")
    rc.chmod(0o600)
    original_open = os.open

    def fail_second(path, *args, **kwargs):
        if path == shell_home / ".profile":
            raise OSError("simulated shell write failure")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(install_cli.os, "open", fail_second)
    with pytest.raises(OSError, match="simulated"):
        install_cli.configure_path(shell_home / "bin")
    assert rc.read_text() == "# user configuration\n"
    assert not (shell_home / ".profile").exists()


def test_rollback_removes_only_partial_block_written_by_attempt(shell_home):
    rc = shell_home / ".bashrc"
    original = "# user settings\n"
    block = "\n# Cerebro CLI PATH\nexport PATH=/example:$PATH\n"
    rc.write_text(original + block[:12])
    rc.chmod(0o600)
    info = rc.stat()
    install_cli._rollback_path_updates([(rc, block, original, True, (info.st_dev, info.st_ino))])
    assert rc.read_text() == original
    assert rc.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("shell", ["bash", "zsh"])
def test_sourcing_path_block_twice_does_not_duplicate_entry(shell_home, monkeypatch, shell):
    import shlex
    import shutil
    import subprocess

    executable = shutil.which(shell)
    if executable is None:
        pytest.skip(f"{shell} is unavailable")
    monkeypatch.setenv("SHELL", f"/bin/{shell}")
    commands = shell_home / "commands with ' quote"
    install_cli.configure_path(commands)
    rc = shell_home / (".bashrc" if shell == "bash" else ".zshrc")
    result = subprocess.run([executable, "-c", f'. {shlex.quote(str(rc))}; . {shlex.quote(str(rc))}; printf "%s" "$PATH"'],
                            check=True, capture_output=True, text=True)
    assert result.stdout.split(":").count(str(commands)) == 1


def test_main_missing_ensurepip_reports_recovery_without_installing(shell_home, monkeypatch, capsys):
    engine = Mock()
    monkeypatch.setattr(install_cli, "install", engine)
    monkeypatch.setattr(install_cli.venv, "EnvBuilder", Mock(side_effect=SystemExit(1)))
    monkeypatch.setattr("builtins.input", lambda: "n")
    monkeypatch.setattr(install_cli.sys, "argv", ["install_cli.py", "--bundle", str(shell_home)])
    with pytest.raises(SystemExit) as error:
        install_cli.main()
    assert error.value.code == 1
    assert "sudo apt install python3-venv" in capsys.readouterr().err
    engine.assert_not_called()
    assert list(shell_home.iterdir()) == []


@pytest.mark.parametrize(("version", "payload", "requirements", "legacy", "failure"), [
    ("0.4.5", b"installed wheel", b"", False, None),
    ("0.4.5", b"different wheel", b"", False, "pinned requirements differ"),
    ("0.4.5", b"installed wheel", b"changed pins", False, "pinned requirements differ"),
    ("0.4.5", b"installed wheel", b"", True, "lacks a runtime artifact fingerprint"),
    ("0.4.4", b"older wheel", b"", False, "Downgrade rejected"),
])
def test_existing_runtime_release_guard(shell_home, monkeypatch, version, payload, requirements, legacy, failure):
    prefix, bin_dir, bundle = (shell_home / name for name in ("engine", "bin", "bundle"))
    for directory in (prefix, bin_dir, bundle / "wheels"):
        directory.mkdir(mode=0o700, parents=True)
    (bundle / "requirements.txt").write_bytes(requirements)
    (bundle / "wheels" / f"cerebro_engine-{version}-py3-none-any.whl").write_bytes(payload)
    launcher = bin_dir / "cerebro"
    launcher.write_text(install_cli._launcher_content(prefix))
    (prefix / "pyvenv.cfg").touch()
    receipt = prefix / "cerebro-install.json"
    record = {"application": "cerebro-engine", "layout": 1, "version": "0.4.5",
              "prefix": str(prefix), "launcher": str(launcher), "entries": {}}
    if not legacy:
        application_hash = hashlib.sha256(b"installed wheel").hexdigest()
        requirements_hash = hashlib.sha256(b"").hexdigest()
        record["runtime_artifact_sha256"] = hashlib.sha256(f"{application_hash}:{requirements_hash}".encode()).hexdigest()
    receipt.write_text(json.dumps(record))
    for path in (receipt, launcher, prefix / "pyvenv.cfg"):
        path.chmod(0o600)
    workspace_file = shell_home / "workspace-data"
    workspace_file.write_text("preserve")
    before = {path: path.read_bytes() for path in (receipt, launcher, workspace_file)}
    inspect = Mock(side_effect=[
        Mock(stdout=json.dumps({"targets": {"application": str(prefix), "launcher": str(launcher)}})),
        Mock(stdout="Cerebro 0.4.5\n"),
    ])
    monkeypatch.setattr(install_cli, "_run", inspect)
    prepare = Mock(side_effect=AssertionError("Candidate preparation must not run"))
    monkeypatch.setattr(install_cli.venv, "EnvBuilder", prepare)
    if failure:
        with pytest.raises(ValueError, match=failure):
            install_cli.install(bundle, prefix, bin_dir)
    else:
        assert install_cli.install(bundle, prefix, bin_dir) == "already_installed"
    assert inspect.call_count == 2
    prepare.assert_not_called()
    assert {path: path.read_bytes() for path in before} == before


@pytest.mark.parametrize("kind", ["symlink", "fifo"])
def test_runtime_artifact_must_be_a_regular_file(shell_home, kind):
    bundle = shell_home / "bundle"
    wheels = bundle / "wheels"
    wheels.mkdir(mode=0o700, parents=True)
    (bundle / "requirements.txt").touch()
    application = wheels / "cerebro_engine-0.4.5-py3-none-any.whl"
    if kind == "symlink":
        other = shell_home / "other"
        other.touch()
        application.symlink_to(other)
        failure = OSError
    else:
        os.mkfifo(application, mode=0o600)
        failure = ValueError
    with pytest.raises(failure):
        install_cli.install(bundle, shell_home / "engine", shell_home / "commands")
    assert not (shell_home / "engine").exists()
    assert not (shell_home / "commands").exists()
