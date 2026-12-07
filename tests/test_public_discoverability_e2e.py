"""Exercise the signed public bootstrap with an offline native format-4 test bundle."""

import errno
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import stat
import struct
import subprocess
import sys

import pytest

from scripts import multiarch_bundle, release_assets


@pytest.fixture(scope="module")
def public_releases(tmp_path_factory):
    supplied = os.environ.get("CEREBRO_PUBLIC_TEST_BUNDLE")
    if not supplied:
        pytest.skip("set CEREBRO_PUBLIC_TEST_BUNDLE to a verified Linux x86_64 format-4 bundle")
    if sys.platform != "linux" or platform.machine() != "x86_64" or os.getuid() == 0:
        pytest.skip("requires an unprivileged Linux x86_64 account")

    source = Path(supplied).resolve(strict=True)
    metadata = multiarch_bundle.verify(source, release_assets.sha(source / "SHA256SUMS"))
    assert metadata["format"] == 4 and metadata["target"]["architecture"] == "x86_64"
    root = tmp_path_factory.mktemp("public-release")
    tools = root / "tools"
    tools.mkdir()
    for name in ("dirname", "openssl", "sha256sum"):
        executable = shutil.which(name)
        assert executable, f"{name} is required for the public bootstrap"
        (tools / name).symlink_to(Path(executable).resolve())
    (tools / "python3").symlink_to(Path(sys.executable).resolve())
    server = root / "releases"
    server.mkdir()
    curl = tools / "curl"
    curl.write_text(f"#!{tools / 'python3'}\n" + """from pathlib import Path
import os
import shutil
import sys

destination, url = sys.argv[-2:]
prefix = "https://github.com/ikatz87/cerebro-next/releases/download/"
assert url.startswith(prefix)
tag, name = url[len(prefix):].split("/")
shutil.copyfile(Path(os.environ["TEST_SERVER"]) / tag / name, destination)
""")
    curl.chmod(0o700)

    bundle = root / "bundle"
    shutil.copytree(source, bundle)
    manifest_path = bundle / "candidate.json"
    manifest = json.loads(manifest_path.read_text())
    for name in ("cerebro-install", "dist_install.py", "next_install.py", "private_runtime.py"):
        shutil.copy2(Path(__file__).resolve().parents[1] / "scripts" / name, bundle / name)

    key = root / "disposable-test-key.pem"
    subprocess.run([str(tools / "openssl"), "genpkey", "-algorithm", "RSA",
                    "-out", str(key)], check=True, capture_output=True)
    tags = ("v9.0.0-alpha.1", "v9.0.0-alpha.2")
    # Give the second archive a distinct candidate identity. The installed
    # wheel stays the supplied version so test bundles need no rebuild.
    commits = (manifest["source_commit"], "b" * 40)
    for tag, commit in zip(tags, commits, strict=True):
        manifest_path.write_text(json.dumps({**manifest, "source_commit": commit, "candidate": f"ng-{commit}"}))
        digest = multiarch_bundle.seal(bundle)
        stage = server / tag
        stage.mkdir()
        archive = stage / release_assets.asset_name(commit, "x86_64")
        release_assets.archive_bundle(bundle, archive, top="cerebro-linux-x86_64")
        records = [
            {"architecture": "x86_64", "source_commit": commit, "filename": archive.name,
             "sha256": release_assets.sha(archive), "bundle_sha256": digest},
            # This test service is x86_64-only. The verifier still sees the two
            # architecture records required by a production release manifest.
            {"architecture": "aarch64", "source_commit": commit,
             "filename": release_assets.asset_name(commit, "aarch64"),
             "sha256": "0" * 64, "bundle_sha256": "0" * 64},
        ]
        release_assets.prepare_public(stage, records, tag, key, prerelease=True)
    return server, tools, tags, commits, manifest["version"]


@pytest.fixture
def public_home(tmp_path, public_releases):
    server, tools, _, _, _ = public_releases
    home = tmp_path / "test home"
    home.mkdir(mode=0o750)
    home.chmod(0o750)
    for directory in (home / ".local", home / ".local/share", home / ".local/bin"):
        directory.mkdir(mode=0o775)
        directory.chmod(0o775)
    # Existing startup files are deliberately inert and must stay byte-identical.
    (home / ".bashrc").write_text("# existing interactive shell config\n")
    (home / ".profile").write_text("# existing login shell config\n")
    temporary = tmp_path / "tmp"
    temporary.mkdir(mode=0o700)
    env = {
        "HOME": str(home), "PATH": str(tools), "SHELL": "/bin/bash",
        "TMPDIR": str(temporary), "TEST_SERVER": str(server), "LANG": "C.UTF-8",
        "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".state"),
        "XDG_DATA_HOME": str(home / ".data"), "XDG_CACHE_HOME": str(home / ".cache"),
    }
    return home, env


