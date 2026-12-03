"""Synthetic CT-02 deployment lifecycle; no Hermes/VM/profile side effects."""

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import shutil

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('ct02_install', ROOT / 'integrations/agent_skill/install.py')
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)
PACKAGE = ROOT / 'docs/skills/cerebro-agent'
RELEASE = json.loads((ROOT / 'integrations/agent_skill/release.json').read_text())


class SyntheticHermes:
    """Model only the bridge protocol; real upstream functions have separate tests."""
    def __init__(self, profile):
        self.profile = profile
        self.config = profile / 'config.yaml'
        self.fail = None
        self.calls = []

    def read(self):
        return json.loads(self.config.read_text())

    def write(self, value):
        self.config.write_text(json.dumps(value))

    def call(self, action, **fields):
        self.calls.append(action)
        raw = self.read()
        skills = raw.get('skills', {})
        auto = dict(exists='auto_load' in skills, value=skills.get('auto_load'))
        if action == 'set_auto':
            assert auto == fields['expected']
            target = fields['value']
            if target['exists']:
                raw.setdefault('skills', {})['auto_load'] = target['value']
            else:
                raw.get('skills', {}).pop('auto_load', None)
            self.write(raw)
            if self.fail == 'after_config':
                raise RuntimeError('Injected committed config interruption')
        if action == 'verify':
            if self.fail == 'verify':
                raise RuntimeError('Injected loader failure')
            assert 'cerebro-agent' in auto['value']
            assert (self.profile / 'skills/cerebro-agent/SKILL.md').exists()
        return dict(auto=auto, other_sha256='synthetic', main_preloaded=action == 'verify')


@pytest.fixture(autouse=True)
def private_test_umask():
    previous = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(previous)


@pytest.fixture
def deployed(tmp_path):
    profile = tmp_path / 'profile'
    profile.mkdir(mode=0o700)
    config = {'model': {'default': 'synthetic'}, 'skills': {'disabled': ['unrelated']},
              'mcp_servers': {'cerebro-next': {'command': '/synthetic/bin/cerebro-next',
                                            'args': ['mcp', 'serve-bound', 'synthetic-binding']}}}
    (profile / 'config.yaml').write_text(json.dumps(config))
    bridge = SyntheticHermes(profile)
    return installer.Deployment(profile, bridge), bridge, config


def install(deployment, **kwargs):
    return deployment.change(PACKAGE, deepcopy(RELEASE), **kwargs)


def test_source_is_exact_ct01_release():
    installer.manifest(RELEASE)
    assert RELEASE['source_commit'] == '996a065272396604915f9fe3375f23b7f5991cad'
    for name, digest in RELEASE['files'].items():
        assert installer.sha((PACKAGE / name).read_bytes()) == digest
    assert not any(x.startswith('scripts/') for x in RELEASE['files'])


def test_preview_is_readonly_and_requires_yes(deployed):
    deployment, bridge, _ = deployed
    before = {str(p): p.read_bytes() for p in deployment.profile.rglob('*') if p.is_file()}
    plan = install(deployment)
    assert plan['confirmation_required'] and not plan['apply']
    assert before == {str(p): p.read_bytes() for p in deployment.profile.rglob('*') if p.is_file()}
    assert bridge.calls == ['inspect']


def test_install_idempotent_verify_uninstall_preserves_unrelated(deployed):
    deployment, bridge, original = deployed
    other = deployment.profile / 'skills/other'
    other.mkdir(parents=True)
    (other / 'SKILL.md').write_text('Unrelated skill')
    assert install(deployment, yes=True)['apply']
    assert deployment.status()['version'] == RELEASE['version']
    before = {str(p): p.read_bytes() for p in deployment.profile.rglob('*') if p.is_file()}
    assert install(deployment, yes=True)['action'] == 'unchanged'
    assert before == {str(p): p.read_bytes() for p in deployment.profile.rglob('*') if p.is_file()}
    edited = bridge.read()
    edited['skills']['auto_load'].append('owner-added')
    edited['extra'] = {'owner': 'new setting'}
    bridge.write(edited)
    assert deployment.change(remove=True, yes=True)['apply']
    actual = bridge.read()
    assert actual['mcp_servers'] == original['mcp_servers']
    assert actual['model'] == original['model']
    assert actual['skills'] == {'disabled': ['unrelated'], 'auto_load': ['owner-added']}
    assert actual['extra'] == {'owner': 'new setting'}
    assert (other / 'SKILL.md').read_text() == 'Unrelated skill'
    assert not deployment.status()['installed']
    assert deployment.change(remove=True, yes=True)['action'] == 'unchanged'
    assert deployment.archive(RELEASE['version'])
    assert install(deployment, yes=True)['apply']


