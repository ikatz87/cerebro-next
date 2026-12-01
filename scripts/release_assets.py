#!/usr/bin/env python3
"""Prepare reproducible release archives or retrieve a digest-pinned private asset.

Retrieval never installs or executes downloaded content. This helper uses only
Python's standard library; gh owns authentication and credential storage.
"""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

REPOSITORY = "ikatz87/cerebro-next"
ARCHITECTURES = ("x86_64", "aarch64")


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
    return f"cerebro-next-{commit}-linux-{architecture}.tar.gz"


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


def prepare(release, output):
    # Build-side verification uses the established DIST-1 verifier, never downloaded code.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import multiarch_bundle as builder
    output = canonical_new(output)
    records = json.loads((release / "release.json").read_text())
    if (not isinstance(records, list) or len(records) != 2
            or {r["target"]["architecture"] for r in records} != set(ARCHITECTURES)):
        raise ValueError("Require a complete verified two-platform DIST-1 release.")
    assets = []
    with tempfile.TemporaryDirectory(prefix=".release-assets-", dir=output.parent) as temporary:
        stage = Path(temporary) / "assets"
        stage.mkdir(mode=0o700)
        for record in records:
            arch = record["target"]["architecture"]
            if record["path"] != f"linux-{arch}":
                raise ValueError("Invalid release bundle path.")
            bundle = release / record["path"]
            verified = builder.verify(bundle, record["sha256"])
            if verified["format"] != 4 or verified["source_commit"] != record["source_commit"]:
                raise ValueError("Release provenance differs from the verified bundle.")
            filename = asset_name(verified["source_commit"], arch)
            archive_bundle(bundle, stage / filename, top=f"cerebro-next-linux-{arch}")
            # Recheck after archiving to detect a source modified during packaging.
            builder.verify(bundle, record["sha256"])
            assets.append({"filename": filename, "sha256": sha(stage / filename),
                           "bundle_sha256": record["sha256"], "source_commit": record["source_commit"], "architecture": arch})
        if len({a["source_commit"] for a in assets}) != 1:
            raise ValueError("Architecture assets must have the same source commit.")
        shutil.copyfile(Path(__file__), stage / "cerebro-next-download.py")
        helper_sha = sha(stage / "cerebro-next-download.py")
        (stage / "release-assets.json").write_text(json.dumps({"repository": REPOSITORY, "assets": assets, "download_helper_sha256": helper_sha}, indent=2) + "\n")
        (stage / "SHA256SUMS").write_text("".join(f"{a['sha256']}  {a['filename']}\n" for a in assets) + f"{helper_sha}  cerebro-next-download.py\n")
        stage.rename(output)
    return {"output": str(output), "assets": assets, "published": False}


def extract(archive, destination, architecture):
    top = f"cerebro-next-linux-{architecture}"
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
    command = commands.add_parser("fetch", allow_abbrev=False)
    command.add_argument("--tag", required=True)
    command.add_argument("--commit", required=True)
    command.add_argument("--architecture", choices=ARCHITECTURES, required=True)
    command.add_argument("--sha256", required=True, help="Trusted expected archive SHA-256, obtained independently.")
    command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            result = prepare(args.release_directory.resolve(), args.output)
        else:
            result = fetch(args.tag, args.commit, args.architecture, args.sha256, args.output)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, subprocess.SubprocessError) as exc:
        print(json.dumps({"ok": False, "message": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
