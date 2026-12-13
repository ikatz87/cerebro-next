"""A5 lifecycle extension contracts on disposable modeled DIST-1 resources."""

import json

import pytest

from test_dist_lifecycle import model as model, make_bundle, install_fixture, legacy_workspace
from scripts import dist_install as dist


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "home"
    path.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(path))
    monkeypatch.setenv("SHELL", "/bin/bash")
    return path


def test_public_install_has_no_implicit_workspace_registration(tmp_path, model, home):
    bundle, digest, manifest, _ = make_bundle(tmp_path)
    dist.install(bundle, digest, model, public=True)
    assert not (model / dist.base.WORKSPACE_INITIALIZATION).exists()
    assert not (model / "workspace").exists()
    for name in ("cerebro-next", "cerebro-next-manage"):
        assert (home / ".local/bin" / name).readlink() == model / "bin" / name
    assert not (home / ".bashrc").exists() and not (home / ".profile").exists()
    assert manifest["candidate"] in (model / "bin/cerebro-next-manage").read_text()


def test_explicit_legacy_public_migration_keeps_original_installation(tmp_path, model, home):
    old = tmp_path / "old-next"
    dist.base._init(old, old / "workspace")
    data = old / "workspace/customized-skill.md"
    data.write_text("preserve user data")
    receipt = old / dist.base.INSTALLATION
    identity = (receipt.stat().st_ino, receipt.read_bytes())
    public = home / ".local/bin"
    public.mkdir(parents=True, mode=0o700)
    public.parent.chmod(0o700)
    (public / "cerebro-next").symlink_to(old / "bin/cerebro-next")
    bundle, digest, _, _ = make_bundle(tmp_path)
    with pytest.raises(dist.runtimes.LifecycleError, match="destination is preserved"):
        dist.install(bundle, digest, model, public=True)
    assert not model.exists()
    dist.install(bundle, digest, model, public=True, replace_public=True, yes=True)
    assert (receipt.stat().st_ino, receipt.read_bytes()) == identity
    assert data.read_text() == "preserve user data"
    assert (old / "bin/cerebro-next").exists()
    backups = list(model.glob('public-links-before-*.json'))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text())[str(public / "cerebro-next")] == str(old / "bin/cerebro-next")


def test_unknown_public_file_is_never_replaced(tmp_path, model, home):
    public = home / ".local/bin"
    public.mkdir(parents=True, mode=0o700)
    public.parent.chmod(0o700)
    file = public / "cerebro-next"
    file.write_text("unrelated command")
    bundle, digest, _, _ = make_bundle(tmp_path)
    with pytest.raises(dist.runtimes.LifecycleError, match="unrelated public"):
        dist.install(bundle, digest, model, public=True, replace_public=True, yes=True)
    assert file.read_text() == "unrelated command" and not model.exists()


def test_controller_upgrade_keeps_receipt_identity_and_old_code(tmp_path, model):
    _, one, _ = install_fixture(tmp_path, model)
    receipt = model / dist.base.INSTALLATION
    identity = (receipt.stat().st_ino, receipt.read_bytes())
    original = (model / "control/dist_install.py").read_bytes()
    _, two, _ = install_fixture(tmp_path, model, "b", 17)
    assert (receipt.stat().st_ino, receipt.read_bytes()) == identity
    assert (model / "control/dist_install.py").read_bytes() == original
    assert (model / "controllers" / one["candidate"]).is_dir()
    assert (model / "controllers" / two["candidate"]).is_dir()
    assert two["candidate"] in (model / "bin/cerebro-next-manage").read_text()
    dist.rollback(model, one["candidate"])
    assert two["candidate"] in (model / "bin/cerebro-next-manage").read_text()


def test_unknown_release_content_blocks_uninstall_before_deactivation(tmp_path, model):
    _, one, _ = install_fixture(tmp_path, model)
    foreign = model / "releases" / one["candidate"] / "personal.db"
    foreign.write_text("unknown user data")
    with pytest.raises(dist.runtimes.LifecycleError, match="unknown files"):
        dist.uninstall(model)
    assert dist.status(model)["active"] == one["candidate"]
    assert foreign.read_text() == "unknown user data"


def test_legacy_release_and_nested_workspace_are_retained(tmp_path, model):
    _, one, _ = install_fixture(tmp_path, model)
    release = model / "releases" / one["candidate"]
    (release / "application-inventory.json").unlink()
    legacy = release / "workspace"
    legacy.mkdir(mode=0o700)
    (legacy / "database.sqlite3").write_text("legacy preserved")
    unknown = model / "unmanaged"
    unknown.mkdir(mode=0o700)
    (unknown / "keep.txt").write_text("keep")
    result = dist.uninstall(model)
    assert result["active"] is None and result["legacy_releases_retained"] == [one["candidate"]]
    assert (legacy / "database.sqlite3").read_text() == "legacy preserved"
    assert (unknown / "keep.txt").read_text() == "keep"


