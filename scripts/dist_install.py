"""Offline private-runtime lifecycle for Cerebro Linux x86_64 and aarch64."""

import argparse
from contextlib import ExitStack, contextmanager, nullcontext
import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import shlex
import stat
import tarfile
import subprocess
import sys
import tempfile
from uuid import uuid4

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import next_install as base  # noqa: E402
import private_runtime as runtimes  # noqa: E402


CONTROLLER_API = 2
MARKER = ".dist-installation.json"
SCRIPTS = ("dist_install.py", "private_runtime.py", "next_install.py")
REFERENCE = "dist-runtime.json"
TRANSACTION = ".dist-transaction.json"
PUBLIC_NAMES = ("cerebro-next", "cerebro-next-manage", "cerebro", "cerebro-manage")
SHORT_NAMES = ("cerebro", "cerebro-manage")
SYSTEM_BINS = ("/usr/local/bin", "/usr/bin", "/bin")

# Arguments are filenames or literal launcher contents. The privileged shell
# never opens a user-owned source file or executes the private installation.
PUBLISH_SYSTEM = """set -eu
cd -- "$1"
shift
umask 077
stage=$(/usr/bin/mktemp -d .cerebro-launchers.XXXXXXXX)
trap '/usr/bin/rm -f -- "$stage/cerebro" "$stage/cerebro-manage"; /usr/bin/rmdir -- "$stage"' EXIT
printf '%s' "$1" > "$stage/cerebro"
printf '%s' "$2" > "$stage/cerebro-manage"
/usr/bin/chmod 755 -- "$stage/cerebro" "$stage/cerebro-manage"
/usr/bin/ln -T -- "$stage/cerebro" cerebro
if ! /usr/bin/ln -T -- "$stage/cerebro-manage" cerebro-manage; then
    if [ cerebro -ef "$stage/cerebro" ]; then
        /usr/bin/rm -- cerebro
    fi
    exit 1
fi
"""


def read(path):
    data = base._read_record(path)
    if not isinstance(data, dict):
        runtimes.fail("state_invalid", "Expected a structured lifecycle record: " + str(path))
    return data


def write(path, value):
    base._write(path, json.dumps(value, sort_keys=True) + "\n")


def host(target):
    base.validate_target(target, [])
    libc, version = platform.libc_ver()
    try:
        compatible = tuple(int(part) for part in version.split(".")[:2]) >= (2, 34)
    except ValueError:
        compatible = False
    architecture = platform.machine()
    if architecture == "arm64":
        architecture = "aarch64"
    if (sys.platform != "linux" or architecture != target["architecture"] or sys.maxsize <= 2**32
            or libc != "glibc" or not compatible):
        runtimes.fail("platform_incompatible", "Requires Linux " + target["architecture"] + " and glibc >= 2.34.",
                      "Use the offline bundle matching this host architecture and libc.")


def validate(prefix, *, check_workspace=True, planned_repair=()):
    base._validate_ancestors(prefix, planned_repair=planned_repair)
    if prefix == Path.home() / ".cerebro/app":
        base._owned_directory(prefix.parent)
    workspace = base._validate_prefix(prefix, check_workspace=check_workspace)
    marker = read(prefix / MARKER)
    if (marker.keys() != {"format", "prefix", "controller"} or marker["format"] != 1
            or marker["prefix"] != str(prefix) or marker["controller"].keys() != set(SCRIPTS)):
        runtimes.fail("installation_invalid", "Invalid private-runtime installation marker.")
    base._owned_directory(prefix / "control")
    base._owned_directory(prefix / "runtimes")
    base._owned_directory(prefix / "trash")
    for name, digest in marker["controller"].items():
        base._owned_file(prefix / "control" / name)
        if base._digest(prefix / "control" / name) != digest:
            runtimes.fail("controller_corrupt", "Installed lifecycle controller integrity check failed.")
    check_manager(prefix)
    return workspace


def check_prefix_collisions(prefix):
    # Honor legacy/workspace collision boundaries before creating any ancestor directories.
    private = Path.home() / ".cerebro"
    if prefix.is_relative_to(private) and prefix != private / "app":
        runtimes.fail("prefix_conflict", f"The private application prefix is {private / 'app'} (requested {prefix}).")
    for ancestor in (prefix, *prefix.parents):
        for marker in (".cerebro", ".cerebro-engine", "cerebro-install.json", base.INSTALLATION):
            if os.path.lexists(ancestor / marker):
                if ancestor / marker == private:
                    base._owned_directory(private)
                    if all(path.name in {"app", "recovery", "workspaces.json", "mcp"}
                           or path.name.startswith(".module-") for path in private.iterdir()):
                        continue
                runtimes.fail("prefix_conflict", f"Requested prefix {prefix} conflicts with existing marker {ancestor / marker}: "
                              "nesting inside an installation or workspace is forbidden.",
                              "Choose a separate dedicated prefix outside this workspace or installation. Inspect the marker manually; do not remove it automatically.")


def initialize(prefix):
    if os.path.lexists(prefix):
        validate(prefix)
        return
    base._validate_ancestors(prefix)
    check_prefix_collisions(prefix)
    base._validate_ancestors(prefix, create_missing=True)
    with tempfile.TemporaryDirectory(prefix=".dist-init-", dir=prefix.parent) as temporary:
        staged = Path(temporary) / "installation"
        # The final path and ancestors were checked before staging.
        base._init(staged, None, isolation_root=staged)
        (staged / "runtimes").mkdir(mode=0o700)
        (staged / "trash").mkdir(mode=0o700)
        (staged / "control").mkdir(mode=0o700)
        for name in SCRIPTS:
            base._copy_regular(Path(__file__).parent / name, staged / "control" / name).chmod(0o600)
        write(staged / base.INSTALLATION, {"format": 1, "channel": base.CHANNEL, "prefix": str(prefix), "workspace": None})
        write(staged / MARKER, {"format": 1, "prefix": str(prefix),
                               "controller": {name: base._digest(staged / "control" / name) for name in SCRIPTS}})
        base._write(staged / "bin/cerebro-next", base._launcher(prefix, private_runtime=True), 0o700)
        base._write(staged / "bin/cerebro-next-manage", manager_launcher(prefix), 0o700)
        base._sync_tree(staged)
        staged.rename(prefix)
    try:
        base._sync_directory(prefix.parent)
    except Exception:
        shutil.rmtree(prefix)
        raise


