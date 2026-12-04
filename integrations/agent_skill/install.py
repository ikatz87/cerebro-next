"""Standalone, stdlib-only CT-02 skill deployment; never imports Cerebro Engine."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
from runtime import RuntimeRefusal, resolve_python  # noqa: E402

REPO = HERE.parents[1]
NAME = 'cerebro-agent'
STATE = '.cerebro-agent-skill'
MARKER = '.cerebro-release.json'
VERSION = re.compile(r'[a-z0-9][a-z0-9._-]{0,95}\Z')


class Refusal(ValueError):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def regular(path, *, trusted_source=False):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or (not trusted_source and info.st_mode & 0o022):
        raise Refusal(f'Unsafe or non-owned regular file: {path}')
    if info.st_size > 4_000_000:
        raise Refusal(f'File exceeds supported size: {path}')
    return path.read_bytes()


def directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise Refusal(f'Unsafe or non-owned directory: {path}')


def canonical(path):
    if not path.is_absolute() or '..' in path.parts or path != path.resolve():
        raise Refusal('Use absolute canonical paths without symlink components')
    return path


def profile_policy(profile, root=None):
    root = root or (profile.parent.parent if profile.parent.name == 'profiles' else profile)
    if any(os.environ.get(k) for k in ('HERMES_IGNORE_RULES', 'HERMES_CONFIG_BACKEND',
                                        'HERMES_MANAGED', 'HERMES_MANAGED_DIR')):
        raise Refusal('Rule/backend/managed environment overrides are unsupported')
    for base in {root, profile}:
        if os.path.lexists(base / '.managed'):
            raise Refusal('Managed Hermes root/profile is unsupported')
        dotenv = base / '.env'
        if os.path.lexists(dotenv) and re.search(
                rb'HERMES_(IGNORE_RULES|CONFIG_BACKEND|MANAGED|HOME)', regular(dotenv).upper()):
            raise Refusal('Hermes dotenv overrides require manual review')


def json_read(path, *, trusted_source=False):
    return json.loads(regular(path, trusted_source=trusted_source))


def replace_bytes(path, data):
    temporary = path.with_name('.' + path.name + '-' + uuid4().hex)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


def publish(path, value):
    replace_bytes(path, json.dumps(value, indent=2, sort_keys=True).encode() + b'\n')


def manifest(value):
    if not isinstance(value, dict) or set(value) != {'format', 'version', 'source_commit', 'files'}:
        raise Refusal('Invalid release manifest')
    if value['format'] != 1 or not isinstance(value['version'], str) or not VERSION.fullmatch(value['version']):
        raise Refusal('Invalid release version')
    if not isinstance(value['source_commit'], str) or not re.fullmatch('[a-f0-9]{40}', value['source_commit']):
        raise Refusal('Invalid release source commit')
    files = value['files']
    if not isinstance(files, dict) or not 1 <= len(files) <= 100 or 'SKILL.md' not in files:
        raise Refusal('Invalid release file inventory')
    for name, digest in files.items():
        path = PurePosixPath(name)
        if (not isinstance(name, str) or path.is_absolute() or '..' in path.parts
                or str(path) != name or '\\' in name or name == MARKER
                or not (name == 'SKILL.md' or name.startswith(('references/', 'examples/')))
                or not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest)):
            raise Refusal('Invalid release file path/digest')
    return value


def inventory(root, release, *, marked=True):
    directory(root)
    files = set()
    for path in root.rglob('*'):
        if path.is_dir() and not path.is_symlink():
            directory(path)
        else:
            regular(path)
            files.add(path.relative_to(root).as_posix())
    expected = set(release['files']) | ({MARKER} if marked else set())
    if files != expected:
        raise Refusal('Release has missing, changed or unowned files; nothing removed')
    for name, digest in release['files'].items():
        if sha(regular(root / name)) != digest:
            raise Refusal(f'Managed file changed: {name}; preserve it and inspect manually')
    if marked and json_read(root / MARKER) != release:
        raise Refusal('Release ownership marker mismatch')


def copy_release(source, target, release):
    target.mkdir(mode=0o700)
    for name in release['files']:
        path = target / name
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        data = regular(source / name, trusted_source=True)
        if name == 'SKILL.md' and (b'!`' in data or b'{{' in data):
            raise Refusal('Executable/template preprocessing is unsupported in the main skill')
        if sha(data) != release['files'][name]:
            raise Refusal('Release source changed during copy')
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    publish(target / MARKER, release)
    inventory(target, release)


class Bridge:
    def __init__(self, source, python, profile):
        self.source, self.python, self.profile = source, python, profile

    def call(self, action, **fields):
        # Hermes "readonly" config loads still initialize homes and create backups.
        # All imports/API calls run against a private snapshot, never the real home.
        profile_policy(self.profile)
        original = regular(self.profile / 'config.yaml')
        with tempfile.TemporaryDirectory(prefix='ct02-hermes-probe-') as temporary:
            snapshot = Path(temporary) / 'profile'
            snapshot.mkdir(mode=0o700)
            config = snapshot / 'config.yaml'
            config.write_bytes(original)
            config.chmod(0o600)
            skills = self.profile / 'skills'
            if skills.exists():
                directory(skills)
                for entry in skills.rglob('*'):
                    if entry.is_symlink():
                        raise Refusal('Symlinked skill paths require manual discovery review')
                # Full managed package; only metadata from unrelated skills is needed
                # to retain same-tier duplicate/shadowing detection in the snapshot.
                for metadata in skills.rglob('SKILL.md'):
                    relative = metadata.relative_to(skills)
                    target = snapshot / 'skills' / relative
                    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    target.write_bytes(regular(metadata, trusted_source=True))
                active = skills / NAME
                if active.exists():
                    copied = snapshot / 'skills' / NAME
                    if copied.exists():
                        shutil.rmtree(copied)  # disposable snapshot only
                    shutil.copytree(active, copied, symlinks=False)
            request = dict(action=action, source=str(self.source), profile=str(snapshot), **fields)
            env = dict(os.environ, HERMES_HOME=str(snapshot), HERMES_PLATFORM='cli',
                       PYTHONDONTWRITEBYTECODE='1')
            result = subprocess.run([str(self.python), '-I', '-B', str(HERE / 'hermes_bridge.py')],
                                    input=json.dumps(request), text=True, capture_output=True,
                                    cwd=snapshot, env=env, timeout=90)
            try:
                response = json.loads(result.stdout)
                if result.returncode or response.get('ok') is not True:
                    raise ValueError
                data = response['data']
            except (ValueError, KeyError):
                raise Refusal('Hermes API/loader verification failed; upstream diagnostics are not displayed') from None
            if action == 'set_auto':
                changed = config.read_bytes()
                if regular(self.profile / 'config.yaml') != original:
                    raise Refusal('Profile config changed concurrently; refusing publication')
                if changed != original:
                    replace_bytes(self.profile / 'config.yaml', changed)
            elif regular(self.profile / 'config.yaml') != original:
                raise Refusal('Profile config changed during verification')
            return data


class Deployment:
    def __init__(self, profile, bridge):
        self.profile, self.bridge = profile, bridge
        self.state = profile / STATE
        self.active = profile / 'skills' / NAME
        self.receipt = self.state / 'receipt.json'
        self.pending = self.state / 'pending.json'

    def validate_receipt(self, value):
        if (not isinstance(value, dict)
                or set(value) != {'format', 'profile', 'active', 'owns_auto', 'auto_created'}
                or value['format'] != 1 or value['profile'] != str(self.profile)
                or type(value['owns_auto']) is not bool or type(value['auto_created']) is not bool
                or value['active'] is not None and (not isinstance(value['active'], str)
                    or not VERSION.fullmatch(value['active']))):
            raise Refusal('Invalid or foreign installation receipt')
        return value

    def saved(self):
        if not self.receipt.exists():
            return None
        return self.validate_receipt(json_read(self.receipt))

    def archive(self, version):
        if not VERSION.fullmatch(version):
            raise Refusal('Invalid archive version')
        path = self.state / 'versions' / version
        release = manifest(json_read(path / MARKER))
        if release['version'] != version:
            raise Refusal('Archive version mismatch')
        inventory(path, release)
        return path, release

    def preflight(self):
        profile_policy(self.profile)
        directory(self.profile)
        regular(self.profile / 'config.yaml')
        for path in [self.state, self.profile / 'skills']:
            if os.path.lexists(path):
                directory(path)
        if os.path.lexists(self.state):
            for path in self.state.rglob('*'):
                directory(path) if path.is_dir() and not path.is_symlink() else regular(path)
        saved = self.saved()
        if saved and saved['active']:
            _, release = self.archive(saved['active'])
            inventory(self.active, release)
        elif os.path.lexists(self.active):
            raise Refusal('Existing skill has no matching ownership receipt; refusing adoption/overwrite')
        return saved

    def status(self):
        if self.pending.exists():
            raise Refusal('Interrupted transaction: inspect backups and run recover --yes')
        saved = self.preflight()
        config = self.bridge.call('inspect')
        if not saved or saved['active'] is None:
            return {'installed': False, 'configuration': config, 'retained_archives': self.state.exists()}
        if NAME not in (config['auto']['value'] or []):
            raise Refusal('Skill files exist but auto-load is absent; not ready')
        return {'installed': True, 'version': saved['active'], 'loader': self.bridge.call('verify')}

    def _activate(self, version, token):
        if os.path.lexists(self.active):
            retired = self.state / 'retired' / token
            self.active.rename(retired)
        if version:
            archive, release = self.archive(version)
            staged = self.state / ('staged-' + token)
            if staged.exists():
                raise Refusal('Retained transaction stage requires inspection')
            copy_release(archive, staged, release)
            staged.rename(self.active)

    def change(self, source=None, release=None, *, remove=False, rollback=None, yes=False):
        if self.pending.exists():
            raise Refusal('Interrupted transaction: recover before another mutation')
        old = self.preflight()
        before = self.bridge.call('inspect')
        auto = before['auto']
        if auto['exists'] and auto['value'] is None:
            raise Refusal('Explicit null skills.auto_load is unsupported; owner must normalize it first')
        if rollback:
            source, release = self.archive(rollback)
        if remove:
            if not old or not old['active']:
                return {'action': 'unchanged', 'installed': False}
            values = [x for x in (auto['value'] or []) if not (old['owns_auto'] and x == NAME)]
            target_auto = dict(exists=auto['exists'], value=values)
            # Preserve explicit empty lists; an installer-created list may be removed entirely.
            if old['owns_auto'] and old['auto_created'] and not values:
                target_auto = dict(exists=False, value=None)
            target = dict(old, active=None)
        else:
            release = manifest(release)
            # Source distribution may also contain maintainer scripts, which are never installed.
            for name, digest in release['files'].items():
                data = regular(canonical(source / name), trusted_source=True)
                if name == 'SKILL.md' and (b'!`' in data or b'{{' in data):
                    raise Refusal('Executable/template preprocessing is unsupported in the main skill')
                if sha(data) != digest:
                    raise Refusal('Source distribution hash mismatch')
            values = list(auto['value'] or [])
            owns = old['owns_auto'] if old and old['active'] else NAME not in values
            if NAME not in values:
                values.append(NAME)
            target_auto = dict(exists=True, value=values)
            created = old['auto_created'] if old and old['active'] else not auto['exists']
            target = dict(format=1, profile=str(self.profile), active=release['version'],
                          owns_auto=owns, auto_created=created)
        if not remove and (self.state / 'versions' / release['version']).exists():
            _, known = self.archive(release['version'])
            if known != release:
                raise Refusal('Version identity already belongs to different content')
        plan = dict(action='uninstall' if remove else 'rollback' if rollback else 'install',
                    profile=str(self.profile), version=target['active'], auto_load=target_auto,
                    changes_only='managed skill, ownership state and skills.auto_load')
        if old == target and auto == target_auto:
            return dict(plan, action='unchanged')
        if not yes:
            return dict(plan, apply=False, confirmation_required=True)
        self.state.mkdir(mode=0o700, exist_ok=True)
        for name in ('versions', 'retired', 'backups'):
            (self.state / name).mkdir(mode=0o700, exist_ok=True)
        (self.profile / 'skills').mkdir(mode=0o700, exist_ok=True)
        token = uuid4().hex
        backup = self.state / 'backups' / (token + '.yaml')
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(regular(self.profile / 'config.yaml'))
            stream.flush()
            os.fsync(stream.fileno())
        publish(self.pending, dict(format=1, token=token, old=old, target=target,
                                   before_auto=auto, target_auto=target_auto))
        if not remove:
            archive = self.state / 'versions' / release['version']
            if archive.exists():
                _, existing = self.archive(release['version'])
                if existing != release:
                    raise Refusal('Version identity already belongs to different content')
            else:
                staged_archive = self.state / ('archive-stage-' + token)
                copy_release(source, staged_archive, release)
                staged_archive.rename(archive)
        self._activate(target['active'], token)
        self.bridge.call('set_auto', expected=auto, value=target_auto)
        if not remove:
            self.bridge.call('verify')
        publish(self.receipt, target)
        self.pending.unlink()
        return dict(plan, apply=True, backup=str(backup))

    def recover(self, *, yes=False):
        profile_policy(self.profile)
        if not self.pending.exists():
            return {'action': 'unchanged', 'pending': False}
        directory(self.state)
        directory(self.profile / 'skills')
        for path in self.state.rglob('*'):
            directory(path) if path.is_dir() and not path.is_symlink() else regular(path)
        pending = json_read(self.pending)
        if (set(pending) != {'format', 'token', 'old', 'target', 'before_auto', 'target_auto'}
                or pending['format'] != 1 or not re.fullmatch('[a-f0-9]{32}', pending['token'])
                or not isinstance(pending['target'], dict)
                or pending['target'].get('profile') != str(self.profile)):
            raise Refusal('Invalid transaction journal; inspect manually')
        for item in (pending['old'], pending['target']):
            if item is not None:
                self.validate_receipt(item)
        current = self.bridge.call('inspect')['auto']
        if current not in (pending['before_auto'], pending['target_auto']):
            raise Refusal('Auto-load changed since interruption; refusing to overwrite owner edits')
        if os.path.lexists(self.active):
            candidates = [item['active'] for item in (pending['old'], pending['target']) if item and item['active']]
            live = manifest(json_read(self.active / MARKER))
            if live['version'] not in candidates:
                raise Refusal('Active skill changed since interruption')
            _, known = self.archive(live['version'])
            if known != live:
                raise Refusal('Foreign active skill marker')
            inventory(self.active, live)
        if not yes:
            return {'action': 'recover', 'apply': False, 'confirmation_required': True}
        old_version = pending['old']['active'] if pending['old'] else None
        # Validate restoration before changing either resource.
        if old_version:
            self.archive(old_version)
        self.bridge.call('set_auto', expected=current, value=pending['before_auto'])
        self._activate(old_version, uuid4().hex)
        if pending['old'] is None:
            if self.receipt.exists():
                self.receipt.unlink()
        else:
            publish(self.receipt, pending['old'])
        self.pending.unlink()
        return {'action': 'recovered', 'version': old_version, 'archives_preserved': True}


@contextmanager
def profile_lock(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('install', 'verify', 'uninstall', 'rollback', 'recover'))
    parser.add_argument('--hermes-root', type=Path, required=True)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--hermes-source', type=Path, required=True)
    parser.add_argument('--hermes-python', type=Path)
    parser.add_argument('--hermes-launcher', type=Path, help='Existing Hermes launcher (default: PATH)')
    parser.add_argument('--version', help='Retained release identifier for rollback')
    parser.add_argument('--package', type=Path, default=REPO / 'docs/skills/cerebro-agent')
    parser.add_argument('--manifest', type=Path, default=HERE / 'release.json')
    parser.add_argument('--yes', action='store_true', help='Apply the displayed scope; otherwise preview only')
    args = parser.parse_args()
    try:
        root, source = canonical(args.hermes_root), canonical(args.hermes_source)
        if not re.fullmatch('[a-z0-9][a-z0-9_-]{0,63}', args.profile):
            raise Refusal('Use an exact Hermes profile ID')
        directory(root)
        profile = root if args.profile == 'default' else root / 'profiles' / args.profile
        canonical(profile)
        directory(profile)
        if args.profile != 'default':
            directory(root / 'profiles')
            if os.path.lexists(root / 'profiles/.deleted' / args.profile):
                raise Refusal('Deleted profile is unsupported')
        profile_policy(profile, root)
        contract = json_read(HERE / 'hermes-contract.json', trusted_source=True)
        for name, digest in contract['files'].items():
            if sha(regular(source / name, trusted_source=True)) != digest:
                raise Refusal('Hermes source contract differs; audit compatibility before installation')
        try:
            python = resolve_python(source, python=args.hermes_python, launcher=args.hermes_launcher)
        except RuntimeRefusal as error:
            raise Refusal(str(error)) from error
        deployment = Deployment(profile, Bridge(source, python, profile))
        with profile_lock(profile):
            if args.action == 'verify':
                result = deployment.status()
            elif args.action == 'recover':
                result = deployment.recover(yes=args.yes)
            else:
                if args.action == 'rollback' and not args.version:
                    raise Refusal('rollback requires --version')
                release = manifest(json_read(args.manifest, trusted_source=True)) if args.action == 'install' else None
                result = deployment.change(args.package, release, remove=args.action == 'uninstall',
                                           rollback=args.version if args.action == 'rollback' else None, yes=args.yes)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        # Refusal diagnostics name paths, never file contents or upstream output.
        message = str(exc) if isinstance(exc, Refusal) else 'Operation failed; inspect retained state/backups locally.'
        print(json.dumps({'status': 'blocked', 'message': message}), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