def shell(env, command):
    return subprocess.run(["/bin/sh", "-c", command], capture_output=True, text=True,
                          env=env, cwd=env["HOME"], timeout=90)


def bootstrap(env, tag, *options):
    source = Path(env["TEST_SERVER"]) / tag / "install.sh"
    arguments = shlex.join(("--version", tag, *options))
    return shell(env, f"umask 0002; /bin/sh -s -- {arguments} < {shlex.quote(str(source))}")


def assert_cli(env, version, activation=None):
    command = "cerebro --version && cerebro --help"
    if activation is not None:
        command = f"{activation}\n{command}"
    result = shell(env, command)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert f"Cerebro {version}" in result.stdout
    assert "Usage:" in result.stdout


def directories(home):
    return home / ".local", home / ".local/share", home / ".local/bin"


def assert_home_preserved(home, modes=(0o775, 0o775, 0o775)):
    assert stat.S_IMODE(home.stat().st_mode) == 0o750
    for directory, mode in zip(directories(home), modes, strict=True):
        assert stat.S_IMODE(directory.stat().st_mode) == mode
        assert directory.stat().st_uid == os.getuid()
    assert (home / ".bashrc").read_text() == "# existing interactive shell config\n"
    assert (home / ".profile").read_text() == "# existing login shell config\n"


def preserved_diagnostics(env, result):
    reports = Path(env["TMPDIR"]).glob("cerebro-install-*.log")
    return result.stderr + "".join(log.read_text() for log in reports)


@pytest.mark.parametrize("public_bin_on_path", [True, False])
def test_public_bootstrap_standard_755(public_releases, public_home, public_bin_on_path):
    _, _, (first, _), _, version = public_releases
    home, env = public_home
    for directory in directories(home):
        directory.chmod(0o755)
    public_bin = home / ".local/bin"
    if public_bin_on_path:
        env["PATH"] = f"{public_bin}:{env['PATH']}"
    assert shell(env, "command -v getent || command -v getfacl || command -v id").returncode != 0
    result = bootstrap(env, first)
    assert result.returncode == 0, (result.stdout, result.stderr)
    prefix = home / ".local/share/cerebro-next-private"
    assert f"Installation directory: {prefix}" in result.stdout
    assert (public_bin / "cerebro").readlink() == prefix / "bin/cerebro"
    assert not (home / ".cerebro-next-private").exists()
    if public_bin_on_path:
        assert "CLI activation is required" not in result.stdout
        assert_cli(env, version)
    else:
        assert "CLI activation is required" in result.stdout
        line = f"export PATH={shlex.quote(str(prefix / 'bin'))}${{PATH:+:$PATH}}"
        assert line in result.stdout
        assert shell(env, "command -v cerebro").returncode != 0
        assert_cli(env, version, line)
    assert_home_preserved(home, (0o755, 0o755, 0o755))


def test_public_bootstrap_fallback_775_then_authorized_repair(public_releases, public_home):
    _, _, (first, second), (original, upgraded), version = public_releases
    home, env = public_home
    public_bin = home / ".local/bin"
    env["PATH"] = f"{public_bin}:{env['PATH']}"
    result = bootstrap(env, first)
    assert result.returncode == 0, (result.stdout, result.stderr)
    prefix = home / ".cerebro-next-private"
    activation = f"export PATH={shlex.quote(str(prefix / 'bin'))}${{PATH:+:$PATH}}"
    assert f"Installation directory: {prefix}" in result.stdout
    assert "Private installation selected:" in result.stdout
    assert "Public launchers were not registered:" in result.stdout and activation in result.stdout
    assert "CLI activation is required" in result.stdout
    assert shell(env, "command -v cerebro").returncode != 0
    assert_cli(env, version, activation)
    assert list(public_bin.iterdir()) == []
    assert_home_preserved(home)

    result = bootstrap(env, second, "--fix-launcher-permissions")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert f"Installation directory: {prefix}" in result.stdout
    assert "CLI activation is required" not in result.stdout
    assert (prefix / "current").readlink() == Path("releases") / f"ng-{upgraded}"
    assert not (home / ".local/share/cerebro-next-private").exists()
    assert (public_bin / "cerebro").readlink() == prefix / "bin/cerebro"
    assert (public_bin / "cerebro-manage").readlink() == prefix / "bin/cerebro-manage"
    assert_home_preserved(home, (0o755, 0o775, 0o755))

    assert_cli(env, version)
    hermes_env = {"HOME": str(home), "PATH": str(public_bin), "LANG": "C.UTF-8"}
    assert_cli(hermes_env, version)
    rollback = shell(hermes_env, f"cerebro-manage rollback --candidate ng-{original}")
    assert rollback.returncode == 0, (rollback.stdout, rollback.stderr)
    assert (prefix / "current").readlink() == Path("releases") / f"ng-{original}"
    assert_cli(hermes_env, version)

    unrelated = public_bin / "unrelated"
    unrelated.write_text("keep me\n")
    uninstall = shell(hermes_env, "cerebro-manage uninstall")
    assert uninstall.returncode == 0, (uninstall.stdout, uninstall.stderr)
    assert list((prefix / "releases").iterdir()) == []
    assert {path.name for path in public_bin.iterdir()} == {unrelated.name}
    assert unrelated.read_text() == "keep me\n"
    assert (prefix / "bin/cerebro-manage").is_file()
    assert shell(hermes_env, "command -v cerebro").returncode != 0
    assert_home_preserved(home, (0o755, 0o775, 0o755))


