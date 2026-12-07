"""Verify and install an offline Cerebro Next development candidate."""

import argparse
from contextlib import contextmanager
import errno
import fcntl
import hashlib
import json
import os
import platform
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4


CHANNEL = "cerebro-next-development"
DISTRIBUTION = "cerebro-next"
INSTALLATION = "next-installation.json"
WORKSPACE_INITIALIZATION = "workspace-initialization.json"
CHECKSUMS = "SHA256SUMS"
TRANSFER_RECEIPT = ".next-transfer-sha256"
TEST_BUNDLE = Path("/home/ilija/profiles/ilija/cerebro_next/bundle_for_testing")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_CANDIDATE = re.compile(r"ng-[0-9a-f]{40}")
_VERSION = re.compile(r"[0-9][A-Za-z0-9_.+!]*")
_ENTRY = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*)")
_REQUIREMENT = re.compile(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!]+) --hash=sha256:([0-9a-f]{64})")
_MANIFEST_KEYS = {
    "format", "channel", "candidate", "source_commit", "distribution", "version",
    "wheel", "wheel_sha256", "requirements_sha256",
}
_PROBE = """import sys
from importlib import metadata
from pathlib import Path
from cerebro.native_tools import NativeToolEngine
dist = metadata.distribution('cerebro-next')
assert dist.version == sys.argv[1] and Path(dist.locate_file('')).is_relative_to(Path(sys.prefix))
assert NativeToolEngine.__module__ == 'cerebro.native_tools'
assert metadata.packages_distributions()['cerebro'] == ['cerebro-next']
"""


def _canonical(path):
    absolute = Path(path).absolute()
    if absolute != absolute.resolve() or any(char in str(absolute) for char in "\n\r"):
        raise ValueError(f"Use a canonical path without symbolic links: {path}")
    return absolute


@contextmanager
def _regular_reader(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"Expected a regular file: {path}")
        yield stream


def _read_bytes(path, limit):
    with _regular_reader(path) as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ValueError(f"File exceeds its size limit: {path.name}")
    return payload


def _digest(path):
    with _regular_reader(path) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _copy_regular(source, destination):
    with _regular_reader(source) as incoming, Path(destination).open("xb") as outgoing:
        shutil.copyfileobj(incoming, outgoing)
    return destination


def _manifest(data):
    keys = _MANIFEST_KEYS | ({"target_sha256"} if isinstance(data, dict) and data.get("format") in {3, 4} else set())
    if isinstance(data, dict) and data.get("format") == 4:
        keys |= {"runtime_sha256"}
    if (not isinstance(data, dict) or data.keys() != keys or type(data["format"]) is not int
            or data["format"] not in {1, 2, 3, 4} or data["channel"] != CHANNEL or data["distribution"] != DISTRIBUTION
            or any(type(data[key]) is not str for key in keys - {"format"})):
        raise ValueError("Invalid candidate manifest.")
    if (not _COMMIT.fullmatch(data["source_commit"]) or data["candidate"] != "ng-" + data["source_commit"]
            or not _VERSION.fullmatch(data["version"]) or not _DIGEST.fullmatch(data["wheel_sha256"])
            or not _DIGEST.fullmatch(data["requirements_sha256"])
            or not re.fullmatch(rf"cerebro_next-{re.escape(data['version'])}-[\w.]+-[\w.]+-[\w.]+\.whl", data["wheel"],
                                flags=re.ASCII)):
        raise ValueError("Invalid candidate manifest fields.")
    if data["format"] in {3, 4} and not _DIGEST.fullmatch(data["target_sha256"]):
        raise ValueError("Invalid platform metadata digest.")
    if data["format"] == 4 and not _DIGEST.fullmatch(data["runtime_sha256"]):
        raise ValueError("Invalid runtime metadata digest.")
    return data


def _validate_requirements(path, data, hashes):
    pinned = {}
    for line in _read_bytes(path, 256 * 1024).decode("ascii").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        match = _REQUIREMENT.fullmatch(line)
        if match is None:
            raise ValueError("Requirements must contain only hash-pinned distributions.")
        name, version, digest = match.groups()
        normalized = re.sub(r"[-_.]+", "-", name).lower()
        if normalized in pinned or normalized == "cerebro-engine":
            raise ValueError("Requirements contain a duplicate or legacy distribution.")
        pinned[normalized] = (version, digest)
    expected = {}
    for name, digest in hashes.items():
        if name.startswith("wheels/"):
            match = re.fullmatch(r"wheels/([A-Za-z0-9_.]+)-([A-Za-z0-9_.+!]+)-[A-Za-z0-9_.-]+\.whl", name)
            if match is None:
                raise ValueError("Unexpected file in the candidate wheelhouse.")
            distribution, version = match.groups()
            normalized = re.sub(r"[-_.]+", "-", distribution).lower()
            if normalized in expected:
                raise ValueError("Candidate contains duplicate wheels for a distribution.")
            expected[normalized] = (version, digest)
    if pinned != expected or pinned.get(DISTRIBUTION) != (data["version"], data["wheel_sha256"]):
        raise ValueError("Requirements do not match the candidate wheel inventory.")


def _walk_error(exc):
    raise exc


