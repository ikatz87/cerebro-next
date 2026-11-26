"""Pull a ready Cerebro bundle over SSH and optionally install an isolated test CLI."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import uuid


DEFAULT_SOURCE = "ilija@100.65.30.51"
DEFAULT_PORT = 2222
DEFAULT_REMOTE_DIR = "/home/ilija/codex/projects/codex-cli/dist"
SOURCE_PATTERN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*")
NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
SHA256 = re.compile(r"[0-9a-f]{64}")
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){2}")
SEAL_ENTRY = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)")
AUTHORITY_DIGESTS = ("wheel_sha256", "requirements_sha256", "checksums_sha256")
MAX_SEAL_SIZE = 4 * 1024 * 1024
AUTHORITATIVE_DISCOVERY = '''import json
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1])
if not root.is_dir() or root.resolve() != root:
    raise SystemExit("The remote bundle directory must be a canonical directory")
authority = root.parent / "scripts/release_candidate.py"
if not authority.is_file() or authority.resolve() != authority:
    raise SystemExit("The authoritative release verifier is missing")
result = subprocess.run([sys.executable, "-I", str(authority), "verify"],
                        capture_output=True, text=True)
if result.returncode:
    raise SystemExit(result.stderr.strip() or "The authoritative candidate failed verification")
fields = result.stdout.strip().split("|")
if len(fields) != 7:
    raise SystemExit("The authoritative release verifier returned invalid metadata")
name, version, _, wheel_digest, requirements_digest, checksums_digest, _ = fields
print(json.dumps({
    "path": str(root / name), "name": name, "engine_version": version,
    "wheel_sha256": wheel_digest, "requirements_sha256": requirements_digest,
    "checksums_sha256": checksums_digest,
}))
'''
REMOTE_DISCOVERY = '''import json
import os
from pathlib import Path
import re
import stat
import sys

def scan_error(error):
    raise error

def safe_tree(path):
    try:
        for root, directories, files in os.walk(path, followlinks=False, onerror=scan_error):
            for name in (*directories, *files):
                mode = (Path(root) / name).lstat().st_mode
                if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                    return False
        return True
    except OSError:
        return False

root = Path(sys.argv[1])
if not root.is_dir() or root.resolve() != root:
    raise SystemExit("The remote bundle directory must be a canonical directory")
ready = []
for candidate in root.iterdir():
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", candidate.name)
            or candidate.is_symlink() or not candidate.is_dir()):
        continue
    metadata = [candidate / name for name in ("install.sh", "install_cli.py", "requirements.txt")]
    wheels = candidate / "wheels"
    if (all(path.is_file() and not path.is_symlink() for path in metadata)
            and wheels.is_dir() and not wheels.is_symlink()
            and any(path.is_file() and not path.is_symlink() for path in wheels.glob("cerebro_engine-*.whl"))
            and safe_tree(candidate)):
        ready.append(candidate)
if not ready:
    raise SystemExit("No complete Cerebro bundles found")
latest = max(ready, key=lambda path: (path.stat().st_mtime_ns, path.name))
print(json.dumps({"path": str(latest), "name": latest.name}))
'''


class PullError(Exception):
    """Transfer or installation could not be completed safely."""


def remote_directory(value: str) -> Path:
    """Use a protocol-independent SCP path with no shell interpretation."""
    path = Path(value)
    if (not path.is_absolute() or str(path) != value or ".." in path.parts
            or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)):
        raise PullError("Remote directory must be an absolute path using only letters, digits, /, ., _, and -.")
    return path


def _discover_bundle(source: str, remote_dir: str, port: int) -> dict:
    if type(port) is not int or not 1 <= port <= 65535:
        raise PullError("SSH port must be an integer between 1 and 65535.")
    if not SOURCE_PATTERN.fullmatch(source):
        raise PullError("Source must have the form user@hostname or user@IPv4, without options or shell characters.")
    root = remote_directory(remote_dir)
    authoritative = remote_dir == DEFAULT_REMOTE_DIR
    discovery = AUTHORITATIVE_DISCOVERY if authoritative else REMOTE_DISCOVERY
    remote_command = shlex.join(["python3", "-I", "-c", discovery, str(root)])
    try:
        result = subprocess.run(
            ["ssh", "-n", "-o", "ConnectTimeout=15", "-p", str(port), source, remote_command],
            capture_output=True, text=True, check=True, timeout=120,
        )
    except subprocess.CalledProcessError as exc:
        detail = ((exc.stderr or "").strip() or "No diagnostic message returned by SSH.")[:2048]
        raise PullError(f"SSH discovery failed for {source} on port {port} (exit {exc.returncode}): {detail}") from exc
    except subprocess.TimeoutExpired as exc:
        raise PullError(f"SSH discovery timed out for {source} on port {port} after {exc.timeout} seconds.") from exc
    if len(result.stdout) > 16384:
        raise PullError("The source returned oversized bundle metadata.")
    try:
        record = json.loads(result.stdout)
    except ValueError as exc:
        raise PullError("The source did not return valid bundle metadata.") from exc
    if not isinstance(record, dict) or not isinstance(record.get("name"), str):
        raise PullError("The source returned invalid bundle metadata.")
    name = record["name"]
    if not NAME_PATTERN.fullmatch(name) or record.get("path") != str(root / name):
        raise PullError("The source returned a bundle outside the selected directory or an unsafe bundle name.")
    if authoritative:
        version = record.get("engine_version")
        if (name == "history" or not isinstance(version, str) or not VERSION.fullmatch(version)
                or any(not isinstance(record.get(key), str) or not SHA256.fullmatch(record[key])
                       for key in AUTHORITY_DIGESTS)):
            raise PullError("The source returned invalid authoritative candidate metadata.")
    return record


def discover_bundle(source: str, remote_dir: str, port: int = DEFAULT_PORT) -> tuple[str, str]:
    record = _discover_bundle(source, remote_dir, port)
    return record["path"], record["name"]


def _validate_directory(path: Path) -> None:
    info = path.lstat()
    root_sticky = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.getuid())
            or info.st_mode & 0o022 and not root_sticky):
        raise PullError(f"Unsafe download directory ownership or permissions: {path}")


def _prepare_download_directory(path: Path) -> None:
    if not path.is_absolute() or ".." in path.parts:
        raise PullError("The download directory must be an absolute path without traversal.")
    components = tuple(reversed((path, *path.parents)))
    # Validate every existing ancestor before making any directories.
    for component in components:
        try:
            _validate_directory(component)
        except FileNotFoundError:
            pass
    for component in components:
        try:
            component.mkdir(mode=0o700)
        except FileExistsError:
            pass
        _validate_directory(component)
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise PullError("The download directory must be owned by you and not writable by other users.")


def _walk_error(error: OSError) -> None:
    raise error


def validate_bundle(bundle: Path) -> None:
    if bundle.is_symlink() or not bundle.is_dir():
        raise PullError("The transfer did not produce a bundle directory.")
    for root, directories, files in os.walk(bundle, followlinks=False, onerror=_walk_error):
        for name in (*directories, *files):
            info = (Path(root) / name).lstat()
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise PullError("Downloaded bundles must contain only regular files and directories, without links.")
    if not all((bundle / name).is_file() for name in ("install.sh", "install_cli.py", "requirements.txt")):
        raise PullError("The downloaded bundle is missing installer files or requirements.txt.")
    wheels = bundle / "wheels"
    if not wheels.is_dir() or not any(path.is_file() for path in wheels.glob("cerebro_engine-*.whl")):
        raise PullError("The downloaded bundle is missing application wheels.")


def _verify_authoritative_download(bundle: Path, record: dict) -> None:
    manifest = bundle / "SHA256SUMS"
    if not manifest.is_file():
        raise PullError("The authoritative download is missing SHA256SUMS.")
    with manifest.open("rb") as stream:
        content = stream.read(MAX_SEAL_SIZE + 1)
    if (len(content) > MAX_SEAL_SIZE or not content.endswith(b"\n")
            or hashlib.sha256(content).hexdigest() != record["checksums_sha256"]):
        raise PullError("The downloaded SHA256SUMS differs from the authoritative candidate.")
    checksums = {}
    for line in content.decode("ascii", errors="replace").splitlines():
        match = SEAL_ENTRY.fullmatch(line)
        if match is None:
            raise PullError("The authoritative checksum manifest contains a malformed entry.")
        digest, relative = match.groups()
        if (relative == manifest.name or relative in checksums
                or any(part in (".", "..") for part in relative.split("/"))):
            raise PullError("The authoritative checksum manifest contains an invalid path.")
        checksums[relative] = digest
    wheel = f"wheels/cerebro_engine-{record['engine_version']}-py3-none-any.whl"
    if (checksums.get(wheel) != record["wheel_sha256"]
            or checksums.get("requirements.txt") != record["requirements_sha256"]):
        raise PullError("The downloaded wheel or requirements does not match the authoritative candidate.")
    files = {
        path.relative_to(bundle).as_posix()
        for path in bundle.rglob("*") if path.is_file() and path != manifest
    }
    if files != checksums.keys():
        raise PullError("The authoritative download contains missing or unexpected files.")
    for relative, digest in checksums.items():
        with (bundle / relative).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != digest:
            raise PullError(f"The downloaded file failed checksum verification: {relative}.")


def download_bundle(source: str, remote_dir: str, download_dir: Path, port: int = DEFAULT_PORT) -> Path:
    record = _discover_bundle(source, remote_dir, port)
    _prepare_download_directory(download_dir)
    with tempfile.TemporaryDirectory(prefix=".cerebro-pull-", dir=download_dir) as temporary:
        downloaded = Path(temporary) / "bundle"
        subprocess.run(
            ["scp", "-o", "ConnectTimeout=15", "-P", str(port), "-r", f"{source}:{record['path']}", str(downloaded)],
            check=True, timeout=600,
        )
        validate_bundle(downloaded)
        if remote_dir == DEFAULT_REMOTE_DIR:
            _verify_authoritative_download(downloaded, record)
        downloaded.chmod(0o700)
        # The random suffix preserves every prior transfer, including the same release.
        destination = download_dir / f"{record['name']}-{uuid.uuid4().hex[:12]}"
        if destination.exists() or destination.is_symlink():
            raise PullError(f"The download destination already exists: {destination}")
        os.rename(downloaded, destination)
    return destination


def installation_command(bundle: Path, home: Path) -> list[str]:
    prefix = home / ".local/share/cerebro-tests" / bundle.name
    bin_dir = home / ".local/bin/cerebro-tests" / bundle.name
    return ["bash", str(bundle / "install.sh"), "--prefix", str(prefix), "--bin-dir", str(bin_dir)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=DEFAULT_SOURCE, help="Trusted development computer SSH address: user@hostname or user@IPv4.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="SSH/SCP port (default: 2222).")
    parser.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR,
                        help="Remote bundle directory (by default, the authoritative development release).")
    parser.add_argument("--download-dir", type=Path, default=Path.cwd() / "cerebro-bundles", help="Local directory for new bundle copies.")
    args = parser.parse_args(argv)
    try:
        if sys.platform != "linux" or os.getuid() != os.geteuid() or os.geteuid() == 0:
            raise PullError("Run this helper on Linux as an ordinary user, without sudo.")
        bundle = download_bundle(args.source, args.remote_dir, args.download_dir.absolute(), args.port)
        command = installation_command(bundle, Path.home())
        print(f"Bundle downloaded: {bundle}")
        print(f"Manual installation: {shlex.join(command)}")
        print("This creates a separate test CLI and preserves existing installations and workspace data.")
        try:
            answer = input("Do you want to install? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print("Installation skipped. The bundle remains available for manual installation.")
            return 0
        subprocess.run(command, check=True)
        launcher = Path(command[-1]) / "cerebro"
        print(f"Test CLI installed: {launcher}")
        print(f"Test command: {shlex.join([str(launcher), '--help'])}")
        return 0
    except KeyboardInterrupt:
        print("Bundle preparation interrupted; no further installation steps will run.", file=sys.stderr)
        return 130
    except (PullError, OSError, subprocess.SubprocessError) as exc:
        print(f"Bundle preparation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