@pytest.mark.parametrize("share_mode", [0o775, 0o755])
def test_public_bootstrap_fresh_authorized_repair(public_releases, public_home, share_mode):
    _, _, (first, _), _, version = public_releases
    home, env = public_home
    _, share, public_bin = directories(home)
    share.chmod(share_mode)
    env["PATH"] = f"{public_bin}:{env['PATH']}"
    result = bootstrap(env, first, "--fix-launcher-permissions")
    assert result.returncode == 0, (result.stdout, result.stderr)
    if share_mode & stat.S_IWGRP:
        prefix = home / ".cerebro-next-private"
    else:
        prefix = share / "cerebro-next-private"
    assert f"Installation directory: {prefix}" in result.stdout
    assert "CLI activation is required" not in result.stdout
    assert (public_bin / "cerebro").readlink() == prefix / "bin/cerebro"
    assert_cli(env, version)
    assert_home_preserved(home, (0o755, share_mode, 0o755))


@pytest.mark.parametrize("unsafe", ["world-writable", "symlink"])
def test_public_bootstrap_repair_rejects_unsafe_launcher_directory(public_releases, public_home, unsafe):
    _, _, (first, _), _, _ = public_releases
    home, env = public_home
    local, share, public_bin = directories(home)
    if unsafe == "world-writable":
        public_bin.chmod(0o777)
        target_dir = public_bin
    else:
        target_dir = home / "unrelated"
        target_dir.mkdir(mode=0o755)
        public_bin.rmdir()
        public_bin.symlink_to(target_dir, target_is_directory=True)
    result = bootstrap(env, first, "--fix-launcher-permissions")
    assert result.returncode != 0, (result.stdout, result.stderr)
    assert not (home / ".cerebro-next-private").exists()
    assert not (share / "cerebro-next-private").exists()
    assert list(target_dir.iterdir()) == []
    assert stat.S_IMODE(local.stat().st_mode) == 0o775
    assert stat.S_IMODE(share.stat().st_mode) == 0o775
    if unsafe == "world-writable":
        assert stat.S_IMODE(public_bin.stat().st_mode) == 0o777
    else:
        assert public_bin.readlink() == target_dir


def test_public_bootstrap_repair_preserves_default_acl(public_releases, public_home):
    _, _, (first, _), _, _ = public_releases
    home, env = public_home
    public_bin = home / ".local/bin"
    # Linux ACL xattr format with default owner, group and other permissions.
    entries = ((0x01, 7), (0x04, 7), (0x20, 5))
    acl = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", tag, mode, 0xFFFFFFFF) for tag, mode in entries)
    try:
        os.setxattr(public_bin, "system.posix_acl_default", acl)
    except OSError as error:
        if error.errno != errno.ENOTSUP:
            raise
        pytest.skip("filesystem does not support POSIX ACLs")

    result = bootstrap(env, first, "--fix-launcher-permissions")
    assert result.returncode != 0, (result.stdout, result.stderr)
    assert "ACL" in preserved_diagnostics(env, result)
    assert os.getxattr(public_bin, "system.posix_acl_default") == acl
    assert not (home / ".cerebro-next-private").exists()
    assert list(public_bin.iterdir()) == []
    assert_home_preserved(home)


def test_public_bootstrap_repair_preserves_launcher_collision(public_releases, public_home):
    _, _, (first, _), _, _ = public_releases
    home, env = public_home
    launcher = home / ".local/bin/cerebro"
    launcher.write_text("# unrelated executable\n")
    launcher.chmod(0o700)
    result = bootstrap(env, first, "--fix-launcher-permissions")
    assert result.returncode != 0, (result.stdout, result.stderr)
    assert "unrelated public command is preserved" in preserved_diagnostics(env, result)
    assert launcher.read_text() == "# unrelated executable\n"
    assert {path.name for path in launcher.parent.iterdir()} == {"cerebro"}
    assert not (home / ".local/share/cerebro-next-private").exists()
    assert not (home / ".cerebro-next-private").exists()
    assert_home_preserved(home)