def verify_bundle(bundle: Path, expected_sha256: str):
    """Validate the externally pinned checksum manifest and every bundled file."""
    if not _DIGEST.fullmatch(expected_sha256):
        raise ValueError("An expected SHA-256 digest is required.")
    bundle = _canonical(bundle)
    if not bundle.is_dir():
        raise ValueError("Candidate bundle directory is missing.")
    index = bundle / CHECKSUMS
    if not stat.S_ISREG(index.lstat().st_mode):
        raise ValueError("Invalid checksum manifest file.")
    inventory = _read_bytes(index, 4 * 1024 * 1024)
    if hashlib.sha256(inventory).hexdigest() != expected_sha256:
        raise ValueError("Checksum manifest SHA-256 mismatch.")
    hashes = {}
    previous = ""
    for line in inventory.decode("ascii").splitlines():
        match = _ENTRY.fullmatch(line)
        if match is None:
            raise ValueError("Invalid checksum manifest entry.")
        digest, name = match.groups()
        if name <= previous or name in {CHECKSUMS, TRANSFER_RECEIPT} or {".", ".."}.intersection(name.split("/")):
            raise ValueError("Checksum entries must be unique, sorted candidate paths.")
        previous = name
        hashes[name] = digest
    present = set()
    for folder, directories, files in os.walk(bundle, onerror=_walk_error):
        directory = Path(folder)
        for name in directories:
            if not stat.S_ISDIR((directory / name).lstat().st_mode):
                raise ValueError("Candidate contains an unsafe directory.")
        for name in files:
            path = directory / name
            relative = path.relative_to(bundle).as_posix()
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError(f"Candidate contains an unsafe file: {relative}")
            if relative == CHECKSUMS:
                continue
            if relative == TRANSFER_RECEIPT:
                if _read_bytes(path, 128) != f"{expected_sha256}  {CHECKSUMS}\n".encode("ascii"):
                    raise ValueError("Invalid Next transfer receipt.")
                continue
            if relative not in hashes or hashes[relative] != _digest(path):
                raise ValueError(f"Unexpected or corrupted candidate file: {relative}")
            present.add(relative)
    if present != hashes.keys() or not {"candidate.json", "requirements.txt", "next_install.py"} <= present:
        raise ValueError("Candidate file inventory is incomplete.")
    data = _manifest(json.loads(_read_bytes(bundle / "candidate.json", 64 * 1024)))
    if (hashes["requirements.txt"] != data["requirements_sha256"]
            or hashes.get(f"wheels/{data['wheel']}") != data["wheel_sha256"]):
        raise ValueError("Candidate manifest does not match the pinned requirements and wheel.")
    _validate_requirements(bundle / "requirements.txt", data, hashes)
    if data["format"] in {3, 4}:
        if hashes.get("target.json") != data["target_sha256"]:
            raise ValueError("Platform metadata digest mismatch.")
        target = json.loads(_read_bytes(bundle / "target.json", 65536))
        validate_target(target, [name[7:] for name in hashes if name.startswith("wheels/")])
    if data["format"] == 4:
        if hashes.get("runtime.json") != data["runtime_sha256"]:
            raise ValueError("Runtime metadata digest mismatch.")
        runtime = json.loads(_read_bytes(bundle / "runtime.json", 65536))
        if (not isinstance(runtime, dict) or not isinstance(runtime.get("archive"), str)
                or Path(runtime["archive"]).name != runtime["archive"]
                or runtime.get("architecture") != target["architecture"]
                or not isinstance(runtime.get("sha256"), str)
                or not _DIGEST.fullmatch(runtime["sha256"])
                or hashes.get("runtime/" + runtime["archive"]) != runtime["sha256"]
                or not {"dist_install.py", "private_runtime.py"} <= hashes.keys()):
            raise ValueError("Invalid bundled standalone runtime inventory.")
    return data


def validate_target(target, wheels):
    """Enforce the intentionally narrow PORT-4 wheel and target contract."""
    if (not isinstance(target, dict) or target.get("architecture") not in {"x86_64", "aarch64"}
            or target != {"format": 1, "os": "linux", "architecture": target["architecture"],
                          "implementation": "cpython", "python": "3.12", "abi": "cp312",
                          "libc": "glibc", "minimum_glibc": "2.34"}):
        raise ValueError("Unsupported release target metadata.")
    for wheel in wheels:
        try:
            _, python, abi, platforms = wheel[:-4].rsplit("-", 3)
        except ValueError:
            raise ValueError("Invalid release wheel filename.") from None
        if wheel.endswith(".whl") and python in {"py3", "py2.py3"} and abi == "none" and platforms == "any":
            continue
        if not ((python == "cp312" and abi == "cp312")
                or (re.fullmatch(r"cp3(?:[2-9]|1[0-2])", python) and abi == "abi3")):
            raise ValueError(f"Incompatible wheel ABI: {wheel}")
        for tag in platforms.split("."):
            match = re.fullmatch(r"manylinux_2_([0-9]+)_(x86_64|aarch64)", tag)
            legacy = tag == "manylinux2014_" + target["architecture"]
            if not legacy and (not match or int(match[1]) > 34 or match[2] != target["architecture"]):
                raise ValueError(f"Incompatible wheel platform: {wheel}")


