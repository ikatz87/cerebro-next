#!/usr/bin/env python3
"""Local disposable A5 installation checks using two trusted DIST-1 candidates.

No hardware/Hermes acceptance is implied. Only stdlib and installed executables
are used; this script never imports Cerebro from the source checkout.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(bundle, digest, previous, previous_digest):
    checks = []
    with tempfile.TemporaryDirectory(prefix='cerebro-a5-') as temporary:
        root = Path(temporary)
        env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'SHELL': '/bin/bash'}
        for key in ('HOME', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME'):
            path = root / key.lower()
            path.mkdir(mode=0o700)
            env[key] = str(path)
        for key in ('PYTHONPATH', 'HERMES_HOME', 'HERMES_SKILLS_DIR', 'HERMES_CONFIG_BACKEND',
                    'HERMES_MANAGED', 'HERMES_MANAGED_DIR', 'HERMES_DATA_DIR_SUFFIX'):
            env.pop(key, None)
        env['PATH'] = str(Path(env['HOME']) / '.local/bin') + ':/usr/bin:/bin'
        prefix = root / 'shared-installation'
        def run(argv, *, success=True, private=False):
            print("Checking " + Path(str(argv[0])).name + " " + " ".join(map(str, argv[1:3])), file=sys.stderr, flush=True)
            environment = {**env, 'PATH': '/nonexistent'} if private else env
            result = subprocess.run(list(map(str, argv)), cwd=root, env=environment,
                                    text=True, capture_output=True, timeout=180)
            assert (result.returncode == 0) == success, (argv, result.stdout, result.stderr)
            return result
        def bootstrap(candidate, expected, target, public=False):
            if public:
                return run([candidate / 'cerebro-next-install', '--prefix', target, '--sha256', expected])
            return run([sys.executable, '-I', candidate / 'dist_install.py', 'install', '--bundle', candidate,
                        '--sha256', expected, '--prefix', target])
        # Install the previous supported controller and configure shared workspaces with A4.
        bootstrap(previous, previous_digest, prefix)
        launcher, manager = prefix / 'bin/cerebro-next', prefix / 'bin/cerebro-next-manage'
        def cli(*args, success=True):
            return run([launcher, *args], success=success, private=True)
        def manage(*args, success=True):
            result = run([manager, *args], success=success, private=True)
            return json.loads(result.stdout)['result'] if success else result
        receipt = prefix / 'next-installation.json'
        receipt_identity = (receipt.stat().st_ino, receipt.read_bytes())
        for name in ('personal', 'Office'):
            cli('workspace', 'create', name, '--directory', root / name, '--yes', '--json')
        cli('workspace', 'activate', 'personal', '--json')
        cli('notes', 'create', '--title', 'Before upgrade', '--content', 'Keep UUID and data', '--json')
        legacy_skill = prefix / 'workspace/custom-skill.md'
        legacy_skill.write_text('Legacy data inside installation prefix remains here.\n')
        skill = root / 'personal/.cerebro/notes/skills/skill.md'
        assert skill.is_file(), 'Customize the actual installed Notes skill.'
        skill.write_text('Customized user skills stay untouched.\n')
        profile = Path(env['HOME']) / '.hermes/profiles/personal'
        profile.mkdir(mode=0o700, parents=True)
        (profile.parent).chmod(0o700)
        (profile.parent.parent).chmod(0o700)
        config = profile / 'config.yaml'
        config.write_text('model: unchanged\nplugins:\n  native-tools: true\nmcp_servers:\n  other: {command: /unrelated}\n')
        config.chmod(0o600)
        grant = json.loads(cli('mcp', 'install', '--profile', 'personal', '--workspace', 'personal',
                               '--module', 'notes', '--allow-write', '--yes').stdout)['data']['binding']
        bindings = Path(env['XDG_CONFIG_HOME']) / 'cerebro/mcp/bindings.json'
        registry = Path(env['XDG_STATE_HOME']) / 'cerebro/workspaces.json'
        backup = root / 'offline-backup'
        cli('workspace', 'backup', '--offline', '--output', backup, '--json')
        backup_files = sorted(p for p in backup.rglob('*') if p.is_file())
        assert backup_files
        preserved = [*backup_files, bindings, registry, config, skill, legacy_skill,
                     root / 'personal/.cerebro/profile.json', root / 'Office/.cerebro/profile.json']
        before = {str(path): path.read_bytes() for path in preserved}
        old_candidate = json.loads((previous / 'candidate.json').read_text())['candidate']
        new_candidate = json.loads((bundle / 'candidate.json').read_text())['candidate']
        checks.append('previous supported DIST-1 install; CLI-only workspaces and explicit A4 setup')
        bootstrap(bundle, digest, prefix, public=True)
        assert (receipt.stat().st_ino, receipt.read_bytes()) == receipt_identity
        assert manage('status')['active'] == new_candidate
        for path in preserved:
            assert path.read_bytes() == before[str(path)], path
        cli('notes', 'search', '--query', 'Before upgrade', '--json')
        assert json.loads(cli('mcp', 'status', '--profile', 'personal').stdout)['data']['state'] == 'configured'
        cli('mcp', 'config', '--binding', grant['id'])
        assert run(['cerebro-next', '--version']).returncode == 0
        assert run(['cerebro-next-manage', 'status']).returncode == 0
        checks.append('public commands from arbitrary CWD; upgrade preserves UUIDs, receipt inode, CLI activation, MCP grants, Hermes and Native Tools fixture')
        # Application rollback never downgrades or repairs data.
        assert manage('rollback')['active'] == old_candidate
        for path in preserved:
            assert path.read_bytes() == before[str(path)], path
        cli('notes', 'search', '--query', 'Before upgrade', '--json')
        manage('upgrade', '--bundle', bundle, '--sha256', digest)
        db = root / 'Office/.cerebro/notes/notes.sqlite3'
        assert db.is_file(), 'Use the installed module database; never create a schema-test database.'
        with sqlite3.connect(db) as connection:
            version = connection.execute('PRAGMA user_version').fetchone()[0]
            connection.execute('PRAGMA user_version=999999')
        incompatible = sha(db)
        result = cli('-d', root / 'Office', 'notes', 'list', '--json', success=False)
        assert 'notes_schema_unsupported' in result.stdout + result.stderr
        assert sha(db) == incompatible
        with sqlite3.connect(db) as connection:
            connection.execute(f'PRAGMA user_version={version}')
        checks.append('application rollback/re-upgrade and incompatible workspace schema fail closed without automatic migration')
        manage('install', '--bundle', bundle, '--sha256', '0' * 64, success=False)
        assert manage('status')['active'] == new_candidate
        # Model a power interruption after release intent publication.
        release = prefix / 'releases' / new_candidate
        runtime = json.loads((release / 'dist-runtime.json').read_text())
        identity = f"cpython-{runtime['python']}-{runtime['build']}-{runtime['architecture']}-{runtime['sha256']}"
        interrupted = prefix / 'releases' / ('ng-' + 'f' * 40)
        interrupted.mkdir(mode=0o700)
        for name, value in (('dist-runtime.json', runtime), ('.dist-transaction.json',
                            {'format': 1, 'candidate': interrupted.name, 'runtime': identity})):
            path = interrupted / name
            path.write_text(json.dumps(value))
            path.chmod(0o600)
        run([bundle / 'cerebro-next-install', 'recover', '--prefix', prefix, '--sha256', digest])
        assert not interrupted.exists() and manage('status')['active'] == new_candidate
        checks.append('integrity rejection and modeled interrupted-install recovery preserve active application/data')
        # Unknown additions block removal before deactivation and are retained.
        unmanaged = release / 'unmanaged-user-file'
        unmanaged.write_text('do not delete')
        manage('uninstall', success=False)
        assert unmanaged.read_text() == 'do not delete' and manage('status')['active'] == new_candidate
        unmanaged.unlink()  # Remove only this test's disposable injected fixture.
        removed = manage('uninstall')
        assert removed['active'] is None and old_candidate in removed['legacy_releases_retained']
        for path in preserved:
            assert path.read_bytes() == before[str(path)], path
        assert (prefix / 'releases' / old_candidate).exists()
        manage('install', '--bundle', bundle, '--sha256', digest)
        assert (receipt.stat().st_ino, receipt.read_bytes()) == receipt_identity
        assert json.loads(cli('mcp', 'status', '--profile', 'personal').stdout)['data']['state'] == 'configured'
        cli('notes', 'search', '--query', 'Before upgrade', '--json')
        assert 'Customized user skills stay untouched.' in cli('notes', 'skill', '--json').stdout
        for path in preserved:
            assert path.read_bytes() == before[str(path)], path
        persisted_mcp = """import asyncio, sys, yaml