@pytest.mark.parametrize('initial', [[], ['unrelated'], ['cerebro-agent'], ['unrelated', 'cerebro-agent']])
def test_original_autoload_ownership_preserved(deployed, initial):
    deployment, bridge, _ = deployed
    raw = bridge.read()
    raw['skills']['auto_load'] = initial[:]
    bridge.write(raw)
    install(deployment, yes=True)
    deployment.change(remove=True, yes=True)
    assert bridge.read()['skills']['auto_load'] == initial


def test_absent_autoload_restored(deployed):
    deployment, bridge, original = deployed
    install(deployment, yes=True)
    deployment.change(remove=True, yes=True)
    assert bridge.read() == original


def test_upgrade_and_rollback_preserve_versions(deployed, tmp_path):
    deployment, _, _ = deployed
    install(deployment, yes=True)
    newer = tmp_path / 'newer'
    shutil.copytree(PACKAGE, newer)
    (newer / 'SKILL.md').write_bytes((newer / 'SKILL.md').read_bytes() + b'\nSynthetic upgrade.\n')
    release = deepcopy(RELEASE)
    release['version'] = 'synthetic-v2'
    release['files']['SKILL.md'] = installer.sha((newer / 'SKILL.md').read_bytes())
    assert deployment.change(newer, release, yes=True)['version'] == 'synthetic-v2'
    assert deployment.change(rollback=RELEASE['version'], yes=True)['version'] == RELEASE['version']
    assert (deployment.active / 'SKILL.md').read_bytes() == (PACKAGE / 'SKILL.md').read_bytes()
    assert deployment.archive('synthetic-v2')
    assert deployment.change(rollback=RELEASE['version'], yes=True)['action'] == 'unchanged'


@pytest.mark.parametrize('tamper', ['edit', 'unknown', 'symlink', 'hardlink'])
def test_no_removal_of_changed_or_unknown_active_files(deployed, tmp_path, tamper):
    deployment, bridge, _ = deployed
    install(deployment, yes=True)
    if tamper == 'edit':
        (deployment.active / 'SKILL.md').write_text('Owner changes')
    elif tamper == 'unknown':
        (deployment.active / 'owner.txt').write_text('Preserve')
    else:
        target = tmp_path / 'owner.txt'
        target.write_text('Outside data')
        path = deployment.active / 'owner.txt'
        path.symlink_to(target) if tamper == 'symlink' else path.hardlink_to(target)
    before = bridge.config.read_bytes()
    with pytest.raises(installer.Refusal):
        deployment.change(remove=True, yes=True)
    assert bridge.config.read_bytes() == before
    assert deployment.active.exists()


def test_foreign_skill_never_adopted(deployed):
    deployment, _, _ = deployed
    deployment.active.mkdir(parents=True)
    (deployment.active / 'SKILL.md').write_text('Owned by someone else')
    with pytest.raises(installer.Refusal, match='refusing adoption'):
        install(deployment, yes=True)
    assert not deployment.state.exists()