def check_platform(target):
    """Reject unsupported hosts before creating any installation files."""
    validate_target(target, [])
    libc, version = platform.libc_ver()
    try:
        glibc = tuple(int(part) for part in version.split(".")[:2])
    except ValueError:
        glibc = ()
    if (sys.platform != "linux" or sys.maxsize <= 2**32 or platform.machine() != target["architecture"]
            or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12)
            or libc != "glibc" or glibc < (2, 34)):
        raise ValueError("Incompatible target: requires Linux " + target["architecture"]
                         + ", CPython 3.12 (cp312), glibc >= 2.34.")


def _owned_directory(path):
    details = path.lstat()
    if not stat.S_ISDIR(details.st_mode) or details.st_uid != os.getuid() or details.st_mode & 0o077:
        raise ValueError(f"Expected a private, owned directory: {path}")


def _owned_file(path):
    details = path.lstat()
    if (not stat.S_ISREG(details.st_mode) or details.st_uid != os.getuid()
            or details.st_mode & 0o077 or details.st_nlink != 1):
        raise ValueError(f"Expected a private, owned file: {path}")


def _write(path, body, mode=0o600):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".record-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(body)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _sync_directory(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _read_record(path):
    _owned_file(path)
    return json.loads(_read_bytes(path, 64 * 1024))


def _launcher(prefix, *, private_runtime=False):
    if private_runtime:
        return ("#!/bin/sh\nset -eu\nprefix=" + shlex.quote(str(prefix))
                + '\nexec "$prefix/control/python" -I -B "$prefix/control/dist_install.py" _launch "$prefix" "$@"\n')
    return f"""#!/bin/sh
set -eu
prefix={shlex.quote(str(prefix))}
release=$(CDPATH= cd -P -- "$prefix/current" && pwd -P)
case "$release" in
    "$prefix"/releases/ng-*) ;;
    *) printf '%s\\n' 'Unsafe Cerebro Next release selection.' >&2; exit 1 ;;
esac
exec "$release/venv/bin/python" -I -B "$release/next_install.py" _launch "$prefix" "$@"
"""


def _publish_alias(directory, name, legacy):
    path = directory / name
    try:
        path.symlink_to(legacy)
    except FileExistsError:
        if not _managed_link(path, legacy):
            raise ValueError(f"Refusing to replace an unrelated launcher: {path}") from None
    _sync_directory(directory)


def _validate_prefix(prefix, *, allow_missing_workspace=False, check_workspace=True):
    _owned_directory(prefix)
    record = _read_record(prefix / INSTALLATION)
    standard = {"format": 1, "channel": CHANNEL, "prefix": str(prefix)}
    workspace = prefix / "workspace"
    if prefix.name == "install" and prefix.parent.name == "testing":
        testing_workspace = prefix.parent.parent / "user_workspace"
        if record == {**standard, "workspace": str(testing_workspace)}:
            workspace = _canonical(testing_workspace)
            standard["workspace"] = str(workspace)
    if record != standard:
        raise ValueError("Prefix is not a managed Cerebro Next development installation.")
    if check_workspace and (not allow_missing_workspace or os.path.lexists(workspace)):
        _owned_directory(workspace)
    for component in ("bin", "releases"):
        _owned_directory(prefix / component)
    launcher = prefix / "bin/cerebro-next"
    _owned_file(launcher)
    if _read_bytes(launcher, 64 * 1024).decode("utf-8") != _launcher(prefix, private_runtime=os.path.lexists(prefix / ".dist-installation.json")):
        raise ValueError("The managed Cerebro Next launcher was changed.")
    return workspace


def _ancestor_stat(path):
    return path.lstat()


_ACCOUNT_CONFIG = Path("/etc")
_PAM_GROUP_POLICY = Path("/usr/share/pam/security/group.conf")
_USERDB_RECORDS = tuple(Path(root) / "userdb" for root in (
    "/etc", "/run", "/run/host", "/usr/local/lib", "/usr/lib",
))
_USERDB_SERVICES = Path("/run/systemd/userdb")


class UnsafeAncestor(ValueError):
    code = "unsafe_installation_ancestor"
    recovery = ("Use a trusted installation and launcher path. If this is a private group, "
                "ask the system administrator to verify local membership and access ACLs.")


class UnverifiedGroupAncestor(UnsafeAncestor):
    pass


class _UnverifiedGroup(ValueError):
    pass


def _systemd_local_group(gid):
    # The built-in DynamicUser and Machine providers allocate outside this range.
    # Other UserDB providers can define arbitrary primary and supplementary groups.
    if not 0 < gid < 60000:
        return False
    for directory in _USERDB_RECORDS:
        try:
            if any(directory.iterdir()):
                return False
        except FileNotFoundError:
            continue
    try:
        endpoints = list(_USERDB_SERVICES.iterdir())
    except FileNotFoundError:
        endpoints = []
    for endpoint in endpoints:
        info = endpoint.lstat()
        if (endpoint.name not in {"io.systemd.DynamicUser", "io.systemd.Machine"}
                or not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0):
            return False
    return True


