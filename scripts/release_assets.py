#!/usr/bin/env python3
"""Prepare DIST-1 release assets and verify public or private distribution."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

REPOSITORY = "ikatz87/cerebro-next"
ARCHITECTURES = ("x86_64", "aarch64")
PUBLIC_MANIFEST = "cerebro-release.json"
PUBLIC_SIGNATURE = PUBLIC_MANIFEST + ".sig"
TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
DIGEST = re.compile(r"[a-f0-9]{64}")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical_new(path):
    path = path.absolute()
    if path.resolve() != path or os.path.lexists(path):
        raise ValueError("Use a new canonical destination; existing files are never overwritten.")
    if not path.parent.is_dir():
        raise ValueError("Create the destination's parent directory first.")
    for parent in (path.parent, *path.parent.parents):
        info = parent.lstat()
        sticky_system = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in {0, os.getuid()}
                or (info.st_mode & 0o022 and not sticky_system)):
            raise ValueError("Unsafe artifact destination ancestor.")
    return path


def asset_name(commit, architecture):
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or architecture not in ARCHITECTURES:
        raise ValueError("Use an exact source commit and supported architecture.")
    return f"cerebro-{commit}-linux-{architecture}.tar.gz"


def archive_bundle(bundle, archive, *, top):
    """Stable ordering, timestamps, owners and permissions; no filesystem links."""
    with archive.open("xb") as outgoing, gzip.GzipFile(filename="", mode="wb", fileobj=outgoing, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w|") as stream:
            for path in (bundle, *sorted(bundle.rglob("*"))):
                info = path.lstat()
                if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)) or path.is_symlink():
                    raise ValueError("Release archives must contain only directories and regular files.")
                name = top if path == bundle else top + "/" + path.relative_to(bundle).as_posix()
                member = tarfile.TarInfo(name)
                member.mode = 0o700 if path.is_dir() or info.st_mode & 0o100 else 0o600
                if path.is_dir():
                    member.type = tarfile.DIRTYPE
                    stream.addfile(member)
                else:
                    member.size = info.st_size
                    with path.open("rb") as source:
                        stream.addfile(member, source)


def prepare(release, output, *, tag=None, signing_key=None, prerelease=False):
    # Build-side verification uses the established DIST-1 verifier, never downloaded code.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import multiarch_bundle as builder
    output = canonical_new(output)
    if (tag is None) != (signing_key is None) or (prerelease and tag is None):
        raise ValueError("Provide both --tag and --signing-key for public distribution.")
    if tag is not None and (not TAG.fullmatch(tag) or tag == "latest"):
        raise ValueError("Use an explicit release tag.")
    records = json.loads((release / "release.json").read_text())
    if (not isinstance(records, list) or len(records) != 2
            or {r["target"]["architecture"] for r in records} != set(ARCHITECTURES)):
        raise ValueError("Require a complete verified two-platform DIST-1 release.")
    assets = []
    runtimes = {}
    with tempfile.TemporaryDirectory(prefix=".release-assets-", dir=output.parent) as temporary:
        stage = Path(temporary) / "assets"
        stage.mkdir(mode=0o700)
        for record in records:
            arch = record["target"]["architecture"]
            if record["path"] != f"linux-{arch}":
                raise ValueError("Invalid release bundle path.")
            bundle = release / record["path"]
            verified = builder.verify(bundle, record["sha256"])
            if (verified["format"] != 4 or verified["source_commit"] != record["source_commit"]
                    or verified["target"]["architecture"] != arch):
                raise ValueError("Release provenance differs from the verified bundle.")
            runtimes[arch] = builder.private.descriptor(json.loads((bundle / "runtime.json").read_bytes()))
            if runtimes[arch]["architecture"] != arch:
                raise ValueError("Release runtime architecture differs from its verified target.")
            filename = asset_name(verified["source_commit"], arch)
            archive_bundle(bundle, stage / filename, top=f"cerebro-linux-{arch}")
            # Recheck after archiving to detect a source modified during packaging.
            builder.verify(bundle, record["sha256"])
            assets.append({"filename": filename, "sha256": sha(stage / filename),
                           "bundle_sha256": record["sha256"], "source_commit": record["source_commit"], "architecture": arch})
        if len({a["source_commit"] for a in assets}) != 1:
            raise ValueError("Architecture assets must have the same source commit.")
        shutil.copyfile(Path(__file__), stage / "cerebro-download.py")
        helper_sha = sha(stage / "cerebro-download.py")
        (stage / "release-assets.json").write_text(json.dumps({"repository": REPOSITORY, "assets": assets, "download_helper_sha256": helper_sha}, indent=2) + "\n")
        (stage / "SHA256SUMS").write_text("".join(f"{a['sha256']}  {a['filename']}\n" for a in assets) + f"{helper_sha}  cerebro-download.py\n")
        if tag is not None:
            prepare_public(stage, assets, tag, signing_key, prerelease, runtimes=runtimes)
        stage.rename(output)
    return {"output": str(output), "assets": assets, "published": False}


def extract(archive, destination, architecture):
    top = f"cerebro-linux-{architecture}"
    seen = set()
    total = 0
    with tarfile.open(archive, "r:gz") as stream:
        for member in stream:
            parts = Path(member.name).parts
            if (not parts or parts[0] != top or Path(member.name).is_absolute() or ".." in parts
                    or member.name in seen or not (member.isfile() or member.isdir())):
                raise ValueError("Unsafe or duplicate release archive member.")
            seen.add(member.name)
            total += member.size
            if len(seen) > 100000 or total > 8 * 1024**3:
                raise ValueError("Release archive exceeds supported limits.")
            target = destination / member.name
            if member.isdir():
                target.mkdir(mode=0o700, parents=True, exist_ok=True)
            else:
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with stream.extractfile(member) as source, target.open("xb") as outgoing:
                    shutil.copyfileobj(source, outgoing)
                target.chmod(0o700 if member.mode & 0o100 else 0o600)
    bundle = destination / top
    manifest = json.loads((bundle / "candidate.json").read_text())
    if manifest.get("format") != 4:
        raise ValueError("Downloaded asset is not a private-runtime DIST-1 bundle.")
    target = json.loads((bundle / "target.json").read_text())
    if target.get("architecture") != architecture:
        raise ValueError("Downloaded asset architecture differs from the requested target.")
    return bundle, sha(bundle / "SHA256SUMS"), manifest


def prepare_public(stage, assets, tag, signing_key, prerelease, *, runtimes=None):
    manifest = stage / PUBLIC_MANIFEST
    manifest.write_text(json.dumps({
        "format": 1, "repository": REPOSITORY, "tag": tag,
        "prerelease": prerelease, "assets": assets,
    }, indent=2) + "\n", encoding="utf-8")
    signature = stage / PUBLIC_SIGNATURE
    public_key = subprocess.check_output(
        ["openssl", "pkey", "-in", str(signing_key), "-pubout"], text=True,
    )
    subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(signing_key),
                    "-out", str(signature), str(manifest)], check=True)
    key_file = stage / "cerebro-release-public.pem"
    key_file.write_text(public_key, encoding="ascii")
    verify_public(manifest, signature, key_file)
    # Embed the shared verifier/extractor and pin the public key in a POSIX entry point.
    source = Path(__file__).read_text(encoding="utf-8")
    bootstrap = stage / "install.sh"
    prelude = Path(__file__).with_name("bootstrap_python.sh").read_text()
    cases = []
    for asset in assets:
        arch = asset["architecture"]
        if runtimes is None:
            locked = Path(__file__).parent / "locks" / f"runtime-linux-{arch}.json"
            runtime = json.loads(locked.read_text())
        else:
            runtime = runtimes[arch]
        pattern = "aarch64|arm64" if arch == "aarch64" else arch
        cases.append(f"{pattern}) arch={arch}; asset={shlex.quote(asset['filename'])}; "
                     f"asset_sha={asset['sha256']}; runtime={shlex.quote(runtime['archive'])}; "
                     f"runtime_sha={runtime['sha256']} ;;")
    prelude = prelude.replace("# @RUNTIME_CASES@", "\n        ".join(cases)).replace(
        "@RELEASE_URL@", f"https://github.com/{REPOSITORY}/releases/download/{tag}")
    bootstrap.write_text(
        prelude + '\n"$python" -I -B - "$@" <<\'CEREBRO_BOOTSTRAP_PYTHON\'\n'
        f'PUBLIC_KEY = {public_key!r}\n'
        + source + '\nCEREBRO_BOOTSTRAP_PYTHON\n',
        encoding="utf-8",
    )
    bootstrap.chmod(0o700)


def verify_with_bundled_crypto(manifest, signature, public_key, archive, architecture):
    """Load the verifier wheels from the archive authenticated by the trusted shell prelude."""
    import io
    import zipfile

    needed = {"cryptography", "cffi", "pycparser"}
    target = manifest.parent / "verification-libraries"
    target.mkdir(mode=0o700)
    with tarfile.open(archive, "r:gz") as stream:
        for member in stream:
            path = Path(member.name)
            package = path.name.partition("-")[0]
            if (path.parent != Path(f"cerebro-linux-{architecture}/wheels")
                    or path.suffix != ".whl" or package not in needed):
                continue
            if not member.isfile() or member.size > 64 * 1024**2:
                raise ValueError(f"Invalid bundled signature verification wheel: {path.name}")
            with stream.extractfile(member) as source, zipfile.ZipFile(io.BytesIO(source.read())) as wheel:
                wheel.extractall(target)
            needed.remove(package)
    if needed:
        raise ValueError("The verified archive lacks its signature verification dependencies.")
    sys.path.insert(0, str(target))
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import dsa, ec, padding, rsa

        key = serialization.load_pem_public_key(public_key.read_bytes())
        if isinstance(key, rsa.RSAPublicKey):
            algorithm = (padding.PKCS1v15(), hashes.SHA256())
        elif isinstance(key, ec.EllipticCurvePublicKey):
            algorithm = (ec.ECDSA(hashes.SHA256()),)
        elif isinstance(key, dsa.DSAPublicKey):
            algorithm = (hashes.SHA256(),)
        else:
            raise ValueError("Unsupported release signature key.")
        try:
            key.verify(signature.read_bytes(), manifest.read_bytes(), *algorithm)
        except InvalidSignature:
            raise ValueError("Release manifest signature verification failed.") from None
    finally:
        sys.path.remove(str(target))


def verify_public(manifest, signature, public_key, *, bootstrap_archive=None, architecture=None):
    if manifest.stat().st_size > 16384 or signature.stat().st_size > 8192:
        raise ValueError("Release manifest or signature exceeds its size limit.")
    if bootstrap_archive is not None and not shutil.which("openssl"):
        verify_with_bundled_crypto(manifest, signature, public_key, bootstrap_archive, architecture)
    else:
        result = subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", str(public_key),
             "-signature", str(signature), str(manifest)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if result.returncode:
            raise ValueError("Release manifest signature verification failed.")
    data = json.loads(manifest.read_bytes())
    if (data["format"] != 1 or data["repository"] != REPOSITORY
            or not TAG.fullmatch(data["tag"]) or data["tag"] == "latest"
            or type(data["prerelease"]) is not bool or len(data["assets"]) != 2):
        raise ValueError("Invalid signed release manifest.")
    architectures = set()
    commits = set()
    for asset in data["assets"]:
        architecture, commit = asset["architecture"], asset["source_commit"]
        if (asset["filename"] != asset_name(commit, architecture)
                or not DIGEST.fullmatch(asset["sha256"]) or not DIGEST.fullmatch(asset["bundle_sha256"])):
            raise ValueError("Invalid signed asset metadata.")
        architectures.add(architecture)
        commits.add(commit)
    if architectures != set(ARCHITECTURES) or len(commits) != 1:
        raise ValueError("Signed release must contain both architectures from one commit.")
    return data


def public_install(public_key):
    parser = argparse.ArgumentParser(prog="install.sh", description="Install or upgrade Cerebro.", allow_abbrev=False)
    parser.add_argument("--offline", type=Path, metavar="DIRECTORY", help="Use signed local release assets.")
    parser.add_argument("--version", help="Exact release tag, including pre-releases. Defaults to the latest stable release.")
    parser.add_argument("--prefix", type=Path,
                        help="Absolute path to a dedicated Cerebro installation.")
    parser.add_argument("--verbose", action="store_true", help="Show detailed installation diagnostics.")
    parser.add_argument("--fix-launcher-permissions", action="store_true",
                        help="Allow removal of group write from verified user-owned ~/.local and ~/.local/bin.")
    args = parser.parse_args()
    if args.version is not None and (not TAG.fullmatch(args.version) or args.version == "latest"):
        parser.error("--version requires an exact release tag.")
    if args.prefix is not None and not args.prefix.is_absolute():
        parser.error("--prefix requires an absolute path.")
    machine = platform.machine()
    architecture = "aarch64" if machine == "arm64" else machine
    libc, version = platform.libc_ver()
    libc_version = re.match(r"^(\d+)\.(\d+)", version)
    if (sys.platform != "linux" or sys.maxsize <= 2**32 or architecture not in ARCHITECTURES
            or libc != "glibc" or not libc_version or tuple(map(int, libc_version.groups())) < (2, 34)):
        parser.exit(1, "Cerebro requires 64-bit Linux x86_64 or ARM64 with glibc 2.34 or newer.\n")
    required = ("sha256sum",) if args.offline is not None else ("curl", "sha256sum")
    missing = [tool for tool in required if not shutil.which(tool)]
    if sys.version_info < (3, 11):
        missing.append("Python 3.11 or newer")
    if missing:
        parser.exit(1, "Missing Cerebro installation prerequisites: " + ", ".join(missing) + "\n")

    os.umask(0o077)
    try:
        fd, log_path = tempfile.mkstemp(prefix="cerebro-install-", suffix=".log")
    except OSError as error:
        parser.exit(1, f"Cannot create a private Cerebro installation log: {error}\n")
    with os.fdopen(fd, "w+b", buffering=0) as log:
        try:
            with tempfile.TemporaryDirectory(prefix="cerebro-download-") as temporary:
                install_public_release(Path(temporary), public_key, architecture, args, log)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, tarfile.TarError, KeyboardInterrupt,
                subprocess.SubprocessError) as error:
            message = "Installation interrupted." if isinstance(error, KeyboardInterrupt) else str(error)
            log.write(f"{message}\n".encode(errors="replace"))
            print(f"Cerebro installation failed: {message}\nDiagnostic log: {log_path}", file=sys.stderr)
            if args.verbose:
                log.seek(0)
                shutil.copyfileobj(log, sys.stderr.buffer)
            return 1
        if args.verbose:
            log.seek(0)
            shutil.copyfileobj(log, sys.stderr.buffer)
    Path(log_path).unlink()
    return 0


def install_public_release(stage, public_key, architecture, args, log):
    releases = f"https://github.com/{REPOSITORY}/releases"
    download_path = f"download/{args.version}" if args.version else "latest/download"

    def download(relative, name, size_limit):
        if args.offline is not None:
            source = args.offline / name
            destination = stage / name
            descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, "rb") as incoming:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_size > size_limit:
                    raise ValueError(f"Invalid offline asset: {source}")
                with destination.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
            return destination
        if args.verbose:
            print(f"Downloading {name}", file=sys.stderr)
        destination = stage / name
        result = subprocess.run(
            ["curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
             "--connect-timeout", "15", "--max-time", "600", "--max-filesize", str(size_limit),
             "--output", str(destination), f"{releases}/{relative}/{name}"],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
        )
        if result.returncode:
            raise ValueError(
                f"Could not download {name} (curl exit {result.returncode}). "
                "Check connectivity and release availability."
            )
        return destination

    manifest = download(download_path, PUBLIC_MANIFEST, 16384)
    signature = download(download_path, PUBLIC_SIGNATURE, 8192)
    key_file = stage / "release-public.pem"
    key_file.write_text(public_key, encoding="ascii")
    cached = os.environ.get("CEREBRO_BOOTSTRAP_ARCHIVE")
    release = verify_public(manifest, signature, key_file, bootstrap_archive=cached, architecture=architecture)
    tag = release["tag"]
    if (args.version and tag != args.version) or (args.offline is None and not args.version and release["prerelease"]):
        raise ValueError("Signed release does not match the requested version or stable channel.")
    asset = next(item for item in release["assets"] if item["architecture"] == architecture)
    print(f"Preparing Cerebro {tag} for Linux {architecture}.", flush=True)
    archive = (Path(cached) if cached and Path(cached).name == asset["filename"]
               else download(f"download/{tag}", asset["filename"], 8 * 1024**3))
    if sha(archive) != asset["sha256"]:
        raise ValueError("Release package SHA-256 verification failed.")
    destination = stage / "extracted"
    destination.mkdir()
    bundle, digest, metadata = extract(archive, destination, architecture)
    if digest != asset["bundle_sha256"] or metadata["source_commit"] != asset["source_commit"]:
        raise ValueError("Verified archive does not match the signed bundle metadata.")

    def dispatch(action, *flags):
        prefix_args = ("--prefix", str(args.prefix)) if args.prefix is not None else ()
        environment = os.environ.copy()
        if cached:
            environment["PATH"] = str(Path(sys.executable).parent) + os.pathsep + environment.get("PATH", "")
        result = subprocess.run(
            [str(bundle / "cerebro-install"), action, "--sha256", digest, *prefix_args, *flags],
            cwd=bundle, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log, text=True,
            env=environment,
        )
        if result.returncode:
            log.write(result.stdout.encode())
            raise ValueError(f"DIST-1 {action} failed (exit {result.returncode}).")
        return result.stdout

    action = "install"
    if args.prefix is not None and not args.fix_launcher_permissions and os.path.lexists(args.prefix):
        state = json.loads(dispatch("status"))["result"]
        if state["active"]:
            installed_version = state.get("active_version", state["active"])
            print(f"Installed release: {installed_version}.", flush=True)
            action = "upgrade"
    flags = ("--human", "--verbose") if args.verbose else ("--human",)
    if args.fix_launcher_permissions:
        flags += ("--fix-launcher-permissions",)
    print(dispatch(action, *flags), end="")


def fetch(tag, commit, architecture, expected, output):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", tag):
        raise ValueError("Use an explicit simple GitHub release tag, not latest or a URL.")
    if tag == "latest" or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("An exact release tag and trusted expected archive SHA-256 are required.")
    filename = asset_name(commit, architecture)
    output = canonical_new(output)
    gh = shutil.which("gh")
    if gh is None:
        raise ValueError("GitHub CLI is required for retrieval; install it separately and run gh auth login.")
    # gh owns the token. Never place credentials in argv, output, artifacts or logs.
    environment = {**os.environ, "GH_HOST": "github.com", "GH_PROMPT_DISABLED": "1", "GH_DEBUG": ""}
    for key in ("GH_REPO", "GH_FORCE_TTY"):
        environment.pop(key, None)
    if subprocess.run([gh, "auth", "status", "--hostname", "github.com"], env=environment,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30).returncode:
        raise ValueError("GitHub authentication unavailable; run gh auth login for github.com with repository read access.")
    with tempfile.TemporaryDirectory(prefix=".cerebro-download-", dir=output.parent) as temporary:
        stage = Path(temporary)
        result = subprocess.run([gh, "release", "download", tag, "--repo", REPOSITORY, "--pattern", filename,
                                 "--dir", str(stage)], env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
        if result.returncode:
            raise ValueError("Private release download failed; check tag, asset and repository access. No installation was changed.")
        archive = stage / filename
        if archive.is_symlink() or not archive.is_file() or sha(archive) != expected:
            raise ValueError("Release asset integrity failed; nothing was extracted or installed.")
        extracted = stage / "extracted"
        extracted.mkdir(mode=0o700)
        bundle, digest, manifest = extract(archive, extracted, architecture)
        if manifest.get("source_commit") != commit:
            raise ValueError("Release source commit differs from the requested source.")
        bundle.rename(output)
    return {"bundle": str(output), "sha256": digest, "archive_sha256": expected, "source_commit": commit,
            "installation_changed": False}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    command = commands.add_parser("prepare", allow_abbrev=False)
    command.add_argument("--release-directory", type=Path, required=True)
    command.add_argument("--output", type=Path, required=True)
    command.add_argument("--tag", help="Exact GitHub release tag for a signed public distribution.")
    command.add_argument("--signing-key", type=Path, help="Path to the publisher's private OpenSSL signing key.")
    command.add_argument("--prerelease", action="store_true", help="Sign a release for explicit version selection only.")
    command = commands.add_parser("verify-public", allow_abbrev=False)
    command.add_argument("--manifest", type=Path, required=True)
    command.add_argument("--signature", type=Path, required=True)
    command.add_argument("--public-key", type=Path, required=True)
    command = commands.add_parser("fetch", allow_abbrev=False)
    command.add_argument("--tag", required=True)
    command.add_argument("--commit", required=True)
    command.add_argument("--architecture", choices=ARCHITECTURES, required=True)
    command.add_argument("--sha256", required=True, help="Trusted expected archive SHA-256, obtained independently.")
    command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            result = prepare(args.release_directory.resolve(), args.output, tag=args.tag,
                             signing_key=args.signing_key, prerelease=args.prerelease)
        elif args.action == "verify-public":
            result = verify_public(args.manifest, args.signature, args.public_key)
        else:
            result = fetch(args.tag, args.commit, args.architecture, args.sha256, args.output)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, subprocess.SubprocessError) as exc:
        print(json.dumps({"ok": False, "message": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(public_install(globals()["PUBLIC_KEY"]) if "PUBLIC_KEY" in globals() else main())
