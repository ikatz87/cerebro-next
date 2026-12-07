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