def _local_identity_sources(gid):
    sources = {}
    for line in (_ACCOUNT_CONFIG / "nsswitch.conf").read_text().splitlines():
        database, separator, services = line.partition("#")[0].partition(":")
        database = database.strip()
        if separator and database in {"passwd", "group", "gshadow", "initgroups"}:
            if database in sources:
                return False
            sources[database] = services.split()
    if not {"passwd", "group"} <= sources.keys():
        return False
    if any(services not in (["files"], ["files", "systemd"]) for services in sources.values()):
        return False
    return not any("systemd" in services for services in sources.values()) or _systemd_local_group(gid)


def _shadow_group_issue(group_name, owner, public_password):
    try:
        lines = (_ACCOUNT_CONFIG / "gshadow").read_text().splitlines()
    except FileNotFoundError:
        if public_password.startswith(("!", "*")):
            return None
        raise _UnverifiedGroup("no verifiable locked group credential") from None
    except PermissionError as error:
        raise _UnverifiedGroup(f"permission denied reading {_ACCOUNT_CONFIG / 'gshadow'}") from error
    except (OSError, UnicodeError) as error:
        raise _UnverifiedGroup(f"cannot read or interpret {_ACCOUNT_CONFIG / 'gshadow'}") from error
    records = [line.split(":") for line in lines if line.partition(":")[0] == group_name]
    if len(records) != 1 or len(records[0]) != 4:
        raise _UnverifiedGroup("cannot verify a unique shadow group record")
    _, password, administrators, members = records[0]
    if not password.startswith(("!", "*")):
        return "group credentials in gshadow are not locked"
    if any(name and name != owner for names in (administrators, members) for name in names.split(",")):
        return "gshadow lists another group member or administrator"
    return None


def _private_group_issue(gid, uid):
    if gid == 0:
        return "the system root group cannot be used as a private group"
    try:
        if not _local_identity_sources(gid):
            raise _UnverifiedGroup("cannot verify exclusive group membership with the configured account sources")
        # Read the authoritative local records directly. NSS enumeration can
        # suppress backend errors and omit duplicate numeric group records.
        users = [line.split(":") for line in (_ACCOUNT_CONFIG / "passwd").read_text().splitlines() if line]
        groups = [line.split(":") for line in (_ACCOUNT_CONFIG / "group").read_text().splitlines() if line]
        if (any(len(user) != 7 for user in users) or any(len(group) != 4 for group in groups)
                or any(record[0].startswith(("+", "-")) for record in (*users, *groups))):
            raise _UnverifiedGroup("cannot verify exclusive group membership from the local account records")
        primary = [user for user in users if int(user[3]) == gid]
        matching = [group for group in groups if int(group[2]) == gid]
        if any(int(user[2]) != uid for user in primary):
            return "group is the primary group of another user"
        if len(primary) != 1 or len(matching) != 1:
            raise _UnverifiedGroup("cannot verify a unique private primary group in the local account records")
        owner = primary[0][0]
        if sum(user[0] == owner for user in users) != 1:
            raise _UnverifiedGroup("the owning account name is ambiguous")
        for policy in (_ACCOUNT_CONFIG / "security/group.conf", _PAM_GROUP_POLICY):
            try:
                lines = policy.read_text().splitlines()
            except FileNotFoundError:
                continue
            if any(line.partition("#")[0].strip() for line in lines):
                raise _UnverifiedGroup("local PAM group rules prevent verifying exclusive group membership")
        if matching[0][1] not in {"x", "!", "*"}:
            return "the local group can be joined with a group password"
        if any(name and name != owner for name in matching[0][3].split(",")):
            return "group lists another supplementary member"
        return _shadow_group_issue(matching[0][0], owner, matching[0][1])
    except _UnverifiedGroup:
        raise
    except (OSError, ValueError) as error:
        raise _UnverifiedGroup("cannot read or interpret the local group membership records") from error


def _ancestor_acl_issue(ancestor):
    # With an extended POSIX ACL, the group mode bits represent the ACL mask.
    # A named user or group can therefore have write access despite a private GID.
    try:
        os.getxattr(ancestor, "system.posix_acl_access", follow_symlinks=False)
    except OSError as error:
        if error.errno == errno.ENODATA:
            return None
        raise _UnverifiedGroup(f"cannot verify the directory access ACL ({error.strerror or error})") from error
    return "an extended access ACL prevents verifying exclusive group write access"


def _check_ancestor(ancestor, info, uid, checked_groups):
    if not stat.S_ISDIR(info.st_mode) or info.st_uid not in {0, uid}:
        raise UnsafeAncestor(f"Unsafe Cerebro Next installation ancestor: {ancestor} (type or owner)")
    if info.st_uid == 0 and info.st_mode & stat.S_ISVTX:
        return  # Preserve root-owned sticky ancestors such as /tmp.
    if info.st_mode & stat.S_IWOTH:
        raise UnsafeAncestor(f"Unsafe Cerebro Next installation ancestor: {ancestor} (world-writable)")
    if info.st_mode & stat.S_IWGRP:
        if info.st_uid != uid:
            issue = "group-writable directory is not owned by the installing user"
        else:
            uncertainty = None
            try:
                issue = _ancestor_acl_issue(ancestor)
            except _UnverifiedGroup as error:
                uncertainty, issue = error, None
            if issue is None:
                try:
                    if info.st_gid not in checked_groups:
                        checked_groups[info.st_gid] = _private_group_issue(info.st_gid, uid)
                    issue = checked_groups[info.st_gid]
                except _UnverifiedGroup as error:
                    uncertainty = uncertainty or error
            if issue is None and uncertainty is not None:
                raise UnverifiedGroupAncestor(
                    f"Unsafe Cerebro Next installation ancestor: {ancestor} ({uncertainty})"
                ) from uncertainty
        if issue:
            raise UnsafeAncestor(f"Unsafe Cerebro Next installation ancestor: {ancestor} ({issue})")