def manager_launcher(prefix, candidate=None):
    controller = "control/dist_install.py" if candidate is None else f"controllers/{candidate}/dist_install.py"
    return ("#!/bin/sh\nset -eu\nprefix=" + shlex.quote(str(prefix))
            + f'\nexec "$prefix/control/python" -I -B "$prefix/{controller}" "$@" --prefix "$prefix"\n')


def verify_controller(directory):
    base._owned_directory(directory)
    record = read(directory / "controller.json")
    if set(record) != set(SCRIPTS) or {p.name for p in directory.iterdir()} != {*SCRIPTS, "controller.json"}:
        runtimes.fail("controller_corrupt", "Unknown versioned controller content.")
    for name in SCRIPTS:
        base._owned_file(directory / name)
        if base._digest(directory / name) != record[name]:
            runtimes.fail("controller_corrupt", "Versioned controller integrity check failed.")


def check_manager(prefix):
    path = prefix / "bin/cerebro-next-manage"
    base._owned_file(path)
    content = base._read_bytes(path, 65536).decode()
    if content == manager_launcher(prefix):
        return
    for directory in (prefix / "controllers").glob("ng-*"):
        if base._CANDIDATE.fullmatch(directory.name) and content == manager_launcher(prefix, directory.name):
            verify_controller(directory)
            return
    runtimes.fail("controller_corrupt", "Unrecognized management launcher; no replacement attempted.")


def publish_controller(prefix, bundle, candidate):
    """Retain immutable controllers so uninstall/reinstall never needs system Python."""
    check_manager(prefix)
    if "\nCONTROLLER_API = 2\n" not in (bundle / "dist_install.py").read_text():
        return  # Application downgrade must not downgrade the retained management controller.
    directory = prefix / "controllers"
    if not directory.exists():
        directory.mkdir(mode=0o700)
    base._owned_directory(directory)
    destination = directory / candidate
    hashes = {name: base._digest(bundle / name) for name in SCRIPTS}
    if os.path.lexists(destination):
        verify_controller(destination)
        if read(destination / "controller.json") != hashes:
            runtimes.fail("controller_corrupt", "Controller identity already contains different source.")
    else:
        with tempfile.TemporaryDirectory(prefix=".controller-", dir=directory) as temporary:
            staged = Path(temporary) / "snapshot"
            staged.mkdir(mode=0o700)
            for name in SCRIPTS:
                base._copy_regular(bundle / name, staged / name).chmod(0o600)
            write(staged / "controller.json", hashes)
            base._sync_tree(staged)
            staged.rename(destination)
        base._sync_directory(directory)
    base._write(prefix / "bin/cerebro-next-manage", manager_launcher(prefix, candidate), 0o700)


def application_inventory(release):
    result = {}
    for directory, folders, files in os.walk(release, followlinks=False):
        for name in sorted(folders + files):
            path = Path(directory) / name
            relative = path.relative_to(release).as_posix()
            if relative == "application-inventory.json":
                continue
            info = path.lstat()
            if info.st_uid != os.getuid():
                runtimes.fail("unmanaged_content", "Application resource is not owned by this user.")
            if stat.S_ISLNK(info.st_mode):
                result[relative] = {"link": os.readlink(path)}
            elif stat.S_ISDIR(info.st_mode):
                result[relative] = {"directory": True, "mode": stat.S_IMODE(info.st_mode)}
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                result[relative] = {"sha256": base._digest(path), "mode": stat.S_IMODE(info.st_mode)}
            else:
                runtimes.fail("unmanaged_content", "Unsupported application resource; preserved for inspection.")
    return result


def removable(release):
    path = release / "application-inventory.json"
    if not os.path.lexists(path):
        return False  # Older supported releases have no complete ownership inventory.
    base._owned_file(path)
    if path.stat().st_size > 64 * 1024 * 1024:
        runtimes.fail("unmanaged_content", "Application inventory exceeds the supported size.")
    if json.loads(path.read_text()) != application_inventory(release):
        runtimes.fail("unmanaged_content", "Changed or unknown files block removal; preserve and inspect the release.")
    return True


def public_plan(prefix, *, replace=False, yes=False, check_location=True):
    """Only explicit migration may replace a known managed public symlink."""
    result = {}
    directory = Path.home() / ".local/bin"
    if check_location:
        base._canonical(directory)
        base._validate_ancestors(directory / "cerebro")
    for name in PUBLIC_NAMES:
        path = directory / name
        target = prefix / "bin" / name
        if path.is_relative_to(prefix) or prefix.is_relative_to(path.parent):
            runtimes.fail("prefix_conflict", f"Requested prefix {prefix} conflicts with public command path {path}: "
                          "public commands and application prefix must be separate.",
                          "Choose a dedicated prefix outside the public command directory; preserve existing commands.")
        previous = None
        if os.path.lexists(path):
            info = path.lstat()
            if not stat.S_ISLNK(info.st_mode) or info.st_uid != os.getuid():
                runtimes.fail("public_launcher_conflict", "An unrelated public command is preserved: " + str(path))
            previous = os.readlink(path)
            if previous != str(target):
                if name in {"cerebro", "cerebro-manage"}:
                    runtimes.fail("public_launcher_conflict", "An unrelated public command is preserved: " + str(path))
                if not replace or not yes:
                    runtimes.fail("migration_authorization_required", "Existing launcher destination is preserved.",
                                  "Use --replace-public-launcher --yes to migrate only known managed public links.")
                old = Path(previous)
                if not old.is_absolute() or old.parts[-2:] != ("bin", name):
                    runtimes.fail("public_launcher_conflict", "Unknown launcher destination is preserved.")
                old_prefix = base._canonical(old.parent.parent)
                base._validate_ancestors(old_prefix)
                base._validate_prefix(old_prefix, check_workspace=False)
                if name == "cerebro-next-manage":
                    check_manager(old_prefix)
        result[path] = previous
    return result


