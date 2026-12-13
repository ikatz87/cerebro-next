"""Verify the generated POSIX bootstrap with a local, simulated release service."""

import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys

import pytest

from scripts import release_assets as assets


@pytest.fixture
def distribution(tmp_path):
    signing_key = tmp_path / "test-private.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-out", signing_key],
                   check=True, capture_output=True)
    server = tmp_path / "releases"
    server.mkdir()
    stage = server / "v0.4.28-alpha.1"
    stage.mkdir()
    records = []
    for architecture in assets.ARCHITECTURES:
        bundle = tmp_path / architecture
        bundle.mkdir()
        commit = "a" * 40
        (bundle / "candidate.json").write_text(json.dumps({"format": 4, "source_commit": commit}))
        (bundle / "target.json").write_text(json.dumps({"architecture": architecture}))
        (bundle / "SHA256SUMS").write_text("fixture checksum manifest\n")
        dispatcher = bundle / "cerebro-install"
        dispatcher.write_text("""#!/bin/sh
case "$1" in
    status)
        printf '%s\n' '{"result":{"active":"ng-example","active_version":"0.4.27"}}'
        exit 0 ;;
esac
printf '%s\n' "$1" > "$TEST_DISPATCH"
printf '%s\n' "$@" > "$TEST_DISPATCH.args"
""")
        dispatcher.chmod(0o700)
        name = assets.asset_name(commit, architecture)
        assets.archive_bundle(bundle, stage / name, top=f"cerebro-linux-{architecture}")
        records.append({"architecture": architecture, "source_commit": commit, "filename": name,
                        "sha256": assets.sha(stage / name), "bundle_sha256": assets.sha(bundle / "SHA256SUMS")})
    assets.prepare_public(stage, records, stage.name, signing_key, prerelease=True)
    (server / "latest").symlink_to(stage)
    tools = tmp_path / "bin"
    tools.mkdir()
    curl = tools / "curl"
    curl.write_text(f"#!{sys.executable}\n" + """import os
from pathlib import Path
import shutil
import sys

destination, url = sys.argv[-2:]
assert url.startswith("https://github.com/ikatz87/cerebro-next/releases/")
parts = url.split("/")
tag = "latest" if parts[-3] == "latest" else parts[-2]
if os.environ.get("INTERRUPT") == "1" and url.endswith(".tar.gz"):
    Path(destination).write_bytes(b"partial")
    sys.stderr.write("fixture transfer interrupted")
    sys.exit(18)
shutil.copyfile(Path(os.environ["TEST_SERVER"]) / tag / parts[-1], destination)
""")
    curl.chmod(0o700)
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    environment = {**os.environ, "PATH": str(tools) + os.pathsep + os.environ["PATH"],
                   "TEST_SERVER": str(server), "TEST_DISPATCH": str(tmp_path / "dispatch"),
                   "TMPDIR": str(temporary)}
    return stage, environment, tmp_path / "prefix", temporary


def run_bootstrap(stage, environment, prefix, *options):
    with (stage / "install.sh").open("rb") as script:
        return subprocess.run(["sh", "-s", "--", "--prefix", str(prefix), *options], cwd=prefix.parent,
                              stdin=script, capture_output=True, text=True, env=environment)


@pytest.mark.skipif(sys.platform != "linux" or platform.machine() not in assets.ARCHITECTURES,
                    reason="DIST-1 requires supported Linux")
def test_explicit_alpha_and_existing_prefix(distribution):
    stage, env, prefix, temporary = distribution
    assert run_bootstrap(stage, env, prefix, "--version", stage.name).returncode == 0
    assert Path(env["TEST_DISPATCH"]).read_text() == "install\n"
    prefix.mkdir()
    result = run_bootstrap(stage, env, prefix, "--version", stage.name, "--verbose")
    assert result.returncode == 0, result.stderr
    assert "Installed release: 0.4.27." in result.stdout
    assert "Downloading cerebro-release.json" in result.stderr
    assert Path(env["TEST_DISPATCH"]).read_text() == "upgrade\n"
    assert not list(temporary.iterdir())


