"""Separate CT-02 delivery, local preview and adversarial publication checks."""

import hashlib
import importlib.util
import json
from pathlib import Path
import shlex
import shutil
import subprocess

import pytest

from scripts import publish_vm_bundle as publisher, vm_delivery
import skill_sidecar as sidecar

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('verify_sidecar', ROOT / 'integrations/agent_skill/verify_sidecar.py')
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)


@pytest.fixture
def project(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    for directory in ('integrations/agent_skill', 'docs/skills/cerebro-agent'):
        shutil.copytree(ROOT / directory, project / directory)
    (project / 'scripts').mkdir()
    shutil.copyfile(ROOT / 'scripts/publish_vm_bundle.py', project / 'scripts/publish_vm_bundle.py')
    monkeypatch.setattr(sidecar.legacy, 'PROJECT', project)
    monkeypatch.setattr(sidecar.legacy, 'REMOTE_BUNDLE', tmp_path / 'vm/bundle_for_testing')
    monkeypatch.setattr(publisher, '_validate_next_ancestors', lambda _: None)
    return project


@pytest.mark.parametrize('flag', ['--print', '--dry-run'])
def test_skill_only_preview_needs_no_candidate_and_no_network(project, monkeypatch, capsys, flag):
    monkeypatch.setattr(vm_delivery, 'selected_bundle', lambda _: pytest.fail('candidate accessed'))
    monkeypatch.setattr(sidecar.subprocess, 'run', lambda *a, **k: pytest.fail('network accessed'))
    monkeypatch.setattr('sys.argv', ['vm_delivery.py', '--host', 'user@vm', '--skill-only', flag])
    assert vm_delivery.main() == 0
    record = json.loads(capsys.readouterr().out)['skill']
    assert record['destination'].endswith('/vm/agent_skill_for_testing')
    assert record['skill_version'] == 'ct01-996a065'
    assert 'integrations/agent_skill/evaluation/SCENARIOS.md' in record['files']
    assert 'integrations/agent_skill/runtime.py' in record['files']
    assert not any('scripts/validate.py' in name for name in record['files'])
    assert not sidecar.legacy.REMOTE_BUNDLE.parent.exists()


@pytest.mark.parametrize('tamper', ['payload', 'manifest', 'missing', 'extra', 'symlink', 'hardlink', 'unsafe-stage', 'scp-failure', None])
def test_staged_transfer_preserves_application_and_previous_sidecar(project, monkeypatch, tamper):
    destination = sidecar.legacy.REMOTE_BUNDLE.parent / 'agent_skill_for_testing'
    destination.mkdir(parents=True, mode=0o700)
    destination.parent.chmod(0o700)
    (destination / 'previous').write_text('preserve')
    application = sidecar.legacy.REMOTE_BUNDLE
    application.mkdir(mode=0o700)
    (application / 'A6-R2').write_bytes(b'sealed application')
    calls = []

    def transport(command, **options):
        calls.append(command)
        if command[0] == 'scp':
            incoming = Path(command[-1].split(':', 1)[1])
            shutil.copytree(Path(command[-2]), incoming, dirs_exist_ok=True)
            file = incoming / 'integrations/agent_skill/install.py'
            if tamper == 'payload':
                file.write_text('tampered')
            elif tamper == 'manifest':
                (incoming / 'SHA256SUMS').write_text('wrong')
            elif tamper == 'missing':
                file.unlink()
            elif tamper == 'extra':
                (incoming / 'unexpected').touch()
            elif tamper in {'symlink', 'hardlink'}:
                file.unlink()
                target = incoming / 'integrations/agent_skill/README.md'
                file.symlink_to(target) if tamper == 'symlink' else file.hardlink_to(target)
            elif tamper == 'scp-failure':
                raise subprocess.CalledProcessError(1, command)
        else:
            args = shlex.split(command[-1])
            if args[3] == 'stage':
                stage = publisher.stage(Path(args[4]), next_delivery=True)
                if tamper == 'unsafe-stage':
                    stage = stage.parent / 'unexpected'
                return subprocess.CompletedProcess(command, 0, stdout=f'{stage}\n'.encode())
            publisher.publish(Path(args[4]), Path(args[5]), args[6], next_delivery=True)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(sidecar.subprocess, 'run', transport)
    with sidecar.prepared(project, 'user@vm') as (record, root):
        verifier.verify(root, record['sha256'])
        if tamper:
            with pytest.raises((OSError, ValueError, subprocess.CalledProcessError)):
                sidecar.transfer(project, record, root)
            assert (destination / 'previous').read_text() == 'preserve'
            assert not list(destination.parent.glob('agent_skill_for_testing_history/*'))
        else:
            sidecar.transfer(project, record, root)
            verifier.verify(destination, record['sha256'])
            assert list(destination.parent.glob('agent_skill_for_testing_history/*/agent_skill_for_testing/previous'))
            assert (destination / '.next-transfer-sha256').read_text().startswith(record['sha256'])
    assert (application / 'A6-R2').read_bytes() == b'sealed application'
    assert calls[0][0] == 'ssh'


def test_pinned_skill_corruption_refused_before_network(project):
    (project / 'docs/skills/cerebro-agent/SKILL.md').write_text('modified')
    with pytest.raises(ValueError, match='Pinned skill differs'):
        with sidecar.prepared(project, 'user@vm'):
            pytest.fail('must not prepare invalid documentation')


@pytest.mark.parametrize('fault', ['corrupt', 'extra', 'missing', 'receipt'])
def test_independent_vm_verifier_rejects_tampering(project, fault):
    with sidecar.prepared(project, 'user@vm') as (record, root):
        if fault == 'corrupt':
            (root / 'integrations/agent_skill/install.py').write_text('changed')
        elif fault == 'extra':
            (root / 'extra').touch()
        elif fault == 'missing':
            (root / 'integrations/agent_skill/runtime.py').unlink()
        else:
            (root / '.next-transfer-sha256').write_text('wrong digest')
        with pytest.raises(ValueError):
            verifier.verify(root, record['sha256'])


def test_combined_preflight_and_transfer_order(project, monkeypatch, capsys):
    calls = []

    def application(*args, print_only):
        calls.append('application-preview' if print_only else 'application-transfer')
        return {'sha256': 'application-digest'}

    monkeypatch.setattr(vm_delivery, 'transfer', application)
    monkeypatch.setattr(sidecar, 'transfer', lambda *a: calls.append('skill-transfer'))
    monkeypatch.setattr('sys.argv', ['vm_delivery.py', '--host', 'user@vm', '--with-skill'])
    assert vm_delivery.main() == 0
    assert calls == ['application-preview', 'application-transfer', 'skill-transfer']
    assert json.loads(capsys.readouterr().out)['application']['sha256'] == 'application-digest'


def test_prepared_copy_is_pinned_against_source_edits(project):
    with sidecar.prepared(project, 'user@vm') as (record, root):
        source = project / 'integrations/agent_skill/install.py'
        before = source.read_bytes()
        source.write_text('changed during transfer')
        assert (root / 'integrations/agent_skill/install.py').read_bytes() == before
        assert hashlib.sha256((root / 'SHA256SUMS').read_bytes()).hexdigest() == record['sha256']
