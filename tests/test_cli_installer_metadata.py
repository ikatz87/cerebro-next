"""Installation metadata stays private even with a group-writable umask."""

import os
from pathlib import Path
from unittest.mock import Mock
import subprocess
import venv

from scripts import install_cli


def test_installer_explicitly_protects_metadata(tmp_path, monkeypatch):
    original_lstat = Path.lstat

    def trusted_system_lstat(path):
        info = original_lstat(path)
        if path in (Path("/"), Path("/tmp")):
            values = list(info)
            values[4] = 0
            return os.stat_result(values)
        return info

    monkeypatch.setattr(Path, "lstat", trusted_system_lstat)
    # Exercise real venv metadata creation; dependency installation is irrelevant
    # to this unit test and is covered by the installed-bundle tests.
    builder = venv.EnvBuilder(with_pip=False)
    monkeypatch.setattr(install_cli.venv, "EnvBuilder", lambda **kwargs: builder)
    monkeypatch.setattr(install_cli.subprocess, "run", Mock(return_value=subprocess.CompletedProcess([], 0, "Cerebro 0.1.0\n", "")))
    bundle = tmp_path / "bundle"
    (bundle / "wheels").mkdir(parents=True)
    (bundle / "wheels/cerebro_engine-0.1.0-py3-none-any.whl").touch()
    (bundle / "requirements.txt").write_text("test placeholder\n")
    prefix = tmp_path / "application"
    old_umask = os.umask(0o002)
    try:
        install_cli.install(bundle, prefix, tmp_path / "commands")
    finally:
        os.umask(old_umask)
    for name in ("pyvenv.cfg", "cerebro-install.json"):
        assert (prefix / "current" / name).stat().st_mode & 0o777 == 0o600
    assert (prefix / "cerebro-install.json").stat().st_mode & 0o777 == 0o600