def directory_mount(descriptor):
    for line in Path(f"/proc/self/fdinfo/{descriptor}").read_text().splitlines():
        if line.startswith("mnt_id:"):
            return line.split(":", 1)[1].strip()
    raise base.UnsafeAncestor("Cannot verify launcher directory mount identity.")


def repair_launcher_permissions(prefix, *, replace=False, yes=False, report=None):
    """Tighten existing launcher ancestors only after validating the whole plan."""
    if os.getuid() != os.geteuid():
        raise base.UnsafeAncestor("Launcher permission repair requires the installing user's effective identity.")
    home = base._canonical(Path.home())
    base._validate_ancestors(home / ".local")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    changes = [] if report is None else report
    with ExitStack() as stack:
        home_fd = os.open(home, flags)
        stack.callback(os.close, home_fd)
        home_info = os.fstat(home_fd)
        if home_info.st_uid != os.getuid() or home_info.st_mode & 0o022:
            raise base.UnsafeAncestor(f"Unsafe home directory for launcher permission repair: {home}")
        base._require_no_acl(home, descriptor=home_fd)
        plan = []
        parent = home_fd
        path = home
        for name in (".local", "bin"):
            path /= name
            try:
                descriptor = os.open(name, flags, dir_fd=parent)
            except FileNotFoundError:
                break
            except OSError as error:
                raise base.UnsafeAncestor(f"Cannot safely open launcher ancestor: {path} ({error.strerror})") from error
            stack.callback(os.close, descriptor)
            info = os.fstat(descriptor)
            if info.st_uid != os.getuid() or info.st_mode & stat.S_IWOTH:
                raise base.UnsafeAncestor(f"Unsafe launcher ancestor for permission repair: {path} (owner or mode)")
            if directory_mount(parent) != directory_mount(descriptor):
                raise base.UnsafeAncestor(f"Launcher permission repair cannot cross a mount boundary: {path}")
            if info.st_mode & stat.S_IWGRP and info.st_mode & stat.S_ISGID:
                if info.st_gid not in {os.getegid(), *os.getgroups()}:
                    raise base.UnsafeAncestor(f"Cannot preserve the setgid bit during launcher permission repair: {path}")
            base._require_no_acl(path, descriptor=descriptor,
                                 attributes=("system.posix_acl_access", "system.posix_acl_default"))
            plan.append((path, parent, descriptor, info))
            parent = descriptor
        public_plan(prefix, replace=replace, yes=yes, check_location=False)
        for path, parent, descriptor, info in plan:
            current = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            if (current.st_dev, current.st_ino, current.st_uid, current.st_gid, current.st_mode) != (
                info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode
            ):
                raise base.UnsafeAncestor(f"Launcher ancestor changed during permission repair: {path}")
            if info.st_mode & stat.S_IWGRP:
                base._require_no_acl(path, descriptor=descriptor,
                                     attributes=("system.posix_acl_access", "system.posix_acl_default"))
                mode = stat.S_IMODE(info.st_mode)
                repaired_mode = mode & ~stat.S_IWGRP
                os.fchmod(descriptor, repaired_mode)
                changes.append(str(path))
                os.fsync(descriptor)
                if stat.S_IMODE(os.fstat(descriptor).st_mode) != repaired_mode:
                    raise base.UnsafeAncestor(f"Unexpected directory mode after launcher permission repair: {path}")
        base._validate_ancestors(home / ".local/bin/cerebro")
    return changes


def remove_public_launchers(prefix):
    directory = Path.home() / ".local/bin"
    try:
        base._canonical(directory)
        base._validate_ancestors(directory / "cerebro")
    except (OSError, ValueError, RuntimeError) as error:
        return [], str(error)
    removed = []
    try:
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return removed, None
    except OSError as error:
        return removed, str(error)
    try:
        try:
            for name in PUBLIC_NAMES:
                try:
                    info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
                    if not stat.S_ISLNK(info.st_mode) or info.st_uid != os.getuid():
                        continue
                    if os.readlink(name, dir_fd=descriptor) == str(prefix / "bin" / name):
                        os.unlink(name, dir_fd=descriptor)
                        removed.append(str(directory / name))
                except FileNotFoundError:
                    continue
            if removed:
                os.fsync(descriptor)
        except OSError as error:
            return removed, str(error)
    finally:
        os.close(descriptor)
    return removed, None


@contextmanager
def publish_public(prefix, plan):
    directory = Path.home() / ".local/bin"
    base._validate_ancestors(directory / "cerebro-next")
    base._validate_ancestors(directory / "cerebro-next", create_missing=True)
    if any(previous is not None and previous != str(prefix / "bin" / path.name) for path, previous in plan.items()):
        write(prefix / f"public-links-before-{uuid4().hex}.json", {str(p): value for p, value in plan.items()})
    published = []
    try:
        for path, previous in plan.items():
            target = prefix / "bin" / path.name
            if base._managed_link(path, target):
                continue
            if previous is None:
                path.symlink_to(target)  # Never replace a path that appeared after preflight.
            else:
                if not base._managed_link(path, previous):
                    runtimes.fail("public_launcher_conflict", "Public launcher changed concurrently; inspect and retry.")
                replace_link(path, target)
            published.append((path, previous, target))
            base._sync_directory(directory)
        yield
    except Exception:
        for path, previous, target in reversed(published):
            if base._managed_link(path, target):
                if previous is None:
                    path.unlink()
                else:
                    replace_link(path, previous)
        base._sync_directory(directory)
        raise


def replace_link(path, target):
    temporary = path.with_name(".cerebro-link-" + uuid4().hex)
    try:
        temporary.symlink_to(target)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def reference(prefix, release):
    data = runtimes.descriptor(read(release / REFERENCE))
    root = prefix / "runtimes" / runtimes.identity(data)
    if release.name.startswith("ng-") and os.path.lexists(release / "installed.json"):
        base._release(prefix, release.name)
        python = release / "venv/bin/python"
        if not python.resolve().is_relative_to(root / "python"):
            runtimes.fail("release_runtime_mismatch", "Release interpreter does not reference its recorded runtime.")
    return root, data


