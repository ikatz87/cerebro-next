"""The checkout prepares its own offline build dependencies in a disposable venv."""

from pathlib import Path
import subprocess

import pytest

from cerebro import __version__

from scripts.install_cli import _prepare_source


PROJECT = Path(__file__).resolve().parents[1]


def test_checkout_prepares_an_offline_bundle_without_manual_dependencies(tmp_path):
    bundle = _prepare_source(PROJECT, tmp_path)
    application, = (bundle / "wheels").glob("cerebro_engine-*.whl")
    assert application.name.startswith(f"cerebro_engine-{__version__}-")
    assert f"cerebro-engine=={__version__} --hash=sha256:" in (bundle / "requirements.txt").read_text()
    result = subprocess.run(
        [str(bundle / "install.sh"), "--help"], cwd=tmp_path,
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "--prefix" in result.stdout


def test_missing_offline_wheels_fail_before_creating_builder(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    with pytest.raises(ValueError, match="Offline wheels are missing"):
        _prepare_source(source, tmp_path)
    assert list(tmp_path.iterdir()) == [source]