def test_signed_bootstrap_defers_default_location_to_verified_controller(distribution):
    stage, env, prefix, _ = distribution
    with (stage / "install.sh").open("rb") as script:
        result = subprocess.run(["sh", "-s", "--", "--version", stage.name], cwd=prefix.parent,
                                stdin=script, capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stderr
    arguments = Path(env["TEST_DISPATCH"] + ".args").read_text().splitlines()
    assert arguments[0] == "install" and "--prefix" not in arguments


@pytest.mark.parametrize(("failure", "message"), [
    ("signature", "signature verification failed"),
    ("corrupt", "package SHA-256 verification failed"),
    ("interrupted", "curl exit 18"),
    ("alpha-latest", "stable channel"),
])
def test_rejection_before_install(distribution, failure, message):
    stage, env, prefix, temporary = distribution
    if failure == "signature":
        (stage / assets.PUBLIC_SIGNATURE).write_bytes(b"invalid signature")
    elif failure == "corrupt":
        for archive in stage.glob("*.tar.gz"):
            archive.write_bytes(b"invalid archive")
    elif failure == "interrupted":
        env["INTERRUPT"] = "1"
    options = () if failure == "alpha-latest" else ("--version", stage.name)
    result = run_bootstrap(stage, env, prefix, *options)
    assert result.returncode == 1 and message in result.stderr
    assert not prefix.exists()
    assert not Path(env["TEST_DISPATCH"]).exists()
    log, = temporary.iterdir()
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    assert message in log.read_text()
    if failure == "interrupted":
        assert "fixture transfer interrupted" in log.read_text()


def test_manifest_verified_with_pinned_key(distribution, tmp_path):
    stage, _, _, _ = distribution
    manifest, signature = stage / assets.PUBLIC_MANIFEST, stage / assets.PUBLIC_SIGNATURE
    public_key = stage / "cerebro-release-public.pem"
    assert assets.verify_public(manifest, signature, public_key)["tag"] == stage.name
    modified = tmp_path / "modified.json"
    shutil.copyfile(manifest, modified)
    modified.write_bytes(modified.read_bytes() + b" ")
    with pytest.raises(ValueError, match="signature verification failed"):
        assets.verify_public(modified, signature, public_key)


@pytest.mark.parametrize("failure", [None, "signature", "archive"])
def test_one_command_offline_signed_distribution(distribution, failure):
    stage, env, prefix, _ = distribution
    curl = Path(env["PATH"].split(os.pathsep)[0]) / "curl"
    curl.write_text("#!/bin/sh\nexit 92\n")
    if failure == "signature":
        (stage / assets.PUBLIC_SIGNATURE).write_bytes(b"invalid")
    elif failure == "archive":
        for archive in stage.glob("*.tar.gz"):
            archive.write_bytes(b"corrupt")
    result = run_bootstrap(stage, env, prefix, "--offline", str(stage))
    if failure:
        assert result.returncode != 0 and "verification failed" in result.stderr
        assert not Path(env["TEST_DISPATCH"]).exists()
    else:
        assert result.returncode == 0, result.stderr
        assert Path(env["TEST_DISPATCH"]).read_text() == "install\n"


@pytest.mark.parametrize(("offline", "host_openssl", "damage_signature"), [
    (True, True, False), (False, True, False), (True, False, False), (True, False, True),
])
def test_signed_bootstrap_without_host_python(distribution, tmp_path, offline, host_openssl, damage_signature):
    """Use the locked native CPython, a synthetic signed archive and an inert installer."""
    import hashlib
    from scripts import private_runtime

    stage, env, prefix, _ = distribution
    cache = os.environ.get("CEREBRO_TEST_RUNTIME_CACHE")
    if not cache:
        pytest.skip("requires local locked CPython archives")
    architecture = platform.machine()
    lock = json.loads((Path(assets.__file__).parent / "locks" / f"runtime-linux-{architecture}.json").read_text())
    source = Path(cache) / lock["archive"]
    assert private_runtime.sha(source) == lock["sha256"]
    bundle = tmp_path / architecture
    (bundle / "runtime").mkdir()
    shutil.copyfile(source, bundle / "runtime" / lock["archive"])
    if not host_openssl:
        wheel_cache = os.environ.get("CEREBRO_TEST_WHEEL_CACHE")
        if not wheel_cache:
            pytest.skip("requires local locked verification wheels")
        wheels = bundle / "wheels"
        wheels.mkdir()
        packages = json.loads((Path(assets.__file__).parent / "locks" / f"linux-{architecture}.json").read_text())
        for wheel in packages["wheels"]:
            if wheel["name"] in {"cryptography", "cffi", "pycparser"}:
                cached = Path(wheel_cache) / wheel["filename"]
                assert private_runtime.sha(cached) == wheel["sha256"]
                shutil.copyfile(cached, wheels / cached.name)
    manifest = json.loads((stage / assets.PUBLIC_MANIFEST).read_text())
    asset = next(row for row in manifest["assets"] if row["architecture"] == architecture)
    archive = stage / asset["filename"]
    archive.unlink()  # Replace only the synthetic release fixture.
    assets.archive_bundle(bundle, archive, top=f"cerebro-linux-{architecture}")
    with archive.open("rb") as stream:
        asset["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    assets.prepare_public(stage, manifest["assets"], stage.name, tmp_path / "test-private.pem", prerelease=True)
    tools_dir = tmp_path / "bin"
    if damage_signature:
        (stage / assets.PUBLIC_SIGNATURE).write_bytes(b"invalid signature")
    for name in ("sh", "sha256sum", "tar", "gzip", "uname", "cp", "rm", "mktemp"):
        (tools_dir / name).symlink_to(shutil.which(name))
    if host_openssl:
        (tools_dir / "openssl").symlink_to(shutil.which("openssl"))
    env["PATH"] = str(tools_dir)
    options = ["--offline", str(stage)] if offline else ["--version", stage.name]
    result = run_bootstrap(stage, env, prefix, *options)
    if damage_signature:
        assert result.returncode != 0 and "signature verification failed" in result.stderr
        assert not Path(env["TEST_DISPATCH"]).exists()
    else:
        assert result.returncode == 0, result.stderr
        assert Path(env["TEST_DISPATCH"]).read_text() == "install\n"


@pytest.mark.parametrize(("architecture", "elf_machine"), [("x86_64", 62), ("aarch64", 183)])
def test_local_locked_runtime_has_expected_linux_elf(architecture, elf_machine):
    import tarfile
    from scripts import private_runtime

    cache = os.environ.get("CEREBRO_TEST_RUNTIME_CACHE")
    if not cache:
        pytest.skip("requires the local locked CPython archives")
    lock_path = Path(assets.__file__).parent / "locks" / f"runtime-linux-{architecture}.json"
    lock = private_runtime.descriptor(json.loads(lock_path.read_text()))
    archive = Path(cache) / lock["archive"]
    assert private_runtime.sha(archive) == lock["sha256"]
    with tarfile.open(archive, "r:gz") as bundle, bundle.extractfile("python/bin/python3.12") as binary:
        header = binary.read(20)
    assert header.startswith(b"\x7fELF\x02\x01")
    assert int.from_bytes(header[18:20], "little") == elf_machine


@pytest.mark.parametrize(("architecture", "elf_machine"), [("x86_64", 62), ("aarch64", 183)])
def test_locked_signature_verifier_wheels_match_the_target(architecture, elf_machine):
    import zipfile

    cache = os.environ.get("CEREBRO_TEST_WHEEL_CACHE")
    if not cache:
        pytest.skip("requires the local locked verifier wheels")
    lock = json.loads((Path(assets.__file__).parent / "locks" / f"linux-{architecture}.json").read_text())
    required = {"cryptography", "cffi", "pycparser"}
    wheels = {row["name"]: row for row in lock["wheels"] if row["name"] in required}
    assert wheels.keys() == required
    for name, row in wheels.items():
        path = Path(cache) / row["filename"]
        assert assets.sha(path) == row["sha256"]
        with zipfile.ZipFile(path) as wheel:
            binaries = [member for member in wheel.namelist() if member.endswith(".so")]
            assert bool(binaries) == (name != "pycparser")
            for binary in binaries:
                with wheel.open(binary) as stream:
                    header = stream.read(20)
                assert header.startswith(b"\x7fELF\x02\x01")
                assert int.from_bytes(header[18:20], "little") == elf_machine
