"""Offline backup and restore for a registered, path-bound Cerebro workspace."""

import argparse
from contextlib import ExitStack, closing, contextmanager
import ctypes
import fcntl
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import sys
import tarfile
import tempfile
from uuid import UUID

from cerebro.core import modules, profiles
from cerebro.core.graph import migrations as graph_migrations, storage as graph
from cerebro.module_sdk import ModuleError
from cerebro.modules import contacts
from cerebro.modules.bills.integrity import inspect_finances
from cerebro.modules.bills import migrations as bills_migrations, storage as bills
from cerebro.modules.learning import migrations as learning_migrations, storage as learning


ARCHIVE = "workspace.tar"
CHECKSUM = "SHA256SUMS"
ARCHIVE_ROOT = "workspace"
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
CAPTURE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOATIME


class RecoveryError(Exception):
    """The requested operation could not safely complete."""


def _absolute(path, *, missing=False):
    candidate = path.absolute()
    try:
        resolved = candidate.resolve(strict=not missing)
    except (ValueError, RuntimeError) as exc:
        raise RecoveryError("Use absolute canonical paths without symbolic links.") from exc
    if any(char in str(candidate) for char in "\0\r\n") or resolved != candidate:
        raise RecoveryError("Use absolute canonical paths without symbolic links.")
    return candidate


@contextmanager
def _open_dir(path, *, noatime=False, **kwargs):
    fd = os.open(path, DIRECTORY | (os.O_NOATIME if noatime else 0), **kwargs)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _lock_workspace(path):
    with _open_dir(path, noatime=True) as fd:
        profiles._check_directory(os.fstat(fd), private=False)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RecoveryError("Workspace is busy. Stop all workspace processes before retrying.") from exc
        yield fd


def _sync_dir(path):
    with _open_dir(path) as fd:
        os.fsync(fd)


@contextmanager
def _destination_parent(path):
    # Pin the owner-controlled parent so an ancestor move cannot redirect writes.
    with _open_dir(path) as fd:
        profiles._check_directory(os.fstat(fd), private=False)
        _check_locked_path(path, fd)
        yield Path(f"/proc/self/fd/{fd}"), fd


def _check_locked_path(path, fd):
    current = path.stat(follow_symlinks=False)
    if not os.path.samestat(current, os.fstat(fd)) or path.resolve(strict=True) != path:
        raise RecoveryError("The workspace path changed while its original directory was locked.")


def _rename_new(source, destination):
    # Linux RENAME_NOREPLACE rejects even a competing empty directory.
    _rename(source, destination, 1)


def _rename(source, destination, flags):
    try:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as exc:
        raise RecoveryError("This system does not support safe, non-overwriting directory renames.") from exc
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(source), -100, os.fsencode(destination), flags):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))


def _mount_id(fd):
    with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as stream:
        for line in stream:
            if line.startswith("mnt_id:"):
                return line.split()[1]
    raise RecoveryError("Cannot verify the workspace mount boundary.")


def _check_external_destination(source_fd, destination, mount_id):
    """Check physical containment before staging on a different mount."""
    if os.path.samestat(os.fstat(source_fd), destination):
        raise RecoveryError("The backup destination aliases a directory inside the source workspace.")
    if _mount_id(source_fd) != mount_id:
        raise RecoveryError("The source workspace crosses a mount boundary.")
    for name in os.listdir(source_fd):
        if stat.S_ISDIR(os.stat(name, dir_fd=source_fd, follow_symlinks=False).st_mode):
            with _open_dir(name, noatime=True, dir_fd=source_fd) as child:
                _check_external_destination(child, destination, mount_id)