def _validate_ancestors(prefix, *, create_missing=False):
    uid = os.getuid()
    checked_groups = {}
    unverifiable = None
    for ancestor in reversed(prefix.parents):
        try:
            info = _ancestor_stat(ancestor)
        except FileNotFoundError:
            if not create_missing:
                continue
            try:
                ancestor.mkdir(mode=0o700)
            except FileExistsError:
                # Check any path inserted after preflight before using it.
                pass
            info = _ancestor_stat(ancestor)
        try:
            _check_ancestor(ancestor, info, uid, checked_groups)
        except UnverifiedGroupAncestor as error:
            if create_missing:
                raise
            unverifiable = unverifiable or error
    if unverifiable is not None:
        raise unverifiable


def _init(prefix, workspace, *, isolation_root=None):
    markers = (".cerebro", ".cerebro-engine", "cerebro-install.json", INSTALLATION)
    for ancestor in (*prefix.parents, prefix):
        # The fixed VM layout owns only its dedicated subtree. Ancestor permissions
        # are checked separately across the entire path.
        if isolation_root is not None and not ancestor.is_relative_to(isolation_root):
            continue
        for name in markers:
            if os.path.lexists(ancestor / name):
                raise ValueError(f"Refusing a prefix in an existing Cerebro installation or workspace: "
                                 f"{ancestor} (found {name})")
    record = {"format": 1, "channel": CHANNEL, "prefix": str(prefix)}
    if workspace != prefix / "workspace":
        if os.path.lexists(workspace):
            _owned_directory(workspace)
            if any(workspace.iterdir()):
                raise ValueError(f"Expected an empty Next testing workspace: {workspace}")
        else:
            workspace.mkdir(mode=0o700)
        record["workspace"] = str(workspace)
    _validate_ancestors(prefix, create_missing=True)
    prefix.mkdir(mode=0o700)
    for component in ("releases", "bin"):
        (prefix / component).mkdir(mode=0o700)
    workspace.mkdir(mode=0o700, exist_ok=True)
    _write(prefix / "bin/cerebro-next", _launcher(prefix), 0o700)
    _publish_alias(prefix / "bin", "cerebro", "cerebro-next")
    _write(prefix / WORKSPACE_INITIALIZATION, json.dumps({"root": str(workspace), "state": "pending"}) + "\n")
    _write(prefix / INSTALLATION, json.dumps(record) + "\n")


@contextmanager
def _locked(prefix):
    fd = os.open(prefix / ".install.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        _owned_file(prefix / ".install.lock")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _release(prefix, candidate):
    if not _CANDIDATE.fullmatch(candidate):
        raise ValueError("Invalid Cerebro Next candidate ID.")
    release = prefix / "releases" / candidate
    _owned_directory(release)
    record = _read_record(release / "installed.json")
    if (not isinstance(record, dict) or set(record) != {"candidate", "version", "sha256"}
            or record["candidate"] != candidate or not isinstance(record["version"], str)
            or not _VERSION.fullmatch(record["version"]) or not isinstance(record["sha256"], str)
            or not _DIGEST.fullmatch(record["sha256"])):
        raise ValueError("Invalid installed candidate receipt.")
    return release, record


def _active(prefix):
    selection = prefix / "current"
    if not os.path.lexists(selection):
        return None
    link = os.readlink(selection)
    candidate = Path(link).name
    if link != f"releases/{candidate}":
        raise ValueError("Invalid active release path.")
    _release(prefix, candidate)
    return candidate


def _sync_tree(root):
    for folder, _, files in os.walk(root, topdown=False, followlinks=False):
        for name in files:
            path = Path(folder) / name
            if stat.S_ISREG(path.lstat().st_mode):
                with _regular_reader(path) as stream:
                    os.fsync(stream.fileno())
        _sync_directory(Path(folder))


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _activate(prefix, candidate):
    temporary = prefix / f".current-{uuid4().hex}"
    try:
        temporary.symlink_to(f"releases/{candidate}")
        os.replace(temporary, prefix / "current")
        _sync_directory(prefix)
    finally:
        temporary.unlink(missing_ok=True)


def _public_launcher():
    return Path.home() / ".local/bin/cerebro-next"


def _public_target(prefix):
    return prefix / "bin/cerebro-next"


def _managed_link(path, target):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) and info.st_uid == os.getuid() and os.readlink(path) == str(target)


def _check_public_launcher(prefix):
    path = _public_launcher()
    _canonical(path.parent)
    _validate_ancestors(path)
    if path.is_relative_to(prefix) or prefix.is_relative_to(path.parent):
        raise ValueError("The public launcher directory and Next prefix must be separate.")
    if os.path.lexists(path) and not _managed_link(path, _public_target(prefix)):
        raise ValueError(f"Refusing to replace an unrelated launcher: {path}")
    return path