def controller_reference(prefix):
    record = prefix / "control/runtime.json"
    python = prefix / "control/python"
    if os.path.lexists(python):
        if not python.is_symlink():
            runtimes.fail("controller_corrupt", "Controller interpreter must be a managed symbolic link.")
        parts = Path(os.readlink(python)).parts
        if len(parts) != 6 or parts[:2] != ("..", "runtimes") or parts[3:] != ("python", "bin", "python3.12"):
            runtimes.fail("controller_corrupt", "Controller runtime path is invalid.")
        root = prefix / "runtimes" / parts[2]
        base._owned_directory(root)
        data = runtimes.descriptor(read(root / "runtime.json")["runtime"])
        if root.name != runtimes.identity(data):
            runtimes.fail("controller_corrupt", "Controller runtime identity is invalid.")
        return root, data
    if os.path.lexists(record):
        data = runtimes.descriptor(read(record))
        return prefix / "runtimes" / runtimes.identity(data), data
    return None


def bind_controller(prefix, data):
    root = prefix / "runtimes" / runtimes.identity(data)
    runtimes.verify(root, data, base)
    # The symbolic link is authoritative. A separate intent record repairs a first-install interruption.
    write(prefix / "control/runtime.json", data)
    temporary = prefix / "control" / f".python-{uuid4().hex}"
    try:
        temporary.symlink_to("../runtimes/" + root.name + "/python/bin/python3.12")
        os.replace(temporary, prefix / "control/python")
        base._sync_directory(prefix / "control")
    finally:
        temporary.unlink(missing_ok=True)


def references(prefix):
    result = {}
    for release in (prefix / "releases").iterdir():
        base._owned_directory(release)
        if not base._CANDIDATE.fullmatch(release.name):
            runtimes.fail("installation_invalid", "Unknown release directory blocks runtime cleanup.")
        if not os.path.lexists(release / REFERENCE):
            runtimes.fail("installation_invalid", "A release is missing its runtime reference.")
        root, data = reference(prefix, release)
        result[root.name] = data
    controller = controller_reference(prefix)
    if controller is not None:
        result[controller[0].name] = controller[1]
    return result


@contextmanager
def lease(root, *, exclusive=False, application=False):
    base._owned_directory(root)
    path = root / (".app-lease" if application else ".lease")
    base._owned_file(path)
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            runtimes.fail("runtime_busy", "Runtime is in use by a running managed command.",
                          "Let the command finish, then retry cleanup or release removal.")
        yield fd
    finally:
        os.close(fd)



def discard(prefix, path):
    """Journal deletion, then atomically detach only a known managed resource."""
    token = uuid4().hex
    marker = prefix / "trash" / (token + ".json")
    value = {"format": 1, "path": path.relative_to(prefix).as_posix()}
    write(marker, value)
    target = prefix / "trash" / token
    path.rename(target)
    base._sync_directory(path.parent)
    shutil.rmtree(target)
    marker.unlink()
    base._sync_directory(marker.parent)