def test_controller_publication_interruption_is_retryable(tmp_path, model, monkeypatch):
    _, one, _ = install_fixture(tmp_path, model)
    bundle, digest, two, _ = make_bundle(tmp_path, "b", 17)
    write = dist.base._write
    def fail(path, *args, **kwargs):
        if path == model / "bin/cerebro-next-manage":
            raise OSError("Interrupted manager publication")
        return write(path, *args, **kwargs)
    monkeypatch.setattr(dist.base, "_write", fail)
    with pytest.raises(OSError):
        dist.install(bundle, digest, model)
    assert dist.status(model)["active"] == one["candidate"]
    monkeypatch.setattr(dist.base, "_write", write)
    assert dist.install(bundle, digest, model)["active"] == two["candidate"]


def test_unknown_existing_prefix_is_unchanged(tmp_path, model):
    model.mkdir(mode=0o700)
    sentinel = model / "unmanaged.txt"
    sentinel.write_text("retained")
    bundle, digest, _, _ = make_bundle(tmp_path)
    with pytest.raises((ValueError, OSError, dist.runtimes.LifecycleError)):
        dist.install(bundle, digest, model)
    assert list(model.iterdir()) == [sentinel] and sentinel.read_text() == "retained"


def test_rollback_defaults_to_previous_application_without_internal_id(tmp_path, model):
    _, one, _ = install_fixture(tmp_path, model)
    with pytest.raises(dist.runtimes.LifecycleError, match="No previous"):
        dist.rollback(model)
    _, two, _ = install_fixture(tmp_path, model, 'b', 17)
    assert dist.status(model)['previous'] == one['candidate']
    assert dist.rollback(model)['active'] == one['candidate']
    assert dist.rollback(model)['active'] == two['candidate']


def test_post_replace_activation_failure_restores_old_application(tmp_path, model, monkeypatch):
    _, one, _ = install_fixture(tmp_path, model)
    bundle, digest, _, _ = make_bundle(tmp_path, 'b', 17)
    activate = dist.base._activate
    def fail_after_replace(*args):
        activate(*args)
        raise OSError('Simulated activation directory fsync failure')
    monkeypatch.setattr(dist.base, '_activate', fail_after_replace)
    with pytest.raises(OSError, match='fsync failure'):
        dist.install(bundle, digest, model)
    assert dist.status(model)['active'] == one['candidate']


def test_legacy_mutation_commands_cannot_bypass_dist1_guards(tmp_path, model):
    _, one, _ = install_fixture(tmp_path, model)
    note = legacy_workspace(model) / 'user-data'
    note.write_text('keep')
    for operation in (lambda: dist.base.uninstall(model),
                      lambda: dist.base.rollback(model, one['candidate']),
                      lambda: dist.base.install(tmp_path, '0' * 64, model)):
        with pytest.raises(ValueError, match='private-runtime lifecycle'):
            operation()
    assert dist.status(model)['active'] == one['candidate'] and note.read_text() == 'keep'


@pytest.mark.parametrize('mode', ['missing', 'bad', 'correct', 'tampered', 'legacy_receipt', 'unlisted',
                                  'valid_receipt', 'wrong_receipt_target', 'extra_nested', 'manifest_fifo'])