@pytest.mark.parametrize('failure', ['after_config', 'verify'])
def test_partial_install_recovery_preserves_owner_edits(deployed, failure):
    deployment, bridge, _ = deployed
    bridge.fail = failure
    with pytest.raises(RuntimeError):
        install(deployment, yes=True)
    assert deployment.pending.exists()
    with pytest.raises(installer.Refusal, match='Interrupted'):
        deployment.status()
    with pytest.raises(installer.Refusal, match='Interrupted'):
        install(deployment, yes=True)
    raw = bridge.read()
    raw['owner_after_failure'] = True
    bridge.write(raw)
    bridge.fail = None
    assert deployment.recover()['confirmation_required']
    assert deployment.recover(yes=True)['action'] == 'recovered'
    assert bridge.read()['owner_after_failure'] is True
    assert 'auto_load' not in bridge.read()['skills']
    assert not deployment.active.exists()
    assert deployment.recover(yes=True)['action'] == 'unchanged'
    assert deployment.archive(RELEASE['version'])
    assert install(deployment, yes=True)['apply']


def test_failed_upgrade_restores_original_active(deployed, monkeypatch):
    deployment, bridge, _ = deployed
    install(deployment, yes=True)
    # Change only the activation point; no synthetic release needs publication.
    bridge.fail = 'verify'
    raw = bridge.read()
    raw['skills']['auto_load'].remove('cerebro-agent')
    bridge.write(raw)
    with pytest.raises(RuntimeError):
        install(deployment, yes=True)
    bridge.fail = None
    assert deployment.recover(yes=True)['version'] == RELEASE['version']
    assert (deployment.active / 'SKILL.md').read_bytes() == (PACKAGE / 'SKILL.md').read_bytes()


def test_recovery_refuses_concurrent_autoload_edits(deployed):
    deployment, bridge, _ = deployed
    bridge.fail = 'verify'
    with pytest.raises(RuntimeError):
        install(deployment, yes=True)
    raw = bridge.read()
    raw['skills']['auto_load'].append('owner-after-interruption')
    bridge.write(raw)
    bridge.fail = None
    with pytest.raises(installer.Refusal, match='changed since interruption'):
        deployment.recover(yes=True)
    assert 'owner-after-interruption' in bridge.read()['skills']['auto_load']


def test_same_version_changed_content_rejected_before_mutation(deployed):
    deployment, bridge, _ = deployed
    install(deployment, yes=True)
    bad = deepcopy(RELEASE)
    bad['source_commit'] = 'a' * 40
    before = bridge.config.read_bytes()
    with pytest.raises(installer.Refusal, match='different content'):
        deployment.change(PACKAGE, bad, yes=True)
    assert bridge.config.read_bytes() == before
    assert not deployment.pending.exists()


def test_path_traversal_and_symlink_rejected(tmp_path):
    release = deepcopy(RELEASE)
    release['files']['../owner.txt'] = 'a' * 64
    with pytest.raises(installer.Refusal):
        installer.manifest(release)
    link = tmp_path / 'link'
    link.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(installer.Refusal):
        installer.canonical(link)


def test_both_profiles_get_identical_skill_not_static_permissions(tmp_path):
    payloads = []
    for name, mode in [('cerebro_next', 'read_write'), ('cerebro_mcp', 'read_only')]:
        profile = tmp_path / name
        profile.mkdir(mode=0o700)
        (profile / 'config.yaml').write_text(json.dumps({'mcp_servers': {'synthetic': {'scope': mode}}}))
        bridge = SyntheticHermes(profile)
        deployment = installer.Deployment(profile, bridge)
        install(deployment, yes=True)
        payloads.append({str(p.relative_to(deployment.active)): p.read_bytes()
                         for p in deployment.active.rglob('*') if p.is_file()})
        assert bridge.read()['mcp_servers']['synthetic']['scope'] == mode
    assert payloads[0] == payloads[1]


def test_interruption_before_archive_publication_recovers(deployed, monkeypatch):
    deployment, bridge, _ = deployed
    original = installer.copy_release

    def interrupted(source, target, release):
        target.mkdir(mode=0o700)
        (target / 'partial.txt').write_text('Incomplete disposable stage')
        raise RuntimeError('Injected before archive publication')

    monkeypatch.setattr(installer, 'copy_release', interrupted)
    with pytest.raises(RuntimeError):
        install(deployment, yes=True)
    monkeypatch.setattr(installer, 'copy_release', original)
    assert deployment.recover(yes=True)['action'] == 'recovered'
    assert not deployment.active.exists()
    assert 'auto_load' not in bridge.read()['skills']
    assert install(deployment, yes=True)['apply']


