"""Stage, verify and publish a Cerebro bundle on a Linux VM."""

import argparse
from contextlib import contextmanager
import ctypes
import fcntl
import hashlib
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import mkdtemp
from uuid import uuid4


_CHECKSUMS = "SHA256SUMS"
_STAGE = re.compile(r"\.cerebro-incoming-[0-9a-f]{32}")
_CHECKSUM_ENTRY = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*)")
_AT_FDCWD = -100
_RENAME_NOREPLACE = 1
_RENAME_EXCHANGE = 2


def _owned_directory(path: Path, *, protect: bool = False) -> None:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError(f"Unsafe VM bundle directory: {path}")
    if info.st_mode & 0o022:
        if not protect:
            raise ValueError(f"Unsafe VM bundle directory: {path}")
        path.chmod(stat.S_IMODE(info.st_mode) & ~0o022)


def _current_exists(destination: Path) -> bool:
    try:
        _owned_directory(destination)
    except FileNotFoundError:
        return False
    return True


def _ancestor_stat(path: Path):
    return path.lstat()


def _validate_next_ancestors(destination: Path) -> None:
    for ancestor in reversed(destination.parents):
        try:
            info = _ancestor_stat(ancestor)
        except FileNotFoundError:
            continue
        sticky_system = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in {0, os.getuid()}
                or (info.st_mode & 0o022 and not sticky_system)):
            raise ValueError(f"Unsafe Next VM bundle ancestor: {ancestor}")


def _validate_destination(destination: Path, *, create: bool = False, next_delivery: bool = False) -> None:
    parent = destination.parent
    if (not destination.is_absolute() or destination.name not in {"bundle_for_testing", "agent_skill_for_testing"}
            or parent.resolve() != parent):
        raise ValueError("Invalid fixed VM bundle path.")
    if next_delivery:
        _validate_next_ancestors(destination)
    if create:
        parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    _owned_directory(parent)


def stage(destination: Path, *, next_delivery: bool = False) -> Path:
    _validate_destination(destination, create=True, next_delivery=next_delivery)
    parent = destination.parent
    _current_exists(destination)
    incoming = parent / f".cerebro-incoming-{uuid4().hex}"
    incoming.mkdir(mode=0o700)
    return incoming


@contextmanager
def _staged_file(path: Path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise ValueError(f"Unsafe VM bundle file: {path}")
        if info.st_mode & 0o022:
            os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode) & ~0o022)
        yield stream


def _sha256(path: Path) -> str:
    with _staged_file(path) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _fail_walk(error: OSError) -> None:
    raise error


def _verify_bundle(incoming: Path, expected_digest: str) -> None:
    inventory = incoming / _CHECKSUMS
    with _staged_file(inventory) as stream:
        content = stream.read(4 * 1024 * 1024 + 1)
    if len(content) > 4 * 1024 * 1024 or not content.endswith(b"\n"):
        raise ValueError("Invalid VM checksum manifest.")
    if hashlib.sha256(content).hexdigest() != expected_digest:
        raise ValueError("VM checksum manifest differs from the authoritative release.")
    checksums = {}
    for line in content.decode("ascii").splitlines():
        entry = _CHECKSUM_ENTRY.fullmatch(line)
        if entry is None:
            raise ValueError("Invalid entry in the VM checksum manifest.")
        digest, name = entry.groups()
        if (name in checksums or name == _CHECKSUMS
                or any(part in (".", "..") for part in name.split("/"))):
            raise ValueError("Invalid path in the VM checksum manifest.")
        checksums[name] = digest

    files = set()
    for folder, directories, names in os.walk(incoming, onerror=_fail_walk):
        path = Path(folder)
        for name in directories:
            _owned_directory(path / name, protect=True)
        for name in names:
            file = path / name
            relative = file.relative_to(incoming).as_posix()
            if relative == _CHECKSUMS:
                continue
            if checksums.get(relative) != _sha256(file):
                raise ValueError(f"Unexpected or corrupted VM bundle file: {relative}")
            files.add(relative)
    if files != checksums.keys():
        raise ValueError("VM bundle is missing files listed in the checksum manifest.")
    # Direct execution must work even when SCP omitted source permission bits.
    for script in ("install.sh", "uninstall.sh", "cerebro-next-install"):
        if script in files:
            (incoming / script).chmod(0o700)


def _rename(source: Path, destination: Path, flags: int) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        renameat2 = libc.renameat2
    except AttributeError as exc:
        raise ValueError("Linux atomic directory publication is unavailable.") from exc
    renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    renameat2.restype = ctypes.c_int
    if renameat2(_AT_FDCWD, os.fsencode(source), _AT_FDCWD, os.fsencode(destination), flags):
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno), f"{source} -> {destination}")


def publish(destination: Path, incoming: Path, expected_digest: str, *, next_delivery: bool = False) -> Path | None:
    _validate_destination(destination, next_delivery=next_delivery)
    parent = destination.parent
    if incoming.parent != parent or not _STAGE.fullmatch(incoming.name):
        raise ValueError("Invalid VM staging path.")
    _owned_directory(incoming, protect=True)
    incoming.chmod(0o700)
    _verify_bundle(incoming, expected_digest)
    if next_delivery:
        # The digest arrives over SSH independently of the copied bundle files.
        fd = os.open(incoming / ".next-transfer-sha256", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as receipt:
            receipt.write(f"{expected_digest}  {_CHECKSUMS}\n")

    # Hold the lock only while inspecting and exchanging the active directory.
    # Each transfer has a private staging path and can copy independently.
    fd = os.open(parent / ".cerebro-bundle.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077):
            raise ValueError("Unsafe VM bundle lock.")
        fcntl.flock(fd, fcntl.LOCK_EX)
        if not _current_exists(destination):
            _rename(incoming, destination, _RENAME_NOREPLACE)
            return None

        history = parent / f"{destination.name}_history"
        history.mkdir(mode=0o700, exist_ok=True)
        _owned_directory(history)
        slot = Path(mkdtemp(prefix="previous-", dir=history))
        archive = slot / destination.name
        incoming.rename(archive)
        try:
            # The previous active directory moves straight to its unique
            # rollback path at the same instant the new one becomes active.
            _rename(archive, destination, _RENAME_EXCHANGE)
        except OSError:
            archive.rename(incoming)
            slot.rmdir()
            raise
        return archive
    finally:
        os.close(fd)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    staging = actions.add_parser("stage")
    staging.add_argument("destination", type=Path)
    staging.add_argument("--next", action="store_true", dest="next_delivery")
    replace = actions.add_parser("publish")
    replace.add_argument("destination", type=Path)
    replace.add_argument("incoming", type=Path)
    replace.add_argument("checksum_manifest_sha256")
    replace.add_argument("--next", action="store_true", dest="next_delivery")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "stage":
            print(stage(args.destination, next_delivery=args.next_delivery))
        else:
            archive = publish(args.destination, args.incoming, args.checksum_manifest_sha256,
                              next_delivery=args.next_delivery)
            print(f"VM bundle ready at {args.destination}")
            if archive is not None:
                print(f"Previous VM bundle archived at {archive}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"VM bundle publication failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
