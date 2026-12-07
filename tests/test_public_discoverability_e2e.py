"""Exercise the signed public bootstrap with an offline native format-4 test bundle."""

import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import stat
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

    account_files = root / "test-accounts"
    account_files.mkdir()
    uid, gid = os.getuid(), os.getgid()
    (account_files / "nsswitch.conf").write_text("passwd: files\ngroup: files\ngshadow: files\n")
    (account_files / "passwd").write_text(f"fixture:x:{uid}:{gid}::/:/bin/sh\n")
    (account_files / "group").write_text(f"fixture:x:{gid}:\n")
    shadow = account_files / "gshadow"
    shadow.write_text("fixture:!::\n")

    bundle = root / "bundle"
    shutil.copytree(source, bundle)
    manifest_path = bundle / "candidate.json"
    manifest = json.loads(manifest_path.read_text())
    for name in ("cerebro-install", "dist_install.py", "private_runtime.py"):
        shutil.copy2(Path(__file__).resolve().parents[1] / "scripts" / name, bundle / name)
    # Redirect only the account sources in the disposable controller. The
    # actual account parser, directory checks and runtime are used unchanged.
    controller = Path(__file__).resolve().parents[1] / "scripts/next_install.py"
    code = controller.read_text()
    assert '_ACCOUNT_CONFIG = Path("/etc")' in code
    assert '_PAM_GROUP_POLICY = Path("/usr/share/pam/security/group.conf")' in code
    code = code.replace('_ACCOUNT_CONFIG = Path("/etc")', f"_ACCOUNT_CONFIG = Path({str(account_files)!r})")
    code = code.replace('_PAM_GROUP_POLICY = Path("/usr/share/pam/security/group.conf")',
                        f"_PAM_GROUP_POLICY = Path({str(account_files / 'vendor-group.conf')!r})")
    (bundle / "next_install.py").write_text(code)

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
    return server, tools, shadow, tags, commits, manifest["version"]


@pytest.fixture
def public_home(tmp_path, public_releases):
    server, tools, shadow, _, _, _ = public_releases
    shadow.chmod(0o600)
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


def bootstrap(env, tag):
    source = Path(env["TEST_SERVER"]) / tag / "install.sh"
    return shell(env, f"umask 0002; /bin/sh -s -- --version {shlex.quote(tag)} < {shlex.quote(str(source))}")


def assert_cli(env, version, activation=None):
    command = "cerebro --version && cerebro --help"
    if activation is not None:
        command = f"{activation}\n{command}"
    result = shell(env, command)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert f"Cerebro {version}" in result.stdout
    assert "Usage:" in result.stdout


def assert_home_preserved(home):
    assert stat.S_IMODE(home.stat().st_mode) == 0o750
    for directory in (home / ".local", home / ".local/share", home / ".local/bin"):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o775
    assert (home / ".bashrc").read_text() == "# existing interactive shell config\n"
    assert (home / ".profile").read_text() == "# existing login shell config\n"


@pytest.mark.parametrize("public_bin_on_path", [True, False])
def test_public_bootstrap_standard_775(public_releases, public_home, public_bin_on_path):
    _, _, _, (first, _), _, version = public_releases
    home, env = public_home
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
    assert_home_preserved(home)


def test_public_bootstrap_fallback_775_lifecycle(public_releases, public_home):
    _, _, shadow, (first, second), (original, upgraded), version = public_releases
    home, env = public_home
    public_bin = home / ".local/bin"
    env["PATH"] = f"{public_bin}:{env['PATH']}"
    shadow.chmod(0o000)
    result = bootstrap(env, first)
    assert result.returncode == 0, (result.stdout, result.stderr)
    prefix = home / ".cerebro-next-private"
    activation = f"export PATH={shlex.quote(str(prefix / 'bin'))}${{PATH:+:$PATH}}"
    assert f"Installation directory: {prefix}" in result.stdout
    assert "Private installation selected:" in result.stdout and "permission denied reading" in result.stdout
    assert "Public launchers were not registered:" in result.stdout and activation in result.stdout
    assert "CLI activation is required" in result.stdout
    assert shell(env, "command -v cerebro").returncode != 0
    assert_cli(env, version, activation)
    assert not (home / ".local/share/cerebro-next-private").exists()
    assert list(public_bin.iterdir()) == []

    result = bootstrap(env, second)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert (prefix / "current").readlink() == Path("releases") / f"ng-{upgraded}"
    assert_cli(env, version, activation)
    rollback = shell(env, f"{activation}\ncerebro-manage rollback --candidate ng-{original}")
    assert rollback.returncode == 0, (rollback.stdout, rollback.stderr)
    assert (prefix / "current").readlink() == Path("releases") / f"ng-{original}"
    assert_cli(env, version, activation)
    uninstall = shell(env, f"{activation}\ncerebro-manage uninstall")
    assert uninstall.returncode == 0, (uninstall.stdout, uninstall.stderr)
    assert list((prefix / "releases").iterdir()) == []
    assert shell(env, f"{activation}\ncerebro --version").returncode != 0
    assert list(public_bin.iterdir()) == []
    assert_home_preserved(home)


@pytest.mark.parametrize("private_prefix", [False, True])
def test_public_bootstrap_checks_prefix_and_launcher_directory_independently(public_releases, public_home, private_prefix):
    _, _, shadow, (first, _), _, version = public_releases
    home, env = public_home
    (home / ".local").chmod(0o750)
    share = home / ".local/share"
    public_bin = home / ".local/bin"
    env["PATH"] = f"{public_bin}:{env['PATH']}"
    shadow.chmod(0o000)
    if private_prefix:
        prefix = home / ".cerebro-next-private"
        public_bin.chmod(0o755)
    else:
        prefix = share / "cerebro-next-private"
        share.chmod(0o755)

    result = bootstrap(env, first)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert f"Installation directory: {prefix}" in result.stdout
    if private_prefix:
        assert "Private installation selected:" in result.stdout
        assert (public_bin / "cerebro").readlink() == prefix / "bin/cerebro"
        assert "CLI activation is required" not in result.stdout
        assert_cli(env, version)
    else:
        line = f"export PATH={shlex.quote(str(prefix / 'bin'))}${{PATH:+:$PATH}}"
        assert "Public launchers were not registered:" in result.stdout and line in result.stdout
        assert list(public_bin.iterdir()) == []
        assert_cli(env, version, line)


def test_public_bootstrap_preserves_launcher_collision(public_releases, public_home):
    _, _, _, (first, _), _, _ = public_releases
    home, env = public_home
    launcher = home / ".local/bin/cerebro"
    launcher.write_text("# unrelated executable\n")
    launcher.chmod(0o700)
    result = bootstrap(env, first)
    assert result.returncode != 0
    reports = Path(env["TMPDIR"]).glob("cerebro-install-*.log")
    diagnostics = result.stderr + "".join(log.read_text() for log in reports)
    assert "unrelated public command is preserved" in diagnostics
    assert launcher.read_text() == "# unrelated executable\n"
    assert {path.name for path in launcher.parent.iterdir()} == {"cerebro"}
    assert not (home / ".local/share/cerebro-next-private").exists()
    assert not (home / ".cerebro-next-private").exists()
    assert_home_preserved(home)