@contextmanager
def installation_attempt(prefix):
    base._validate_ancestors(prefix)
    # Reject workspace collisions before creating missing parents.
    if not os.path.lexists(prefix):
        check_prefix_collisions(prefix)
    base._validate_ancestors(prefix, create_missing=True)
    fd = os.open(prefix.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Serialize initial publication and cleanup without leaving a separate
        # lock file behind for a rejected or failed fresh install.
        fcntl.flock(fd, fcntl.LOCK_EX)
        fresh = not os.path.lexists(prefix)
        initialize(prefix)
        with ExitStack() as locks:
            try:
                locks.enter_context(base._locked(prefix))
                yield
            except Exception:
                if fresh:
                    shutil.rmtree(prefix)
                    base._sync_directory(prefix.parent)
                raise
    finally:
        os.close(fd)


def install(bundle, digest, prefix, *, public=False, replace_public=False, yes=False, output=None,
            fix_launchers=False, repair_report=None):
    bundle, prefix = base._canonical(bundle), base._canonical(prefix)
    try:
        data = base.verify_bundle(bundle, digest)
    except (OSError, ValueError) as error:
        runtimes.fail("bundle_integrity_failed", str(error), "Restore the exact sealed offline bundle and its trusted SHA-256.")
    if data["format"] != 4:
        runtimes.fail("bundle_incompatible", "DIST-1 requires a format-4 private-runtime offline bundle.")
    host(json.loads((bundle / "target.json").read_text()))
    runtime = runtimes.descriptor(json.loads((bundle / "runtime.json").read_text()))
    if bundle.is_relative_to(prefix) or prefix.is_relative_to(bundle):
        runtimes.fail("prefix_conflict", f"Requested prefix {prefix} conflicts with bundle path {bundle}: "
                      "bundle and installation prefix must not contain one another.",
                      "Keep the sealed bundle and choose a separate dedicated installation prefix.")
    repaired = []
    if fix_launchers and public_directory_issue(Path.home()) is not None:
        planned_repair = (Path.home() / ".local",)
        base._validate_ancestors(prefix, planned_repair=planned_repair)
        if os.path.lexists(prefix):
            validate(prefix, planned_repair=planned_repair)
        else:
            check_prefix_collisions(prefix)
        repaired = repair_launcher_permissions(prefix, replace=replace_public, yes=yes, report=repair_report)
    plan = public_plan(prefix, replace=replace_public, yes=yes) if public or fix_launchers else None
    with installation_attempt(prefix):
        validate(prefix)
        base._active(prefix)
        base._publish_alias(prefix / "bin", "cerebro", "cerebro-next")
        base._publish_alias(prefix / "bin", "cerebro-manage", "cerebro-next-manage")
        with tempfile.TemporaryDirectory(prefix=".dist-bundle-", dir=prefix) as temporary:
            write(Path(temporary) / ".dist-stage.json", {"format": 1, "prefix": str(prefix), "kind": "bundle"})
            snapshot = Path(temporary) / "bundle"
            shutil.copytree(bundle, snapshot, symlinks=True, copy_function=base._copy_regular)
            if base.verify_bundle(snapshot, digest) != data:
                runtimes.fail("bundle_changed", "Offline bundle changed during installation.")
            python = runtimes.install(prefix, snapshot / "runtime" / runtime["archive"], runtime, base)
            root = python.parent.parent.parent
            release = prefix / "releases" / data["candidate"]
            if os.path.lexists(release):
                if not os.path.lexists(release / "installed.json"):
                    runtimes.fail("recovery_required", "An interrupted release needs recovery.",
                                  "Run recover with this offline controller, then retry the same install command.")
                _, receipt = base._release(prefix, release.name)
                if receipt["sha256"] != digest or reference(prefix, release)[1] != runtime:
                    runtimes.fail("release_conflict", "Candidate identity already has a different installed payload.")
                base._probe(release / "venv/bin/python", data["version"])
            else:
                release.mkdir(mode=0o700)
                write(release / REFERENCE, runtime)
                write(release / TRANSACTION, {"format": 1, "candidate": release.name, "runtime": runtimes.identity(runtime)})
                try:
                    base._prepare_release(snapshot, digest, data, release, interpreter=python, output=output)
                    runtimes.verify(root, runtime, base)
                    write(release / "application-inventory.json", application_inventory(release))
                except BaseException:
                    # Do not touch the old selection or its runtime on any failed upgrade.
                    discard(prefix, release)
                    raise
            bind_controller(prefix, runtime)
            publish_controller(prefix, snapshot, release.name)
        publication = publish_public(prefix, plan) if plan is not None else nullcontext()
        with publication:
            activate(prefix, release.name)
    result = status(prefix)
    if fix_launchers:
        result["launcher_permissions_repaired"] = repaired
    return result


def activation_history(prefix):
    path = prefix / "activation-history.json"
    value = read(path) if os.path.lexists(path) else {"format": 1, "transitions": []}
    if (set(value) != {"format", "transitions"} or value["format"] != 1
            or not isinstance(value["transitions"], list) or len(value["transitions"]) > 100):
        runtimes.fail("state_invalid", "Invalid application activation history.")
    for transition in value["transitions"]:
        if (not isinstance(transition, dict) or set(transition) != {"from", "to"}
                or any(item is not None and (not isinstance(item, str) or not base._CANDIDATE.fullmatch(item))
                       for item in transition.values())):
            runtimes.fail("state_invalid", "Invalid application activation transition.")
    return value


def activate(prefix, candidate):
    current = base._active(prefix)
    history = activation_history(prefix)
    if current != candidate:
        history["transitions"] = (history["transitions"] + [{"from": current, "to": candidate}])[-100:]
        # Intent precedes selection. The actual current symlink remains authoritative.
        write(prefix / "activation-history.json", history)
    try:
        base._activate(prefix, candidate)
    except BaseException:
        # Replacement can precede a failed fsync. Restore the prior selection,
        # while retaining both complete releases for explicit inspection/retry.
        if base._active(prefix) != current:
            try:
                if current is None:
                    (prefix / "current").unlink(missing_ok=True)
                    base._sync_directory(prefix)
                else:
                    base._activate(prefix, current)
            except OSError:
                if base._active(prefix) != current:
                    runtimes.fail("activation_recovery_required", "Activation and restoration failed; inspect retained selections.")
        raise


def previous_candidate(prefix):
    current = base._active(prefix)
    if current:
        for transition in reversed(activation_history(prefix)["transitions"]):
            previous = transition["from"]
            if (transition["to"] == current and previous and previous != current
                    and (prefix / "releases" / previous / "installed.json").is_file()):
                return previous
    return None


def status(prefix):
    prefix = base._canonical(prefix)
    workspace = validate(prefix)
    with base._locked(prefix):
        refs = references(prefix)
        active = base._active(prefix)
        ready = sorted(path.name for path in (prefix / "releases").iterdir() if (path / "installed.json").is_file())
        return {"prefix": str(prefix), "workspace": str(workspace) if workspace is not None else None, "active": active,
                "active_version": base._release(prefix, active)[1]["version"] if active else None,
                "installed": ready, "rollback_candidates": [name for name in ready if name != active],
                "runtime_references": sorted(refs), "launcher": str(prefix / "bin/cerebro-next"),
                "manager": str(prefix / "bin/cerebro-next-manage"),
                "controller_ready": (prefix / "control/python").exists(), "previous": previous_candidate(prefix)}


def rollback(prefix, candidate=None):
    prefix = base._canonical(prefix)
    validate(prefix)
    with base._locked(prefix):
        candidate = candidate or previous_candidate(prefix)
        if candidate is None:
            runtimes.fail("rollback_unavailable", "No previous retained application selection is recorded.",
                          "Use status to inspect retained releases; explicit --candidate remains available.")
        release, receipt = base._release(prefix, candidate)
        root, data = reference(prefix, release)
        runtimes.verify(root, data, base)
        runtimes.probe(root, data)
        base._probe(release / "venv/bin/python", receipt["version"])
        bind_controller(prefix, data)
        activate(prefix, candidate)
    return status(prefix)


def remove_release(prefix, candidate):
    prefix = base._canonical(prefix)
    validate(prefix)
    with base._locked(prefix):
        if base._active(prefix) == candidate:
            runtimes.fail("release_in_use", "Cannot remove the active release.", "Activate another verified release first.")
        release, _ = base._release(prefix, candidate)
        if not removable(release):
            runtimes.fail("unmanaged_content", "Legacy release has no ownership inventory; retain it for manual inspection.")
        root, _ = reference(prefix, release)
        with lease(root, exclusive=True, application=True):
            discard(prefix, release)
    return status(prefix)


def garbage_collect(prefix, *, apply=False):
    prefix = base._canonical(prefix)
    validate(prefix)
    removed, eligible = [], []
    with base._locked(prefix):
        refs = references(prefix)
        for root in sorted((prefix / "runtimes").iterdir()):
            if root.name.startswith(".staging-"):
                continue
            base._owned_directory(root)
            data = runtimes.descriptor(read(root / "runtime.json")["runtime"])
            if root.name != runtimes.identity(data):
                runtimes.fail("installation_invalid", "Unexpected runtime directory identity.")
            if root.name not in refs:
                runtimes.verify(root, data, base)
                eligible.append(root.name)
                if apply:
                    with lease(root, exclusive=True):
                        discard(prefix, root)
                    removed.append(root.name)
    return {"eligible": eligible, "removed": removed, "protected": sorted(refs)}



def verify_runtimes(prefix):
    prefix = base._canonical(prefix)
    validate(prefix)
    verified = []
    with base._locked(prefix):
        references(prefix)
        for root in sorted((prefix / "runtimes").iterdir()):
            if root.name.startswith(".staging-"):
                continue
            data = runtimes.descriptor(read(root / "runtime.json")["runtime"])
            if root.name != runtimes.identity(data):
                runtimes.fail("installation_invalid", "Unexpected runtime identity.")
            runtimes.verify(root, data, base)
            runtimes.probe(root, data)
            verified.append(root.name)
    return {"verified": verified}

def recover(prefix):
    prefix = base._canonical(prefix)
    validate(prefix)
    removed = []
    with base._locked(prefix):
        active = base._active(prefix)
        for marker in sorted((prefix / "trash").glob("*.json")):
            record = read(marker)
            relative = Path(record.get("path", ""))
            if (record.keys() != {"format", "path"} or record["format"] != 1
                    or len(relative.parts) != 2 or relative.parts[0] not in {"releases", "runtimes"}
                    or relative.parts[1].startswith(".") or marker.stem != marker.stem.lower()
                    or len(marker.stem) != 32 or any(c not in "0123456789abcdef" for c in marker.stem)):
                runtimes.fail("state_invalid", "Invalid deletion journal; recovery refused.")
            target = prefix / "trash" / marker.stem
            if os.path.lexists(target):
                base._owned_directory(target)
                shutil.rmtree(target)
            # If rename never happened, preserve the original resource and cancel its deletion.
            marker.unlink()
            removed.append(str(relative))
        for directory in prefix.glob(".dist-bundle-*"):
            base._owned_directory(directory)
            if read(directory / ".dist-stage.json") != {"format": 1, "prefix": str(prefix), "kind": "bundle"}:
                runtimes.fail("state_invalid", "Unrecognized offline snapshot staging directory.")
            shutil.rmtree(directory)
            removed.append(directory.name)
        for release in (prefix / "releases").iterdir():
            base._owned_directory(release)
            if not base._CANDIDATE.fullmatch(release.name):
                runtimes.fail("installation_invalid", "Unknown release directory; recovery refused.")
            if not os.path.lexists(release / "installed.json"):
                root, _ = reference(prefix, release)
                marker = read(release / TRANSACTION)
                if marker != {"format": 1, "candidate": release.name, "runtime": root.name} or release.name == active:
                    runtimes.fail("installation_invalid", "Unrecognized interrupted release; recovery refused.")
                with lease(root, exclusive=True, application=True):
                    discard(prefix, release)
                removed.append(release.name)
        for root in (prefix / "runtimes").glob(".staging-*"):
            base._owned_directory(root)
            marker = read(root / ".dist-stage.json")
            if marker.keys() != {"format", "runtime"} or marker["format"] != 1:
                runtimes.fail("installation_invalid", "Unrecognized runtime staging directory.")
            runtimes.descriptor(marker["runtime"])
            shutil.rmtree(root)
            removed.append(root.name)
        controller = controller_reference(prefix)
        if controller is not None and not os.path.lexists(prefix / "control/python"):
            bind_controller(prefix, controller[1])
            removed.append("repaired-controller-link")
    return {"recovered": removed}


def uninstall(prefix):
    prefix = base._canonical(prefix)
    validate(prefix)
    with base._locked(prefix):
        references(prefix)  # Validate every reference before removing any release.
        all_releases = list((prefix / "releases").iterdir())
        releases = [release for release in all_releases if removable(release)]
        retained = [release.name for release in all_releases if release not in releases]
        # Acquire every lease before changing selection, so a busy runtime leaves state untouched.
        with ExitStack() as stack:
            roots = {reference(prefix, release)[0] for release in all_releases}
            for root in sorted(roots):
                stack.enter_context(lease(root, exclusive=True, application=True))
            (prefix / "current").unlink(missing_ok=True)
            base._sync_directory(prefix)
            for release in releases:
                discard(prefix, release)
            removed, launcher_issue = remove_public_launchers(prefix)
    result = garbage_collect(prefix, apply=True)
    return {**status(prefix), "runtime_cleanup": result, "controller_retained": True, "legacy_releases_retained": retained,
            "public_launchers_removed": removed, "launcher_cleanup_issue": launcher_issue}


def launch(prefix, arguments):
    prefix = base._canonical(prefix)
    validate(prefix, check_workspace=base._uses_managed_workspace(arguments))
    with base._locked(prefix):
        candidate = base._active(prefix)
        if candidate is None:
            runtimes.fail("not_installed", "No active application release.", "Install a verified offline bundle.")
        release, _ = base._release(prefix, candidate)
        root, _ = reference(prefix, release)
        with lease(root) as fd, lease(root, application=True) as app_fd:
            os.set_inheritable(fd, True)
            os.set_inheritable(app_fd, True)
            os.execve(str(release / "venv/bin/python"),
                      [str(release / "venv/bin/python"), "-I", "-B", str(release / "next_install.py"),
                       "_launch", str(prefix), *arguments], runtimes.environment())



def default_prefix(home):
    current = home / ".cerebro/app"
    locations = (current, home / ".local/share/cerebro-next-private", home / ".cerebro-next-private")
    retained = [path for path in locations if os.path.lexists(path)]
    if len(retained) > 1:
        runtimes.fail("prefix_conflict", f"Conflicting installation locations: {', '.join(map(str, retained))}.",
                      "Use --prefix to select the existing installation explicitly.")
    return retained[0] if retained else current


def public_directory_issue(home):
    path = home / ".local/bin/cerebro"
    base._canonical(path.parent)
    try:
        base._validate_ancestors(path)
    except base.GroupWritableAncestor as error:
        return str(error)
    return None


def registration_issue(home, prefix, *, replace=False):
    issue = public_directory_issue(home)
    if issue is None and not replace:
        try:
            public_plan(prefix)
        except runtimes.LifecycleError as error:
            if error.code not in {"public_launcher_conflict", "migration_authorization_required"}:
                raise
            return str(error)
    return issue


def absolute_path_entries():
    # Relative entries are interpreted in the caller's directory, which the
    # signed bootstrap does not share. Only report ready before such an entry.
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not os.path.isabs(entry):
            break
        yield entry


def trusted_system_bin(directory):
    if str(directory) not in SYSTEM_BINS:
        return None
    try:
        canonical = directory.resolve(strict=True)
        if canonical != directory and (directory, canonical) != (Path("/bin"), Path("/usr/bin")):
            return None
        if canonical != directory and directory.lstat().st_uid != 0:
            return None
        for part in (canonical, *canonical.parents):
            info = part.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                return None
        return canonical
    except OSError:
        return None


def system_launcher(target):
    return (
        "#!/bin/sh\n"
        f'if [ "$(/usr/bin/id -ru)" = {os.getuid()} ] && [ "$(/usr/bin/id -u)" = {os.getuid()} ] &&\n'
        f'   [ "$(/usr/bin/id -rg)" = {os.getgid()} ] && [ "$(/usr/bin/id -g)" = {os.getgid()} ]; then\n'
        f'    exec {shlex.quote(str(target))} "$@"\n'
        "fi\n"
        "echo 'This Cerebro launcher requires the installing user without elevated privileges.' >&2\n"
        "exit 1\n"
    )


def is_system_launcher(path, target):
    if not os.getuid() or trusted_system_bin(path.parent) is None:
        return False
    expected = system_launcher(target).encode()
    try:
        info = path.lstat()
        return (stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and stat.S_IMODE(info.st_mode) == 0o755
                and info.st_size == len(expected) and path.read_bytes() == expected)
    except OSError:
        return False


def selected_launchers():
    search = os.pathsep.join(absolute_path_entries())
    return {name: shutil.which(name, path=search) if search else None for name in SHORT_NAMES}


def launchers_on_path(private_bin):
    available = set()
    public_bin = Path.home() / ".local/bin"
    for name, found in selected_launchers().items():
        if found is None:
            continue
        if Path(found) == private_bin / name or is_system_launcher(Path(found), private_bin / name):
            available.add(name)
        elif Path(found) == public_bin / name:
            try:
                if public_directory_issue(Path.home()) is None and base._managed_link(Path(found), private_bin / name):
                    available.add(name)
            except (OSError, ValueError):
                continue
    return available


def activate_system_launchers(private_bin):
    recovery = f"Private installation is available at {private_bin}. Resolve the activation issue and retry."
    available = launchers_on_path(private_bin)
    for name, selected in selected_launchers().items():
        if selected and name not in available:
            runtimes.fail("cli_activation_failed", f"Command conflict on PATH: {selected}", recovery)
    if os.getuid() == 0 or os.getuid() != os.geteuid() or os.getgid() != os.getegid():
        runtimes.fail("cli_activation_failed", "System launcher setup requires an ordinary user.", recovery)
    directory = next((trusted for entry in absolute_path_entries()
                      if (trusted := trusted_system_bin(Path(entry))) is not None), None)
    if directory is None:
        runtimes.fail("cli_activation_failed", "No trusted system launcher directory on PATH.", recovery)
    for name in SHORT_NAMES:
        if os.path.lexists(directory / name):
            runtimes.fail("cli_activation_failed", f"System launcher path already exists: {directory / name}", recovery)
    try:
        subprocess.run(["/usr/bin/sudo", "-u", "root", "--", "/bin/sh", "-c", PUBLISH_SYSTEM, "cerebro-launchers",
                        str(directory), *(system_launcher(private_bin / name) for name in SHORT_NAMES)], check=True)
    except OSError as error:
        runtimes.fail("cli_activation_failed", f"Could not run sudo: {error.strerror}", recovery)
    except subprocess.CalledProcessError as error:
        runtimes.fail("cli_activation_failed",
                      f"sudo did not publish both system launchers (exit status {error.returncode}).", recovery)
    available = launchers_on_path(private_bin)
    if available != set(SHORT_NAMES):
        runtimes.fail("cli_activation_failed", "PATH does not select both launchers for this installation.", recovery)
    return available, directory


def activation_command(private_bin):
    names = ("cerebro", "cerebro-manage")
    fish = Path(os.environ.get("SHELL", "")).name == "fish"
    if os.pathsep in str(private_bin):
        if fish:
            return "; ".join(
                "function " + name + "; '" + str(private_bin / name).replace("\\", "\\\\").replace("'", "\\'")
                + "' $argv; end" for name in names
            )
        return "; ".join(f"alias {name}={shlex.quote(shlex.quote(str(private_bin / name)))}" for name in names)
    if fish:
        escaped = str(private_bin).replace("\\", "\\\\").replace("'", "\\'")
        return f"set -gx PATH '{escaped}' $PATH"
    return f"export PATH={shlex.quote(str(private_bin))}${{PATH:+:$PATH}}"


class LifecycleParser(argparse.ArgumentParser):
    def error(self, message):
        runtimes.fail("invalid_arguments", message, "Use --help for the offline lifecycle command syntax.")

def main():
    os.umask(0o077)
    parser = LifecycleParser(prog="cerebro-manage", description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("install", "upgrade", "status", "rollback", "remove-release", "gc", "recover", "uninstall", "verify-runtimes"):
        command = actions.add_parser(action)
        command.add_argument("--prefix", type=Path)
        command.add_argument("--human", action="store_true", help="Show a concise user-facing result instead of JSON.")
        if action not in {"install", "upgrade"}:
            command.add_argument("--sha256", help=argparse.SUPPRESS)  # Verified by the offline bundle dispatcher.
        if action in {"install", "upgrade"}:
            command.add_argument("--bundle", type=Path, required=True)
            command.add_argument("--sha256", required=True)
            command.add_argument("--public", action="store_true", help="Publish user commands in a verified launcher directory.")
            command.add_argument("--activate-path", action="store_true", help=argparse.SUPPRESS)
            command.add_argument("--replace-public-launcher", action="store_true")
            command.add_argument("--fix-launcher-permissions", action="store_true",
                                 help="Allow removal of group write from verified user-owned ~/.local and ~/.local/bin.")
            command.add_argument("--yes", "-y", action="store_true")
            command.add_argument("--verbose", action="store_true", help="Show dependency installation diagnostics.")
        if action in {"rollback", "remove-release"}:
            command.add_argument("--candidate", required=action == "remove-release")
        if action == "gc":
            command.add_argument("--apply", action="store_true")
    stack = ExitStack()
    diagnostic_path = None
    diagnostic = None
    args = None
    existing_installation = False
    permissions_repaired = []
    try:
        running_runtime = Path(sys.base_prefix).parent
        if running_runtime.parent.name == "runtimes":
            stack.enter_context(lease(running_runtime))
        if sys.argv[1:2] == ["_launch"]:
            launch(Path(sys.argv[2]), sys.argv[3:])
            return 0
        args = parser.parse_args()
        installing = args.action in {"install", "upgrade"}
        if args.prefix is None:
            args.prefix = default_prefix(Path.home())
        if installing:
            args.prefix = base._canonical(args.prefix)
            existing_installation = os.path.lexists(args.prefix / MARKER)
            if args.action == "upgrade" and not args.prefix.exists():
                runtimes.fail("not_installed", "Use install for a fresh installation.")
            if args.human:
                descriptor, diagnostic_path = tempfile.mkstemp(prefix="cerebro-dependencies-", suffix=".log")
                diagnostic = stack.enter_context(os.fdopen(descriptor, "w+b"))
            public = args.public or args.fix_launcher_permissions
            launcher_issue = None
            if public and not args.fix_launcher_permissions:
                launcher_issue = registration_issue(Path.home(), args.prefix, replace=args.replace_public_launcher)
            register = public and launcher_issue is None
            if launcher_issue and args.replace_public_launcher:
                runtimes.fail("unsafe_installation_ancestor", launcher_issue,
                              "Use the private installation launcher without --replace-public-launcher.")
            result = install(args.bundle, args.sha256, args.prefix, public=register,
                             replace_public=args.replace_public_launcher, yes=args.yes, output=diagnostic,
                             fix_launchers=args.fix_launcher_permissions, repair_report=permissions_repaired)
            private_bin = args.prefix / "bin"
            registered_bin = Path.home() / ".local/bin" if register else private_bin
            available = launchers_on_path(private_bin)
            if diagnostic:
                if args.verbose:
                    diagnostic.seek(0)
                    shutil.copyfileobj(diagnostic, sys.stderr.buffer)
                os.unlink(diagnostic_path)
                diagnostic_path = None
            if args.activate_path and platform.machine() == "x86_64" and available != set(SHORT_NAMES):
                available, registered_bin = activate_system_launchers(private_bin)
            private_launcher = private_bin / "cerebro"
            result.update(cerebro_on_path="cerebro" in available, private_launcher=str(private_launcher))
            if public and not args.human:
                result.update(cli_directory=str(registered_bin),
                              cli_activation=None if len(available) == 2 else activation_command(private_bin),
                              fallback_reason=None, registration_issue=launcher_issue)
        elif args.action == "rollback":
            result = rollback(args.prefix, args.candidate)
        elif args.action == "remove-release":
            result = remove_release(args.prefix, args.candidate)
        elif args.action == "gc":
            result = garbage_collect(args.prefix, apply=args.apply)
        else:
            result = {"status": status, "recover": recover, "uninstall": uninstall, "verify-runtimes": verify_runtimes}[args.action](args.prefix)
        if args.human:
            active = result.get("active")
            if args.action == "status":
                print("Application installed." if active else "Application is not installed.")
            else:
                print("Application installed." if active else "Operation complete.")
            if args.action == "uninstall":
                print("Workspace data, skills, integrations and the recovery manager were preserved.")
                if result["launcher_cleanup_issue"]:
                    print(f"Public launcher cleanup skipped: {result['launcher_cleanup_issue']}")
                print(f"Recovery manager: {shlex.quote(str(args.prefix / 'bin/cerebro-manage'))}")
                if result.get("legacy_releases_retained"):
                    print("Older application resources were retained for safety; inspect status before manual cleanup.")
            elif args.action in {"install", "upgrade"}:
                print(f"Installation directory: {args.prefix}")
                for directory in result.get("launcher_permissions_repaired", []):
                    print(f"Removed group write permission: {directory}")
                if launcher_issue:
                    print(f"Public launchers were not registered: {launcher_issue}")
                if "cerebro" in available:
                    print("Use cerebro --version or cerebro --help.")
                else:
                    print("The short command 'cerebro' is not active for this installation on the current PATH.")
                    print(f"Run {shlex.quote(str(private_launcher))} --version")
                if "cerebro-manage" not in available:
                    print(f"Manage with {shlex.quote(str(private_bin / 'cerebro-manage'))} status")
            elif args.action == "status":
                print("Previous application available for rollback." if result.get("previous") else "No automatic rollback target recorded.")
        else:
            print(json.dumps({"ok": True, "result": result}, sort_keys=True))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, subprocess.SubprocessError, tarfile.TarError) as error:
        recovery = "Run status and recover from the verified offline bundle, then retry."
        if args and args.action in {"install", "upgrade"} and not existing_installation:
            recovery = "Correct the reported installation problem, then retry the install command."
        details = {"code": getattr(error, "code", "lifecycle_failed"), "message": str(error),
                   "recovery": getattr(error, "recovery", None) or recovery}
        if permissions_repaired:
            details["launcher_permissions_repaired"] = permissions_repaired
        if args and args.human:
            print(f"{details['message']} ({details['code']})\n{details['recovery']}", file=sys.stderr)
            for directory in permissions_repaired:
                print(f"Removed group write permission: {directory}", file=sys.stderr)
            if diagnostic_path:
                print(f"Dependency diagnostic log: {diagnostic_path}", file=sys.stderr)
                if diagnostic and args.verbose:
                    diagnostic.seek(0)
                    shutil.copyfileobj(diagnostic, sys.stderr.buffer)
        else:
            print(json.dumps({"ok": False, "error": details}, sort_keys=True), file=sys.stderr)
        return 1
    finally:
        stack.close()


if __name__ == "__main__":
    raise SystemExit(main())