def test_bundle_entry_verifies_trusted_digest_before_dispatch(tmp_path, mode):
    import hashlib
    import os
    import shutil
    import subprocess
    from pathlib import Path
    wrapper = Path(__file__).resolve().parents[1] / 'scripts/cerebro-next-install'
    shutil.copyfile(wrapper, tmp_path / 'cerebro-next-install')
    shutil.copy2(wrapper.with_name('cerebro-install'), tmp_path / 'cerebro-install')
    controller = tmp_path / 'dist_install.py'
    controller.write_text("from pathlib import Path\nPath('executed').write_text('yes')\n")
    (tmp_path / 'candidate.json').write_text('{"format":4}')
    files = ['candidate.json', 'cerebro-install', 'cerebro-next-install']
    if mode != 'unlisted':
        files.append('dist_install.py')
    manifest = ''.join(hashlib.sha256((tmp_path/name).read_bytes()).hexdigest() + '  ' + name + '\n'
                       for name in files)
    (tmp_path / 'SHA256SUMS').write_text(manifest)
    digest = hashlib.sha256(manifest.encode()).hexdigest()
    args = [] if mode == 'missing' else ['--sha256', '0'*64 if mode == 'bad' else digest]
    if mode == 'tampered':
        controller.write_text(controller.read_text() + '# changed\n')
    if mode == 'extra_nested':
        (tmp_path / 'arbitrary').mkdir()
        (tmp_path / 'arbitrary' / 'extra').touch()
    environment = dict(os.environ)
    if mode == 'manifest_fifo':
        (tmp_path / 'SHA256SUMS').unlink()
        os.mkfifo(tmp_path / 'SHA256SUMS', 0o600)
        commands = tmp_path.parent / (tmp_path.name + "-commands")
        commands.mkdir()
        checksum = commands / "sha256sum"
        checksum.write_text("#!/bin/sh\necho 'Non-regular manifest reached checksum reader' >&2\nexit 9\n")
        checksum.chmod(0o700)
        environment["PATH"] = str(commands) + os.pathsep + environment["PATH"]
    if mode == 'legacy_receipt':
        (tmp_path / '.next-transfer-sha256').write_text('0'*64 + '  SHA256SUMS\n')
    if mode == 'valid_receipt':
        (tmp_path / '.next-transfer-sha256').write_text(digest + '  SHA256SUMS\n')
    if mode == 'wrong_receipt_target':
        (tmp_path / '.next-transfer-sha256').write_text(manifest.splitlines(keepends=True)[0])
    result = subprocess.run(['sh', str(tmp_path / 'cerebro-next-install'), *args], text=True,
                            capture_output=True, timeout=5, env=environment)
    assert "Non-regular manifest reached checksum reader" not in result.stderr
    expected = mode in {'correct', 'valid_receipt'}
    assert (result.returncode == 0) == expected
    assert (tmp_path / 'executed').exists() == expected


def test_offline_recovery_uses_same_verified_controller(tmp_path):
    import hashlib
    import shutil
    import subprocess
    from pathlib import Path
    wrapper = Path(__file__).resolve().parents[1] / 'scripts/cerebro-next-install'
    shutil.copyfile(wrapper, tmp_path / 'cerebro-next-install')
    shutil.copy2(wrapper.with_name('cerebro-install'), tmp_path / 'cerebro-install')
    (tmp_path / 'dist_install.py').write_text("import json,sys\nprint(json.dumps(sys.argv[1:]))\n")
    (tmp_path / 'candidate.json').write_text('{"format":4}')
    manifest = ''.join(hashlib.sha256((tmp_path/name).read_bytes()).hexdigest() + '  ' + name + '\n'
                       for name in ('dist_install.py', 'candidate.json', 'cerebro-install', 'cerebro-next-install'))
    (tmp_path / 'SHA256SUMS').write_text(manifest)
    digest = hashlib.sha256(manifest.encode()).hexdigest()
    result = subprocess.run(['sh', str(tmp_path / 'cerebro-next-install'), 'recover', '--sha256', digest],
                            text=True, capture_output=True, check=True)
    assert json.loads(result.stdout) == ['recover', '--sha256', digest]


def test_sealed_offline_entry_bootstraps_its_locked_runtime_without_host_python(tmp_path):
    """Run real local CPython with a synthetic offline controller, without installing."""
    import os
    import platform
    import shutil
    import subprocess
    from pathlib import Path
    from scripts import multiarch_bundle as builder

    cache = os.environ.get("CEREBRO_TEST_RUNTIME_CACHE")
    if not cache:
        pytest.skip("requires the local locked CPython archive")
    bundle = tmp_path / "bundle"
    runtime = bundle / "runtime"
    runtime.mkdir(parents=True, mode=0o700)
    architecture = platform.machine()
    lock = json.loads((builder.PROJECT / f"scripts/locks/runtime-linux-{architecture}.json").read_text())
    shutil.copyfile(Path(cache) / lock["archive"], runtime / lock["archive"])
    (bundle / "candidate.json").write_text('{"format": 4}')
    (bundle / "dist_install.py").write_text("import platform; print(platform.python_version())")
    for entry in ("cerebro-install", "cerebro-next-install"):
        shutil.copy2(builder.PROJECT / "scripts/cerebro-install", bundle / entry)
    builder.pin_bootstrap_runtime(bundle, lock)
    digest = builder.seal(bundle)
    tools = tmp_path / "commands"
    tools.mkdir()
    for name in ("dirname", "uname", "tar", "gzip", "mktemp", "rm", "cp", "sha256sum"):
        (tools / name).symlink_to(shutil.which(name))
    environment = {**os.environ, "PATH": str(tools)}
    for expected, code in [("0" * 64, 1), (digest, 0)]:
        result = subprocess.run([bundle / "cerebro-install", "--sha256", expected], env=environment,
                                capture_output=True, text=True)
        assert result.returncode == code, result.stderr
        assert (lock["python"] in result.stdout) == (code == 0)
