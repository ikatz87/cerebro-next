"""Assemble and deliver CT-02 separately from immutable application candidates."""

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile

import next_candidate as legacy


INTEGRATION = 'integrations/agent_skill'
REQUIRED = (
    'install.py', 'runtime.py', 'hermes_bridge.py', 'hermes-contract.json',
    'release.json', 'README.md', 'verify_sidecar.py',
    'evaluation/fixtures.json', 'evaluation/SCENARIOS.md', 'evaluation/results.csv',
)


def payload(project):
    """Explicit allowlist excludes caches, profiles, application code and local data."""
    release = json.loads((project / INTEGRATION / 'release.json').read_text())
    files = {}
    for name in REQUIRED:
        path = f'{INTEGRATION}/{name}'
        files[path] = read_regular(project / path)
    for name, expected in release['files'].items():
        if (not re.fullmatch(r'[A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*', name)
                or any(p in {'.', '..'} for p in name.split('/'))):
            raise ValueError('Invalid pinned skill path')
        path = f'docs/skills/cerebro-agent/{name}'
        content = read_regular(project / path)
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f'Pinned skill differs: {name}')
        files[path] = content
    if 'docs/skills/cerebro-agent/SKILL.md' not in files:
        raise ValueError('Pinned skill main document is missing')
    return files


def read_regular(path):
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError(f'Symlink in sidecar source: {path}')
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f'Unsafe sidecar source file: {path}')
    return path.read_bytes()


def inventory(files):
    return ''.join(f'{hashlib.sha256(content).hexdigest()}  {name}\n'
                   for name, content in sorted(files.items())).encode('ascii')


@contextmanager
def prepared(project, host):
    if not legacy.HOST.fullmatch(host):
        raise ValueError('Use an SSH host or user@host without SSH options.')
    files = payload(project)
    sums = inventory(files)
    digest = hashlib.sha256(sums).hexdigest()
    destination = legacy.REMOTE_BUNDLE.parent / 'agent_skill_for_testing'
    record = {'kind': 'ct02-agent-skill', 'sha256': digest, 'host': host,
              'destination': str(destination), 'files': sorted(files),
              'skill_version': json.loads(files[f'{INTEGRATION}/release.json'])['version']}
    # The private copy pins exactly the bytes previewed, independently of Git changes during SCP.
    with tempfile.TemporaryDirectory(prefix='ct02-delivery-') as temporary:
        root = Path(temporary)
        for name, content in {**files, 'SHA256SUMS': sums}.items():
            path = root / name
            path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            path.write_bytes(content)
            path.chmod(0o600)
        yield record, root


def transfer(project, record, root):
    helper = (project / 'scripts/publish_vm_bundle.py').read_bytes()
    host, destination = record['host'], Path(record['destination'])
    ssh = ['ssh', *legacy.SSH_OPTIONS, '--', host]
    outcome = subprocess.run([*ssh, f'python3 -I - stage {shlex.quote(str(destination))} --next'],
                             input=helper, stdout=subprocess.PIPE, check=True)
    stage = outcome.stdout.decode('utf-8').strip()
    path = Path(stage)
    if (not legacy.SAFE_REMOTE_PATH.fullmatch(stage) or '..' in path.parts or stage != str(path)
            or path.parent != destination.parent or not re.fullmatch(r'\.cerebro-incoming-[0-9a-f]{32}', path.name)):
        raise ValueError('The VM returned an invalid skill sidecar staging directory.')
    subprocess.run(['scp', *legacy.SSH_OPTIONS, '-r', '--', f'{root}/.', f'{host}:{stage}/'], check=True)
    subprocess.run([*ssh, f'python3 -I - publish {shlex.quote(str(destination))} {shlex.quote(stage)} {record["sha256"]} --next'],
                   input=helper, check=True, stdout=sys.stderr)
