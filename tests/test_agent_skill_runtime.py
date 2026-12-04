"""Resolve existing launcher environments without running Hermes or creating profiles."""

import importlib.util
from pathlib import Path
import sys
import venv

import pytest

SPEC = importlib.util.spec_from_file_location('ct02_runtime', Path(__file__).resolve().parents[1] / 'integrations/agent_skill/runtime.py')
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)


@pytest.fixture
def installation(tmp_path):
    source = tmp_path / 'source'
    (source / 'hermes_cli').mkdir(parents=True)
    (source / 'hermes_cli/__init__.py').touch()
    environment = tmp_path / 'external-environment'
    venv.EnvBuilder(with_pip=False, symlinks=True).create(environment)
    site = environment / f'lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages'
    (site / 'hermes_cli').symlink_to(source / 'hermes_cli', target_is_directory=True)
    launcher = tmp_path / 'hermes'
    return source, environment / 'bin/python', launcher


@pytest.mark.parametrize('style', ['shebang', 'symlink', 'shell', 'env'])
def test_launcher_selects_and_verifies_actual_external_environment(installation, monkeypatch, style):
    source, python, launcher = installation
    marker = source / 'CLI-MUST-NOT-RUN'
    if style == 'shell':
        launcher.write_text(f'#!/bin/sh\nHERMES_RUNTIME="{python.parent.parent}"\nexec "$HERMES_RUNTIME/bin/python" -m hermes_cli "$@"\n')
    elif style == 'env':
        launcher.write_text('#!/usr/bin/env python\nraise RuntimeError("CLI executed")\n')
        monkeypatch.setenv('PATH', str(python.parent))
    else:
        launcher.write_text(f'#!{python}\nfrom pathlib import Path\nPath({str(marker)!r}).touch()\n')
    launcher.chmod(0o700)
    if style == 'symlink':
        target = launcher.with_name('real-hermes')
        launcher.rename(target)
        launcher.symlink_to(target)
    assert runtime.resolve_python(source, launcher=launcher) == python
    assert not marker.exists()
    assert not (source / '__pycache__').exists()


def test_path_discovery_and_explicit_interpreter(installation, monkeypatch):
    source, python, launcher = installation
    launcher.write_text(f'#!{python}\n# Synthetic entry point\n')
    launcher.chmod(0o700)
    monkeypatch.setenv('PATH', str(launcher.parent))
    assert runtime.resolve_python(source) == python
    launcher.unlink()
    assert runtime.resolve_python(source, python=python) == python
    with pytest.raises(runtime.RuntimeRefusal, match='launcher not found'):
        runtime.resolve_python(source)


@pytest.mark.parametrize('body', [
    '#!/bin/sh\nexec "$UNKNOWN/bin/python" "$@"\n',
    '#!/bin/sh\nexec /one/bin/python "$@"\nexec /two/bin/python "$@"\n',
    '#!/bin/sh\nexec uv run hermes "$@"\n',
    '#!/bin/sh\nRUNTIME=$(touch /must-not-run)\nexec "$RUNTIME/python" "$@"\n',
    '#!/bin/sh\nif true; then\nexec /one/python "$@"\nfi\n',
    '#!/bin/sh\nexec python "$@"\n',
])
def test_unresolved_or_ambiguous_shell_launcher_refuses_without_execution(tmp_path, body):
    launcher = tmp_path / 'hermes'
    launcher.write_text(body)
    launcher.chmod(0o700)
    with pytest.raises(runtime.RuntimeRefusal):
        runtime.launcher_python(launcher)


def test_foreign_or_missing_interpreter_refused(installation):
    source, python, _ = installation
    with pytest.raises(runtime.RuntimeRefusal, match='Cannot verify'):
        runtime.resolve_python(source / 'other', python=python)
    with pytest.raises(runtime.RuntimeRefusal, match='unavailable'):
        runtime.resolve_python(source, python=source / 'missing')
    with pytest.raises(runtime.RuntimeRefusal, match='Cannot verify'):
        runtime.resolve_python(source, python=Path(sys.executable))