def _publish_and_activate(prefix, candidate):
    path = _check_public_launcher(prefix)
    path.parent.parent.mkdir(mode=0o700, exist_ok=True)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    _validate_ancestors(path)
    target = _public_target(prefix)
    created = False
    try:
        path.symlink_to(target)
        created = True
    except FileExistsError:
        if not _managed_link(path, target):
            raise ValueError(f"Refusing to replace an unrelated launcher: {path}") from None
    try:
        _activate(prefix, candidate)
    except BaseException:
        if created and _managed_link(path, target):
            path.unlink()
        raise


def _bin_on_path(directory):
    return any(os.path.isabs(entry) and os.path.normpath(entry) == str(directory)
               for entry in os.environ.get("PATH", "").split(os.pathsep))


def _configure_public_path(directory, *, command="cerebro-next", prepend=False):
    if prepend:
        first = os.environ.get("PATH", "").partition(":")[0]
        if os.path.isabs(first) and os.path.normpath(first) == str(directory):
            return
    elif _bin_on_path(directory):
        return
    home = directory.parent.parent
    shell = Path(os.environ.get("SHELL", "/bin/bash")).name
    if shell == "bash":
        login = next((name for name in (".bash_profile", ".bash_login") if os.path.lexists(home / name)), ".profile")
        startup_files = (login, ".bashrc")
    elif shell == "zsh":
        startup_files = (".zprofile", ".zshrc")
    elif shell in {"sh", "dash"}:
        startup_files = (".profile",)
    else:
        print(f"Warning: {directory} is missing from PATH. Automatic setup does not support {shell}.", file=sys.stderr)
        return
    quoted = shlex.quote(str(directory))
    if prepend:
        match = f":{quoted}:*"
        assignment = f'{quoted}${{PATH:+:$PATH}}'
    else:
        match = f"*:{quoted}:*"
        assignment = f'"${{PATH:+$PATH:}}"{quoted}'
    block = (f'\n# Cerebro Next user bin\ncase ":$PATH:" in\n'
             f'    {match}) ;;\n    *) export PATH={assignment} ;;\nesac\n').encode("utf-8")
    for name in startup_files:
        path = home / name
        try:
            fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            with os.fdopen(fd, "a+b") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_mode & 0o022 or info.st_nlink != 1 or info.st_size > 4 * 1024 * 1024):
                    raise ValueError("expected a safe, user-owned startup file")
                stream.seek(0)
                if block not in stream.read():
                    stream.write(block)
        except (OSError, ValueError) as error:
            print(f"Warning: Cannot configure PATH in {path}: {error}", file=sys.stderr)
    if prepend:
        print(f"Warning: Open a new shell to apply the PATH setup for {directory}, "
              f"or use {shlex.quote(str(directory / command))} directly.", file=sys.stderr)
    else:
        print(f"Warning: {directory} is missing from the current PATH. Open a new shell and verify {command} --version.",
              file=sys.stderr)


def _environment():
    return {key: value for key, value in os.environ.items()
            if not key.startswith(("PIP_", "PYTHON")) and key not in {"VIRTUAL_ENV", "__PYVENV_LAUNCHER__"}}


def _probe(python, version):
    subprocess.run([str(python), "-I", "-B", "-c", _PROBE, version],
                   check=True, env=_environment(), stdout=sys.stderr)


def _initialize_new_workspace(prefix, workspace, release):
    """Only prefixes created with an explicit initialization intent opt in."""
    path = prefix / WORKSPACE_INITIALIZATION
    if not os.path.lexists(path):
        return  # Existing installations never acquire missing modules on upgrade.
    record = _read_record(path)
    if record not in ({"root": str(workspace), "state": "pending"},
                      {"root": str(workspace), "state": "complete"}):
        raise ValueError("Invalid workspace initialization intent.")
    if record["state"] == "complete":
        return
    code = """import sys
from pathlib import Path
from cerebro.core.profiles import register_profile
from cerebro.core.initialization import initialize_workspace
root = Path(sys.argv[1])
register_profile(root)
if not initialize_workspace(root)['ready']:
    raise RuntimeError('Workspace initialization did not finish.')
"""
    env = _environment()
    # Match the managed launcher: workspace-local skills never inherit a legacy destination.
    env.pop("HERMES_SKILLS_DIR", None)
    subprocess.run([str(release / "venv/bin/python"), "-I", "-B", "-c", code, str(workspace)],
                   check=True, env=env, stdout=sys.stderr)
    _write(path, json.dumps({"root": str(workspace), "state": "complete"}) + "\n")


