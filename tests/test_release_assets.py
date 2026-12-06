"""No-network release retrieval, trust and deterministic archive checks."""

import io
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import tarfile

import pytest

from scripts import release_assets as assets


@pytest.fixture
def source(tmp_path):
    bundle = tmp_path / 'source'
    bundle.mkdir(mode=0o700)
    (bundle / 'candidate.json').write_text(json.dumps({'format': 4, 'source_commit': 'a' * 40}))
    (bundle / 'target.json').write_text(json.dumps({'architecture': 'x86_64'}))
    (bundle / 'SHA256SUMS').write_text('manifest bytes fixture')
    launcher = bundle / 'cerebro-install'
    launcher.write_text('#!/bin/sh\nexit 0\n')
    launcher.chmod(0o700)
    return bundle


def test_archives_reproduce_bytes_despite_mtime_changes(tmp_path, source):
    import os
    first, second = tmp_path / 'one.tar.gz', tmp_path / 'two.tar.gz'
    assets.archive_bundle(source, first, top='cerebro-linux-x86_64')
    os.utime(source / 'candidate.json', (1234567890, 1234567890))
    assets.archive_bundle(source, second, top='cerebro-linux-x86_64')
    assert first.read_bytes() == second.read_bytes()


@pytest.fixture
def download(tmp_path, source, monkeypatch):
    archive = tmp_path / 'asset.tar.gz'
    assets.archive_bundle(source, archive, top='cerebro-linux-x86_64')
    monkeypatch.setattr(assets.shutil, 'which', lambda name: '/mock/gh')
    calls = []
    def invoke(argv, **kwargs):
        calls.append((argv, kwargs))
        if argv[1:3] == ['release', 'download']:
            directory = Path(argv[argv.index('--dir') + 1])
            filename = argv[argv.index('--pattern') + 1]
            shutil.copyfile(archive, directory / filename)
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(assets.subprocess, 'run', invoke)
    return archive, calls


def test_private_authenticated_download_verifies_before_extract(tmp_path, download, monkeypatch):
    archive, calls = download
    monkeypatch.setenv('GH_TOKEN', 'fixture-token-never-log')
    output = tmp_path / 'retrieved'
    result = assets.fetch('v-test', 'a' * 40, 'x86_64', assets.sha(archive), output)
    assert result['installation_changed'] is False and result['bundle'] == str(output)
    assert result['sha256'] == assets.sha(output / 'SHA256SUMS')
    assert calls[0][0][1:3] == ['auth', 'status']
    assert 'ikatz87/cerebro-next' in calls[1][0]
    assert f"cerebro-{'a' * 40}-linux-x86_64.tar.gz" in calls[1][0]
    assert not any('fixture-token' in str(argv) for argv, _ in calls)
    assert all(kwargs['stdout'] == assets.subprocess.DEVNULL and kwargs['stderr'] == assets.subprocess.DEVNULL for _, kwargs in calls)


def test_wrong_digest_does_not_extract_or_publish(tmp_path, download):
    output = tmp_path / 'retrieved'
    with pytest.raises(ValueError, match='integrity failed'):
        assets.fetch('v-test', 'a' * 40, 'x86_64', '0' * 64, output)
    assert not output.exists()


def test_existing_destination_and_untrusted_inputs_rejected(tmp_path, download):
    archive, calls = download
    with pytest.raises(ValueError, match='never overwritten'):
        assets.fetch('v-test', 'a' * 40, 'x86_64', assets.sha(archive), tmp_path)
    for tag in ('latest', '--token-secret', '../unsafe', 'https://example.org'):
        with pytest.raises(ValueError):
            assets.fetch(tag, 'a' * 40, 'x86_64', assets.sha(archive), tmp_path / 'new')
    assert calls == []


@pytest.mark.parametrize('name,kind', [('../escape', 'file'), ('cerebro-linux-x86_64/link', 'symlink'),
    ('cerebro-linux-x86_64/hard', 'hardlink'), ('/absolute', 'file'),
    ('cerebro-linux-x86_64/../../escape', 'file')])
def test_malicious_archive_members_rejected(tmp_path, name, kind):
    path = tmp_path / 'unsafe.tar.gz'
    with tarfile.open(path, 'w:gz') as stream:
        member = tarfile.TarInfo(name)
        member.size = 1 if kind == 'file' else 0
        if kind != 'file':
            member.type = tarfile.SYMTYPE if kind == 'symlink' else tarfile.LNKTYPE
            member.linkname = '/unrelated'
        stream.addfile(member, io.BytesIO(b'x') if kind == 'file' else None)
    output = tmp_path / 'stage'
    output.mkdir()
    with pytest.raises(ValueError, match='Unsafe'):
        assets.extract(path, output, 'x86_64')
    assert not (tmp_path / 'escape').exists()


def test_authentication_failure_is_sanitized(tmp_path, download, monkeypatch):
    archive, _ = download
    monkeypatch.setattr(assets.subprocess, 'run', lambda *a, **kw: SimpleNamespace(returncode=1))
    with pytest.raises(ValueError, match='authentication unavailable'):
        assets.fetch('v-test', 'a' * 40, 'x86_64', assets.sha(archive), tmp_path / 'new')


def test_duplicate_archive_file_rejected(tmp_path):
    path = tmp_path / 'duplicate.tar.gz'
    with tarfile.open(path, 'w:gz') as stream:
        for _ in range(2):
            member = tarfile.TarInfo('cerebro-linux-x86_64/file')
            member.size = 1
            stream.addfile(member, io.BytesIO(b'x'))
    output = tmp_path / 'stage'
    output.mkdir()
    with pytest.raises(ValueError, match='duplicate'):
        assets.extract(path, output, 'x86_64')