from pathlib import Path
from mcp import Client
from mcp.client.stdio import StdioServerParameters
servers = yaml.safe_load(Path(sys.argv[1]).read_text())["mcp_servers"]
entry = servers["cerebro" if "cerebro" in servers else "cerebro-next"]
async def exercise():
    async with asyncio.timeout(30):
        async with Client(StdioServerParameters(**entry), read_timeout_seconds=10) as client:
            assert "cerebro_notes_create" in {t.name for t in (await client.list_tools()).tools}
            result = await client.call_tool("cerebro_notes_search", {"query": "Before upgrade"})
            assert result.structured_content["data"]["matching_count"] == 1
asyncio.run(exercise())
"""
        python = prefix / 'releases' / new_candidate / 'venv/bin/python'
        run([python, '-I', '-B', '-c', persisted_mcp, config], private=True)
        checks.append('actual MCP stdio using the unchanged pre-upgrade Hermes config and persistent binding after reinstall')
        manage('verify-runtimes')
        checks.append('unknown-file deletion refusal; legacy release/workspace retention; private-controller offline reinstall with MCP/config/data preservation')
        fresh = root / 'fresh-cli-only'
        # Fresh ordinary-user workflow in a separate empty HOME/XDG profile.
        saved_environment = dict(env)
        for key in ('HOME', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME'):
            path = root / ('fresh-' + key.lower())
            path.mkdir(mode=0o700)
            env[key] = str(path)
        env['PATH'] = str(Path(env['HOME']) / '.local/bin') + ':/usr/bin:/bin'
        bootstrap(bundle, digest, fresh, public=True)
        run(['cerebro-next', '--version'])
        assert not (Path(env['HOME']) / '.hermes').exists()
        assert not (Path(env['XDG_CONFIG_HOME']) / 'cerebro/mcp/bindings.json').exists()
        assert not list((fresh / 'workspace').iterdir())
        run([fresh / 'bin/cerebro-next', '--version'], private=True)
        assert not (fresh / 'workspace/.cerebro').exists()
        run([fresh / 'bin/cerebro-next-manage', 'uninstall'], private=True)
        checks.append('fresh public CLI-only installation uses private Python with no implicit workspace/MCP/Native Tools setup')
        env.clear()
        env.update(saved_environment)
        manage('uninstall')
    return {'status': 'ok', 'checks': checks, 'actual_hardware': os.uname().machine,
            'hermes_verification': 'configuration fixture only; no Hermes runtime',
            'legacy_next_migration': 'modeled explicit public-link migration; old destinations retained',
            'arm64_execution': 'not performed; separate artifact/metadata verification only'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('bundle', 'previous-bundle'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('sha256', 'previous-sha256'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.bundle.resolve(), args.sha256, args.previous_bundle.resolve(), args.previous_sha256), indent=2))


if __name__ == '__main__':
    main()