def test_bridge_subprocess_housekeeping_is_confined_and_preview_is_passive(deployed, monkeypatch, tmp_path):
    import sys
    deployment, _, _ = deployed
    bridge_dir = tmp_path / 'bridge-code'
    bridge_dir.mkdir()
    (bridge_dir / 'hermes_bridge.py').write_text('''
import json,sys
from pathlib import Path
r=json.load(sys.stdin)
p=Path(r['profile'])
(p/'unexpected-housekeeping').write_text('Synthetic upstream side effect')
if r['action']=='set_auto':
    cfg=json.loads((p/'config.yaml').read_text())
    cfg.setdefault('skills',{})['auto_load']=r['value']['value']
    (p/'config.yaml').write_text(json.dumps(cfg))
print(json.dumps({'ok':True,'data':{'snapshot':True}}))
''')
    monkeypatch.setattr(installer, 'HERE', bridge_dir)
    bridge = installer.Bridge(tmp_path, Path(sys.executable), deployment.profile)
    original = (deployment.profile / 'config.yaml').read_bytes()
    assert bridge.call('inspect')['snapshot']
    assert (deployment.profile / 'config.yaml').read_bytes() == original
    assert not (deployment.profile / 'unexpected-housekeeping').exists()
    bridge.call('set_auto', expected={'exists': False, 'value': None},
                value={'exists': True, 'value': ['cerebro-agent']})
    assert json.loads((deployment.profile / 'config.yaml').read_text())['skills']['auto_load'] == ['cerebro-agent']
    assert not (deployment.profile / 'unexpected-housekeeping').exists()


def test_bridge_refuses_to_publish_over_concurrent_config_edit(deployed, monkeypatch):
    import subprocess
    import sys
    deployment, _, _ = deployed
    original_config = deployment.profile / 'config.yaml'

    def external_edit(*args, **kwargs):
        raw = json.loads(original_config.read_text())
        raw['owner-concurrent-edit'] = True
        original_config.write_text(json.dumps(raw))
        return subprocess.CompletedProcess(args[0], 0, json.dumps({'ok': True, 'data': {}}), '')

    monkeypatch.setattr(installer.subprocess, 'run', external_edit)
    bridge = installer.Bridge(deployment.profile, Path(sys.executable), deployment.profile)
    with pytest.raises(installer.Refusal, match='changed concurrently'):
        bridge.call('set_auto')
    assert json.loads(original_config.read_text())['owner-concurrent-edit'] is True


@pytest.mark.parametrize('location', ['root', 'profile'])
def test_managed_original_profile_refused_before_snapshot(tmp_path, location):
    root = tmp_path / 'hermes'
    profile = root / 'profiles/cerebro_next'
    profile.mkdir(mode=0o700, parents=True)
    (profile / 'config.yaml').write_text('{}')
    (root if location == 'root' else profile).joinpath('.managed').write_text('')
    bridge = SyntheticHermes(profile)
    deployment = installer.Deployment(profile, bridge)
    with pytest.raises(installer.Refusal, match='Managed Hermes'):
        install(deployment, yes=True)
    assert bridge.calls == []
    assert not deployment.state.exists()


def test_executable_preprocessing_is_not_copied(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    data = b'!`touch /synthetic/should-never-run`'
    (source / 'SKILL.md').write_bytes(data)
    release = deepcopy(RELEASE)
    release['files'] = {'SKILL.md': installer.sha(data)}
    with pytest.raises(installer.Refusal, match='preprocessing'):
        installer.copy_release(source, tmp_path / 'target', release)


def test_snapshot_refuses_nested_symlink_discovery_roots(deployed, tmp_path):
    import sys
    deployment, _, _ = deployed
    category = deployment.profile / 'skills/category'
    category.mkdir(parents=True)
    (category / 'linked-skill').symlink_to(tmp_path, target_is_directory=True)
    bridge = installer.Bridge(tmp_path, Path(sys.executable), deployment.profile)
    with pytest.raises(installer.Refusal, match='Symlinked skill paths'):
        bridge.call('inspect')