def _prepare_release(bundle, expected, data, release, *, interpreter=None, output=None):
    # Install from a private snapshot and revalidate it before running pip.
    with tempfile.TemporaryDirectory(prefix=".verified-", dir=release) as temporary:
        snapshot = Path(temporary) / "bundle"
        shutil.copytree(bundle, snapshot, symlinks=True, copy_function=_copy_regular)
        if verify_bundle(snapshot, expected) != data:
            raise ValueError("Candidate changed before installation.")
        env = {**_environment(), "PIP_CONFIG_FILE": os.devnull}
        output = sys.stderr if output is None else output
        diagnostics = {"stdout": output, "stderr": output}
        if interpreter is None:
            subprocess.run([sys.executable, "-I", "-m", "venv", str(release / "venv")],
                           check=True, env=env, **diagnostics)
        else:
            env = {key: value for key, value in env.items() if not key.startswith("LD_")}
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            subprocess.run([str(interpreter), "-I", "-B", "-m", "venv", "--without-pip", str(release / "venv")],
                           check=True, env=env, **diagnostics)
            bundled, = (Path(interpreter).parent.parent / "lib/python3.12/ensurepip/_bundled").glob("pip-*.whl")
            subprocess.run([str(interpreter), "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check",
                            "--python", str(release / "venv/bin/python"), "install", "--no-index", "--no-cache-dir",
                            "--no-deps", str(bundled)], check=True, env=env, **diagnostics)
        python = release / "venv/bin/python"
        pip = [str(python), "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check"]
        subprocess.run([*pip, "install", "--no-index", "--no-cache-dir", "--only-binary=:all:", "--require-hashes",
                        "--find-links", str(snapshot / "wheels"), "-r", str(snapshot / "requirements.txt")],
                       check=True, env=env, **diagnostics)
        subprocess.run([*pip, "check"], check=True, env=env, **diagnostics)
        _probe(python, data["version"])
        _write(release / "next_install.py", (snapshot / "next_install.py").read_text(encoding="utf-8"))
        if interpreter is not None:
            _sync_tree(release)
        _write(release / "installed.json", json.dumps({
            "candidate": data["candidate"], "version": data["version"], "sha256": expected,
        }) + "\n")


def _reject_private_management(prefix):
    if os.path.lexists(prefix / ".dist-installation.json"):
        raise ValueError("Use dist_install.py or cerebro-manage for private-runtime lifecycle operations.")


def install(bundle, expected, prefix, *, testing=False):
    bundle = _canonical(bundle)
    prefix = _canonical(prefix)
    _reject_private_management(prefix)
    data = verify_bundle(bundle, expected)
    if data["format"] == 4:
        raise ValueError("Use dist_install.py for private-runtime candidates.")
    if data["format"] == 3:
        check_platform(json.loads(_read_bytes(bundle / "target.json", 65536)))
    if bundle.is_relative_to(prefix) or prefix.is_relative_to(bundle):
        raise ValueError("The bundle and installation prefix must be separate.")
    _validate_ancestors(prefix)
    workspace = prefix / "workspace"
    if testing:
        if (prefix.name != "install" or prefix.parent.name != "testing"
                or bundle != prefix.parent.parent / "bundle_for_testing"):
            raise ValueError("Invalid Next testing layout.")
        workspace = _canonical(bundle.parent / "user_workspace")
        _check_public_launcher(prefix)
    if not os.path.lexists(prefix):
        _init(prefix, workspace, isolation_root=bundle.parent if testing else None)
    if _validate_prefix(prefix) != workspace:
        raise ValueError("The installation uses a different Next workspace layout.")
    candidate = data["candidate"]
    with _locked(prefix):
        _active(prefix)
        _publish_alias(prefix / "bin", "cerebro", "cerebro-next")
        release = prefix / "releases" / candidate
        if os.path.lexists(release) and not os.path.lexists(release / "installed.json"):
            _owned_directory(release)
            archive = Path(tempfile.mkdtemp(prefix=".incomplete-", dir=release.parent))
            release.rename(archive / candidate)
        if os.path.lexists(release):
            _, record = _release(prefix, candidate)
            if record["sha256"] != expected:
                raise ValueError("An installed candidate with this ID has a different checksum.")
            _probe(release / "venv/bin/python", record["version"])
        else:
            release.mkdir(mode=0o700)
            try:
                _prepare_release(bundle, expected, data, release)
            except BaseException:
                shutil.rmtree(release)
                raise
        _initialize_new_workspace(prefix, workspace, release)
        if testing:
            _publish_and_activate(prefix, candidate)
            _configure_public_path(_public_launcher().parent)
        else:
            _activate(prefix, candidate)
    return status(prefix)


def install_testing(bundle):
    bundle = _canonical(bundle)
    if bundle != TEST_BUNDLE:
        raise ValueError(f"Run install-testing from the current VM bundle directory: {TEST_BUNDLE}")
    _owned_directory(bundle)
    receipt = bundle / TRANSFER_RECEIPT
    _owned_file(receipt)
    match = _ENTRY.fullmatch(_read_bytes(receipt, 128).decode("ascii").removesuffix("\n"))
    if match is None or match[2] != CHECKSUMS:
        raise ValueError("Invalid Next transfer receipt.")
    return install(bundle, match[1], bundle.parent / "testing/install", testing=True)