def _capture(archive, fd, name, mount_id, *, transform=None):
    info = os.fstat(fd)
    if (info.st_uid != os.getuid() or _mount_id(fd) != mount_id or info.st_mode & 0o7000
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise RecoveryError(f"Unsupported workspace entry: {name}")
    item = tarfile.TarInfo(name)
    item.mode = stat.S_IMODE(info.st_mode)
    item.mtime = int(info.st_mtime)
    if stat.S_ISDIR(info.st_mode):
        item.type = tarfile.DIRTYPE
        archive.addfile(item)
        for child in sorted(os.listdir(fd)):
            child_info = os.stat(child, dir_fd=fd, follow_symlinks=False)
            if not (stat.S_ISDIR(child_info.st_mode) or stat.S_ISREG(child_info.st_mode)):
                raise RecoveryError(f"Unsupported workspace entry: {name}/{child}")
            child_fd = os.open(child, CAPTURE_FLAGS, dir_fd=fd)
            try:
                _capture(archive, child_fd, f"{name}/{child}", mount_id, transform=transform)
            finally:
                os.close(child_fd)
    else:
        item.size = info.st_size
        with os.fdopen(os.dup(fd), "rb") as source:
            if transform is None:
                archive.addfile(item, source)
            else:
                transform(archive, item, source)
    after = os.fstat(fd)
    if (after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (info.st_size, info.st_mtime_ns, info.st_ctime_ns):
        raise RecoveryError(f"Workspace changed during capture: {name}")


def _extract(stream, stage):
    directories = []
    with tarfile.open(fileobj=stream, mode="r:") as archive:
        archive.errorlevel = 2
        for member in archive:
            parts = member.name.split("/")
            if (parts[0] != ARCHIVE_ROOT or any(part in ("", ".", "..") or "\0" in part for part in parts)
                    or member.type not in (tarfile.REGTYPE, tarfile.DIRTYPE)
                    or member.linkname or member.sparse is not None or member.mode & ~0o777
                    or member.size < 0 or (member.isdir() and member.size)):
                raise RecoveryError(f"Unsafe or unsupported archive entry: {member.name!r}")
            target = stage.joinpath(*parts)
            if member.isdir():
                target.mkdir(mode=0o700)
                directories.append((target, member.mode, member.mtime))
            elif len(parts) > 1:
                with archive.extractfile(member) as source, target.open("xb") as destination:
                    shutil.copyfileobj(source, destination, length=1024 * 1024)
                    destination.flush()
                    os.fchmod(destination.fileno(), member.mode)
                    os.utime(destination.fileno(), (member.mtime, member.mtime))
                    os.fsync(destination.fileno())
            else:
                raise RecoveryError("Archive root must be a directory.")
        stream.seek(archive.offset)
        trailer_bytes = 0
        while chunk := stream.read(1024 * 1024):
            if chunk.strip(b"\0"):
                raise RecoveryError("Unexpected data after archive entries.")
            trailer_bytes += len(chunk)
        if trailer_bytes < 2 * tarfile.BLOCKSIZE:
            raise RecoveryError("Archive has an incomplete trailer.")
    for path, mode, mtime in reversed(directories):
        with _open_dir(path) as fd:
            os.fchmod(fd, mode)
            os.utime(fd, (mtime, mtime))
            os.fsync(fd)
    return stage / ARCHIVE_ROOT


@contextmanager
def _backup_file(directory_fd, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        profiles._check_file(os.fstat(stream.fileno()))
        yield stream


def _stage_backup(backup_dir, stage):
    with _open_dir(backup_dir) as fd:
        profiles._check_directory(os.fstat(fd), private=True)
        with _backup_file(fd, CHECKSUM) as checksum, _backup_file(fd, ARCHIVE) as stream:
            entry = checksum.read(256)
            match = re.fullmatch(rb"([0-9a-f]{64})  workspace\.tar\n", entry)
            digest = file_digest(stream, "sha256").hexdigest()
            if not match or match.group(1).decode("ascii") != digest:
                raise RecoveryError("Backup SHA-256 checksum does not match.")
            stream.seek(0)
            workspace = _extract(stream, stage)
            stream.seek(0)
            if file_digest(stream, "sha256").hexdigest() != digest:
                raise RecoveryError("Backup changed during restore validation.")
            return workspace, digest


def _registration(path, canonical):
    with _open_dir(path / ".cerebro") as fd:
        profiles._check_directory(os.fstat(fd), private=True)
        return profiles._read_registration(fd, canonical, noatime=True)


def _reject_unbound_record_storage(private_fd):
    """Refuse the reserved layout until Recovery can establish its provenance."""
    from cerebro.application.definitions.record_inventory import _DATABASES

    try:
        os.stat(_DATABASES, dir_fd=private_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise RecoveryError("Declarative record storage requires trusted Recovery inventory support.")


def _check_skills_path(root, relative):
    """Validate the stored relative location entirely inside the staged copy."""
    for part in reversed((relative, *relative.parents)):
        path = root / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            break
        if not stat.S_ISDIR(info.st_mode):
            raise RecoveryError("Skills path components must be directories without symbolic links.")
        if path != root and (path / ".cerebro").exists():
            raise RecoveryError("Skills directory must not enter another registered workspace.")
        nearest = info
    profiles._check_directory(nearest, private=False)


def _validate_receipts(private, canonical, registration):
    installed = set()
    with _open_dir(private) as private_fd, modules._child(private_fd, "modules", missing=True) as modules_fd:
        if modules_fd is None:
            return installed
        for name in ("bills", "contacts", "learning"):
            disabled = modules._marker(modules_fd, name, canonical, registration)
            with modules._child(modules_fd, name, missing=True) as module_fd:
                if module_fd is None:
                    continue
                record = modules._read_file(module_fd, "module.json", missing=True)
                if record is None:
                    continue
                data = json.loads(record[0])
                if not isinstance(data, dict) or not isinstance(data.get("skills_dir"), str):
                    raise RecoveryError(f"Invalid module receipt: {name}")
                skills = Path(data["skills_dir"])
                if (not skills.is_relative_to(canonical) or skills == canonical or ".." in skills.parts
                        or any(char in str(skills) for char in "\0\r\n")):
                    raise RecoveryError(f"Module receipt references an unsupported skills directory: {name}")
                _check_skills_path(private.parent, skills.relative_to(canonical))
                descriptor = modules._descriptor(name)
                receipt, _ = modules._receipt(module_fd, descriptor, canonical, registration, skills)
                if receipt["state"] == "installed" and not disabled:
                    if modules._check_content(module_fd, descriptor["module_path"], receipt["module_hash"]) is None:
                        raise RecoveryError(f"Installed module code is missing: {name}")
                    installed.add(name)
    return installed


def _check_contacts(db, canonical):
    record = db.execute("SELECT schema_version FROM profile").fetchone()
    schemas = {
        1: contacts.LEGACY_SCHEMA, 2: contacts.SCHEMA_V2, 3: contacts.SCHEMA_V3, 4: contacts.SCHEMA_V4,
        5: contacts.SCHEMA_V5, 6: contacts.SCHEMA_V6, 7: contacts.SCHEMA_V7, 8: contacts.SCHEMA_V8,
        9: contacts.SCHEMA_V9, contacts.SCHEMA_VERSION: contacts.SCHEMA,
    }
    if record is None or record[0] not in schemas:
        raise RecoveryError("Contacts uses an unsupported schema.")
    version = record[0]
    contacts._validate_profile(db, canonical, schemas[version], version)


def _check_database(path, name, canonical, registration, *, deactivating_payment=None):
    with path.open("rb") as stream:
        profiles._check_file(os.fstat(stream.fileno()))
        header = stream.read(100)
    if not header.startswith(b"SQLite format 3\x00") or header[18:20] != b"\x01\x01":
        raise RecoveryError(f"Expected a clean SQLite DELETE-journal database: {name}")
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if name == "bills":
            version = bills_migrations.validate_schema(db)
            bills._metadata(db, canonical, registration)
            if version == bills_migrations.SCHEMA_VERSION:
                if issues := inspect_finances(db, deactivating_payment=deactivating_payment):
                    raise RecoveryError(f"Bills integrity check failed: {issues[0]['code']}")
            else:
                bills_migrations.check_integrity(db, version)
            return
        if ([row[0] for row in db.execute("PRAGMA integrity_check")] != ["ok"]
                or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
            raise RecoveryError(f"SQLite integrity check failed: {name}")
        if name == "contacts":
            _check_contacts(db, canonical)
        elif name == "graph":
            graph_migrations.validate_history(db)
            graph._validate_schema(db)
            graph._metadata(db, canonical, registration)
        else:
            learning_migrations.validate_history(db)
            learning._validate_schema(db)
            learning._metadata(db, canonical, registration)


def _validate_workspace(path, canonical):
    with _open_dir(path) as fd:
        profiles._check_directory(os.fstat(fd), private=False)
    registration = _registration(path, canonical)
    private = path / ".cerebro"
    with _open_dir(private) as private_fd:
        _reject_unbound_record_storage(private_fd)
    installed = _validate_receipts(private, canonical, registration)
    databases = {
        "graph": private / "graph.sqlite3",
        **{name: private / name / f"{name}.sqlite3" for name in ("bills", "contacts", "learning")},
    }
    legacy = private / "contacts.sqlite3"
    for db_path in (*databases.values(), legacy):
        if any(db_path.with_name(db_path.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
            raise RecoveryError(f"SQLite sidecar remains for {db_path.name}. Resolve it before backing up or restoring.")
    if "contacts" in installed or "learning" in installed:
        installed.add("graph")
    if legacy.exists():
        if databases["contacts"].exists() or "contacts" in installed:
            raise RecoveryError("Conflicting or incomplete legacy Contacts layout.")
        databases["contacts"] = legacy
    for name, db_path in databases.items():
        if db_path.exists():
            for parent in db_path.parents:
                if parent == private:
                    break
                with _open_dir(parent) as fd:
                    profiles._check_directory(os.fstat(fd), private=True)
            _check_database(db_path, name, canonical, registration)
        elif name in installed:
            raise RecoveryError(f"Installed database is missing: {name}")
    if any((private / name).exists() or (private / "modules" / name).exists() for name in ("companies", "places")):
        from cerebro.recovery_validation import validate_snapshot
        directory = validate_snapshot(path, canonical)
        registration["directory_recovery"] = {"state": directory["state"], "issues": directory["issues"]}
    return registration


def _require_offline(offline):
    if not offline:
        raise RecoveryError("Confirm all workspace processes are stopped by passing --offline.")
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise RecoveryError("Run as the ordinary workspace owner without sudo.")


def backup(workspace, output, *, offline=False):
    _require_offline(offline)
    root = profiles.resolve_workspace(workspace)
    output = _absolute(output, missing=True)
    if output.is_relative_to(root) or output.exists():
        raise RecoveryError("Choose a new backup directory outside the source workspace.")
    with _lock_workspace(root) as workspace_fd, _destination_parent(output.parent) as (parent, parent_fd):
        mount_id = _mount_id(workspace_fd)
        if _mount_id(parent_fd) != mount_id:
            _check_external_destination(workspace_fd, os.fstat(parent_fd), mount_id)
        with _open_dir(".cerebro", noatime=True, dir_fd=workspace_fd) as private_fd:
            profiles._check_directory(os.fstat(private_fd), private=True)
            if _mount_id(private_fd) != mount_id:
                raise RecoveryError("Workspace private storage crosses a mount boundary.")
            profiles._read_registration(private_fd, root, noatime=True)
            _reject_unbound_record_storage(private_fd)
        with tempfile.TemporaryDirectory(prefix=".cerebro-backup-", dir=parent) as temporary:
            stage = Path(temporary)
            package = stage / "backup"
            package.mkdir(mode=0o700)
            with (package / ARCHIVE).open("xb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                with tarfile.open(fileobj=stream, mode="w:") as archive:
                    _capture(archive, workspace_fd, ARCHIVE_ROOT, mount_id)
                stream.flush()
                os.fsync(stream.fileno())
            with (package / ARCHIVE).open("rb") as stream:
                digest = file_digest(stream, "sha256").hexdigest()
            with (package / CHECKSUM).open("x", encoding="ascii") as checksum:
                os.fchmod(checksum.fileno(), 0o600)
                checksum.write(f"{digest}  {ARCHIVE}\n")
                checksum.flush()
                os.fsync(checksum.fileno())
            staged_workspace, _ = _stage_backup(package, stage)
            registration = _validate_workspace(staged_workspace, root)
            _check_locked_path(root, workspace_fd)
            _sync_dir(package)
            _sync_dir(stage)
            _check_locked_path(output.parent, parent_fd)
            _rename_new(package, parent / output.name)
            os.fsync(parent_fd)
            _check_locked_path(output.parent, parent_fd)
    result = {"status": "success", "backup": str(output), "workspace": str(root), "sha256": digest}
    if "directory_recovery" in registration:
        result["directory_recovery"] = registration["directory_recovery"]
    return result


def restore(workspace, backup_dir, *, offline=False, replace=False, expected_identity=None):
    _require_offline(offline)
    root = _absolute(workspace, missing=True)
    if root == root.parent:
        raise RecoveryError("Choose the original canonical workspace directory.")
    source = _absolute(backup_dir)
    if source.is_relative_to(root):
        raise RecoveryError("Keep the backup outside the workspace being restored.")
    return _restore(root, source, replace=replace, expected_identity=expected_identity)


def _restore(root, source, *, replace, generation=None, expected_identity=None):
    with ExitStack() as locks:
        parent, parent_fd = locks.enter_context(_destination_parent(root.parent))
        target = parent / root.name
        existing = target.exists()
        if existing:
            if not replace:
                raise RecoveryError("Replacement requires explicit --replace authorization.")
            profiles.resolve_workspace(root)
            original_fd = locks.enter_context(_lock_workspace(target))
            _check_locked_path(root, original_fd)
            previous = _registration(target, root)
            with _open_dir(".cerebro", dir_fd=original_fd) as private_fd:
                _reject_unbound_record_storage(private_fd)
        temporary = tempfile.TemporaryDirectory(prefix=".cerebro-restore-", dir=parent, delete=False)
        stage = Path(temporary.name)
        original = stage / "original"
        recovery_path = root.parent / stage.name / original.name
        try:
            staged_workspace, digest = _stage_backup(source, stage)
            if generation is None:
                registration = _validate_workspace(staged_workspace, root)
            else:
                from cerebro.recovery_validation import validate_snapshot

                registration = {"profile_id": validate_snapshot(staged_workspace, root)["workspace_id"]}
                if (digest != generation["archive_sha256"]
                        or str(UUID(registration["profile_id"])) != generation["workspace_id"]):
                    raise RecoveryError("Restored archive does not match the selected generation.")
            if expected_identity and UUID(expected_identity) != UUID(registration["profile_id"]):
                raise RecoveryError("Backup and registered workspace have different profile identities.")
            if existing and previous["profile_id"] != registration["profile_id"]:
                raise RecoveryError("Backup and existing workspace have different profile identities.")
            staged_fd = locks.enter_context(_lock_workspace(staged_workspace))
            if existing and generation is not None:
                _rename_new(staged_workspace, original)
            _sync_dir(stage)
            os.fsync(parent_fd)
            _check_locked_path(root.parent, parent_fd)
            if existing:
                _check_locked_path(root, original_fd)
                if generation is not None:
                    # RENAME_EXCHANGE leaves both trees named even if killed
                    # immediately after the syscall.
                    _rename(original, target, 2)
                else:
                    _rename_new(target, original)
                    _sync_dir(stage)
                    os.fsync(parent_fd)
            if not existing or generation is None:
                _rename_new(staged_workspace, target)
            os.fsync(parent_fd)
            _sync_dir(stage)
            if generation is None:
                _validate_workspace(target, root)
            _check_locked_path(root, staged_fd)
        except BaseException:
            if original.exists() and (generation is None or os.path.samestat(original.stat(), os.fstat(original_fd))):
                print(f"Preserved original workspace: {original.resolve()}", file=sys.stderr)
            raise
        finally:
            if not original.exists():
                temporary.cleanup()
    result = {"status": "success", "workspace": str(root), "sha256": digest,
              "profile_id": registration["profile_id"], "original": str(recovery_path) if existing else None}
    if "directory_recovery" in registration:
        result["directory_recovery"] = registration["directory_recovery"]
    return result


def main(arguments=None, *, managed_workspace=None, expected_identity=None):
    prog = "cerebro workspace" if managed_workspace is not None else None
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    for operation in ("backup", "restore"):
        command = commands.add_parser(operation)
        if managed_workspace is None:
            command.add_argument("--workspace", type=Path, required=True, help="Original canonical workspace path.")
        else:
            command.set_defaults(workspace=managed_workspace)
        command.add_argument("--offline", action="store_true", help="Confirm that all workspace processes are stopped.")
        if operation == "backup":
            command.add_argument("--output", type=Path, required=True, help="New directory outside the workspace.")
        else:
            command.add_argument("--backup", type=Path, required=True, help="Private backup directory.")
            command.add_argument("--replace", action="store_true", help="Authorize replacement of an existing workspace.")
    args = parser.parse_args(arguments)
    try:
        if args.operation == "backup":
            result = backup(args.workspace, args.output, offline=args.offline)
        else:
            result = restore(args.workspace, args.backup, offline=args.offline, replace=args.replace,
                             expected_identity=expected_identity)
    except KeyboardInterrupt:
        parser.exit(1, "Workspace recovery operation interrupted. See the recovery procedure.\n")
    except (RecoveryError, OSError, ValueError, OverflowError, RecursionError, tarfile.TarError,
            sqlite3.Error, ModuleError, profiles.ProfileError) as exc:
        parser.exit(1, f"Workspace recovery operation failed: {exc}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