def status(prefix):
    prefix = _canonical(prefix)
    workspace = _validate_prefix(prefix)
    candidate = _active(prefix)
    public = _public_launcher()
    published = _managed_link(public, _public_target(prefix))
    on_path = _bin_on_path(public.parent)
    resolved = shutil.which(public.name) if on_path and published else None
    installed = sorted(path.name for path in (prefix / "releases").iterdir()
                       if _CANDIDATE.fullmatch(path.name) and (path / "installed.json").is_file())
    return {
        "prefix": str(prefix), "active": candidate, "workspace": str(workspace),
        "launcher": str(prefix / "bin/cerebro-next"),
        "public_launcher": str(public) if published else None,
        "user_bin_on_path": on_path,
        "launcher_on_path": bool(candidate and resolved and os.path.normpath(resolved) == str(public)),
        "python": str(prefix / "releases" / candidate / "venv/bin/python") if candidate else None,
        "installed": installed,
    }


def rollback(prefix, candidate):
    prefix = _canonical(prefix)
    _reject_private_management(prefix)
    _validate_ancestors(prefix)
    workspace = _validate_prefix(prefix)
    with _locked(prefix):
        _active(prefix)
        release, record = _release(prefix, candidate)
        _probe(release / "venv/bin/python", record["version"])
        if workspace != prefix / "workspace":
            _publish_and_activate(prefix, candidate)
            _configure_public_path(_public_launcher().parent)
        else:
            _activate(prefix, candidate)
    return status(prefix)


def uninstall(prefix):
    prefix = _canonical(prefix)
    _reject_private_management(prefix)
    _validate_ancestors(prefix)
    workspace = _validate_prefix(prefix)
    public = _public_launcher() if workspace != prefix / "workspace" else None
    if public is not None:
        _canonical(public.parent)
        _validate_ancestors(public)
    with _locked(prefix):
        _active(prefix)
        releases = [release for release in (prefix / "releases").iterdir()
                    if _CANDIDATE.fullmatch(release.name) and os.path.lexists(release / "installed.json")]
        for release in releases:
            _release(prefix, release.name)
        if public is not None and _managed_link(public, _public_target(prefix)):
            public.unlink()
        (prefix / "current").unlink(missing_ok=True)
        for release in releases:
            with tempfile.TemporaryDirectory(prefix=".uninstall-", dir=release.parent) as temporary:
                release.rename(Path(temporary) / release.name)
    return status(prefix)


def _is_recovery_command(arguments):
    command = arguments[1:] if arguments[:1] == ["--json"] else arguments
    return command[:1] == ["recovery"]


def _launch(prefix, arguments):
    command = arguments[1:] if arguments[:1] == ["--json"] else arguments
    persistent_mcp = arguments[:1] == ["mcp"] and (
        arguments[1:2] != ["serve"] or "--binding" in arguments
        or any(arg.startswith("--binding=") for arg in arguments)
    )
    if persistent_mcp or _is_recovery_command(arguments):
        workspace = _validate_prefix(prefix, check_workspace=False)
    elif command[:2] == ["workspace", "restore"] or command[:3] == ["workspace", "--json", "restore"]:
        workspace = _validate_prefix(prefix, allow_missing_workspace=True)
    else:
        workspace = _validate_prefix(prefix)
    os.environ.pop("HERMES_SKILLS_DIR", None)
    if arguments[:1] == ["mcp"]:
        from cerebro.integrations.mcp_server import serve

        serve(workspace, arguments[1:], install_prefix=prefix)
        return
    if arguments[:1] == ["native-tools"]:
        from cerebro.integrations.native_bridge import serve

        serve(workspace, arguments[1:])
        return
    if arguments[:1] == ["hermes-notes"]:
        from cerebro.integrations.hermes_notes import serve

        parser = argparse.ArgumentParser(prog="cerebro hermes-notes",
                                         description="Serve one JSON request from the Hermes Notes plugin.")
        parser.parse_args(arguments[1:])
        serve(workspace)
        return

    from cerebro.next_cli import main

    main(workspace, arguments, install_prefix=prefix)


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "_launch":
        _launch(Path(sys.argv[2]), sys.argv[3:])
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    default = Path.home() / ".local/share/cerebro-next-dev"
    installing = actions.add_parser("install", help="Install and activate a verified offline candidate.")
    installing.add_argument("--bundle", required=True, type=Path)
    installing.add_argument("--sha256", required=True)
    actions.add_parser("install-testing", help="Install the verified VM bundle from the current directory.")
    switching = actions.add_parser("rollback", help="Select a previously installed candidate.")
    switching.add_argument("--candidate", required=True)
    removing = actions.add_parser("uninstall", help="Remove Next releases and the public launcher, preserving the workspace.")
    checking = actions.add_parser("status", help="Show the active candidate and development paths.")
    for command in (installing, switching, removing, checking):
        command.add_argument("--prefix", type=Path, default=default)
    args = parser.parse_args()
    try:
        if args.action == "install":
            result = install(args.bundle, args.sha256, args.prefix)
        elif args.action == "install-testing":
            result = install_testing(Path.cwd())
        elif args.action == "rollback":
            result = rollback(args.prefix, args.candidate)
        elif args.action == "uninstall":
            result = uninstall(args.prefix)
        else:
            result = status(args.prefix)
        if (args.action in {"install-testing", "rollback"} and result["public_launcher"]
                and result["user_bin_on_path"] and not result["launcher_on_path"]):
            print(f"Warning: PATH does not resolve to {result['public_launcher']}.", file=sys.stderr)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Cerebro Next installation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
