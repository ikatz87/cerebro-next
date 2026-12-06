"""Install a Cerebro CLI bundle without root, a package index, or systemd."""

import argparse
from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import runpy
import json
import re
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from uuid import uuid4
try:
    import venv
except ModuleNotFoundError:
    venv = None


# An isolated Python does not add the installer directory to sys.path.
_layout_path = Path(__file__).resolve().with_name("install_layout.py")
if not _layout_path.is_file():
    _layout_path = Path(__file__).resolve().parents[1] / "cerebro/install_layout.py"
if not _layout_path.is_file():
    sys.exit("CLI installation failed: missing install_layout.py. Use a complete Cerebro bundle.")
layout = SimpleNamespace(**runpy.run_path(str(_layout_path)))


def _validate_directory(path: Path, info: os.stat_result) -> None:
    """Require a stable directory namespace against changes by other users."""
    if stat.S_ISLNK(info.st_mode):
        raise ValueError(f"Symbolic link paths are unsupported: {path}")
    trusted_sticky = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.getuid())
            or info.st_mode & 0o022 and not trusted_sticky):
        raise ValueError(
            "Destination ancestors must be directories owned by you or root and not writable by other users "
            f"(except root-owned sticky directories): {path}"
        )


def validate_path(path: Path) -> None:
    """Reject ambiguous paths and unsafe existing ancestors before any writes."""
    if not path.is_absolute() or ".." in path.parts or "\n" in str(path) or "\r" in str(path):
        raise ValueError(f"An absolute path without traversal or newlines is required: {path}")
    for candidate in (path, *path.parents):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        _validate_directory(candidate, info)


def create_private_directory(path: Path) -> None:
    """Create and revalidate each component before descending into it."""
    for candidate in reversed((path, *path.parents)):
        try:
            candidate.mkdir(mode=0o700)
        except FileExistsError:
            pass
        _validate_directory(candidate, candidate.lstat())


def _version(value: str) -> tuple[int, int, int, bool, int]:
    """Order Alpha builds before the corresponding stable release."""
    match = re.fullmatch(layout.ENGINE_VERSION, value)
    if match is None:
        raise ValueError(f"Unsupported release version (expected major.minor.patch or major.minor.patchaN): {value}")
    major, minor, patch, alpha = match.groups()
    return int(major), int(minor), int(patch), alpha is None, int(alpha or "0")


def _artifact_digest(path: Path) -> str:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"Runtime artifact must be a regular file: {path.name}")
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _release_digest(wheel: Path, requirements: Path) -> str:
    identity = f"{_artifact_digest(wheel)}:{_artifact_digest(requirements)}"
    return hashlib.sha256(identity.encode("ascii")).hexdigest()


def _launcher_content(prefix: Path) -> str:
    return (
        "#!/bin/sh\n# Cerebro user CLI launcher v1\n"
        "unset CEREBRO_SKILLS_DIR\n"
        f"export CEREBRO_HOME={shlex.quote(str(prefix))}\n"
        f"exec {shlex.quote(str(prefix / 'bin/python'))} -I -B -m cerebro \"$@\"\n"
    )


def _run(prefix: Path, *arguments: str) -> subprocess.CompletedProcess:
    environment = {**os.environ, "CEREBRO_HOME": str(prefix)}
    environment.pop("CEREBRO_SKILLS_DIR", None)
    return subprocess.run(
        [str(prefix / "bin/python"), "-I", "-B", "-m", "cerebro", *arguments],
        check=True, cwd=prefix.parent, env=environment, capture_output=True, text=True,
    )


def _inventory(prefix: Path) -> dict[str, str]:
    """Record only files created in this fresh runtime, without profile metadata."""
    result = {}
    for root, directories, files in os.walk(prefix, followlinks=False):
        for name in (*directories, *files):
            path = Path(root) / name
            if name == "cerebro-install.json":
                continue
            if not path.is_symlink():
                path.chmod(path.stat().st_mode & ~0o022)
            kind = "link" if path.is_symlink() else "directory" if path.is_dir() else "file"
            result[str(path.relative_to(prefix))] = kind
    return result


def _validate_destination(prefix: Path, bin_dir: Path) -> None:
    if sys.platform != "linux" or sys.version_info < (3, 12):
        raise ValueError("Cerebro requires Linux and Python 3.12 or later.")
    if os.getuid() != os.geteuid() or os.geteuid() == 0:
        raise ValueError("Run the CLI installer as an ordinary user, without sudo.")
    for path in (prefix, bin_dir):
        validate_path(path)
    if prefix == Path("/") or prefix == bin_dir or prefix in bin_dir.parents or bin_dir in prefix.parents:
        raise ValueError("The command directory must be outside the installation prefix.")


@contextmanager
def _installation_lock(prefix: Path):
    create_private_directory(prefix.parent)
    lock = prefix.parent / f".{prefix.name}-install.lock"
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise ValueError("Unsafe Engine installation lock; no installation changed.")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Another installation or removal is in progress. Retry when it finishes.") from exc
        yield
    finally:
        os.close(fd)


@contextmanager
def _command_lock(bin_dir: Path):
    """Serialize initial publication even when two prefixes share a command directory."""
    fd = os.open(bin_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(f"Another installer is publishing launchers in {bin_dir}. Retry shortly.") from exc
        yield
    finally:
        os.close(fd)


def _exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _owned_directory(path: Path) -> None:
    info = path.lstat()
    _validate_directory(path, info)
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError(f"Installation directory must be owned by you: {path}")


def _legacy_installation(prefix: Path, launcher: Path) -> dict:
    try:
        _owned_directory(prefix)
        text = layout.trusted_text(launcher)
        layout.trusted_text(prefix / "pyvenv.cfg")
        record = layout.record(prefix / layout.RECEIPT)
        legacy_launcher = _launcher_content(prefix)
        if (text not in (legacy_launcher, legacy_launcher.replace(" -I -B -m", " -I -m"))
                or record.get("application") != "cerebro-engine" or type(record.get("layout")) is not int
                or record["layout"] != 1
                or record.get("prefix") != str(prefix) or record.get("launcher") != str(launcher)):
            raise ValueError("The flat installation receipt does not match its launcher.")
    except (OSError, ValueError) as exc:
        raise ValueError(f"Unverified targets must not already exist; existing files were preserved. {exc}") from exc
    if "entries" in record:
        preview = json.loads(_run(prefix, "uninstall", "--dry-run").stdout)
        if preview.get("targets") != {"application": str(prefix), "launcher": str(launcher)}:
            raise ValueError("The existing installation could not be verified.")
    record["version"] = _run(prefix, "--version").stdout.strip().removeprefix("Cerebro ")
    _version(record["version"])
    return record


def _launchers(prefix: Path, bin_dir: Path, legacy: dict | None) -> tuple[Path, ...]:
    """Check both public names before installing; return launchers to publish."""
    changes = []
    for name in ("cerebro-workspace", "cerebro"):
        path = bin_dir / name
        if _exists(path):
            try:
                text = layout.trusted_text(path)
            except (OSError, ValueError) as exc:
                raise ValueError(f"Unverified targets must not already exist: {path}; existing files were preserved.") from exc
            if text == layout.launcher_content(prefix, name):
                if not os.access(path, os.X_OK):
                    raise ValueError(f"The public launcher is not executable: {path}")
                continue
            if legacy and name == "cerebro":
                old = _launcher_content(prefix)
                if text in (old, old.replace(" -I -B -m", " -I -m")):
                    changes.append(path)
                    continue
            raise ValueError(f"Unverified targets must not already exist: {path}; existing files were preserved.")
        changes.append(path)
    return tuple(changes)


def _prepare_layout(prefix: Path, launcher: Path, legacy: dict | None) -> dict:
    config = {"layout": 2, "prefix": str(prefix), "launcher": str(launcher), "legacy": legacy}
    destination = prefix / layout.MANAGEMENT if legacy else prefix
    with tempfile.TemporaryDirectory(prefix=f".{prefix.name}-layout-", dir=prefix.parent) as temporary:
        root = Path(temporary) / "root"
        root.mkdir(mode=0o700)
        management = root if legacy else root / layout.MANAGEMENT
        management.mkdir(mode=0o700, exist_ok=True)
        layout.publish_record(management / "installation.json", config)
        root.rename(destination)
    return config


def _active_target(prefix: Path) -> str | None:
    try:
        target = os.readlink(prefix / "current")
    except FileNotFoundError:
        return None
    layout.release_path(prefix, target)
    return target


def _managed_installation(prefix: Path, launcher: Path) -> tuple[dict, str | None, dict | None]:
    _owned_directory(prefix)
    _owned_directory(prefix / layout.MANAGEMENT)
    if _exists(prefix / "releases"):
        _owned_directory(prefix / "releases")
    config = layout.configuration(prefix, launcher)
    target = _active_target(prefix)
    if target is None:
        target = "." if config["legacy"] else None
    if target and target != ".":
        _owned_directory(layout.release_path(prefix, target))
    return config, target, layout.release_record(prefix, target, config) if target else None


def _pip(runtime: Path, *arguments: str) -> None:
    subprocess.run(
        [str(runtime / "bin/python"), "-I", "-B", "-m", "pip", "--isolated",
         "--disable-pip-version-check", *arguments],
        check=True, env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
    )


def _check_command(command: Path, *arguments: str, cwd: Path) -> str:
    return subprocess.run(
        [str(command), *arguments], check=True, cwd=cwd, text=True, capture_output=True,
    ).stdout.strip()


def _expect_version(reported: str, version: str) -> None:
    if reported != f"Cerebro {version}":
        raise ValueError(f"Engine version mismatch: expected {version}, received {reported!r}.")


def _verify_runtime(runtime: Path, version: str, *, legacy: bool = False) -> None:
    # Exercise the actual installed entry points. Ignore injected Python paths
    # and legacy skills even for the console scripts during the staging probe.
    environment = {**os.environ, "PYTHONSAFEPATH": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    for name in ("PYTHONPATH", "PYTHONHOME", "CEREBRO_SKILLS_DIR"):
        environment.pop(name, None)
    python = runtime / "bin/python"
    subprocess.run(
        [str(python), "-I", "-B", "-c",
         "import sys; from importlib.metadata import distribution; "
         "assert sys.prefix == sys.argv[1]; "
         "dist = distribution('cerebro-engine'); assert dist.version == sys.argv[2]; "
         "assert {'cerebro', 'cerebro-workspace'} <= "
         "{entry.name for entry in dist.entry_points if entry.group == 'console_scripts'}",
         str(runtime), version],
        check=True, cwd=runtime.parent, env=environment, capture_output=True, text=True,
    )
    for name, arguments in (("cerebro", ("--version",)), ("cerebro-workspace", ("--help",))):
        script = str(runtime / "bin" / name)
        # Flat installers could produce an invalid shebang at a path with
        # spaces. The stable auxiliary launcher already uses the interpreter.
        command = [str(python), "-I", "-B", script] if legacy else [script]
        result = subprocess.run(
            [*command, *arguments], check=True, cwd=runtime.parent,
            env=environment, capture_output=True, text=True,
        )
        if name == "cerebro":
            _expect_version(result.stdout.strip(), version)
    _run(runtime, "--help")
    _pip(runtime, "check")


def _verify_release(runtime: Path, receipt: dict, *, legacy: bool = False) -> None:
    if "entries" in receipt:
        fd = os.open(runtime, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            extra = {"current", "releases", layout.MANAGEMENT} if legacy else ()
            layout.verify_entries(fd, receipt["entries"], extra=extra)
        finally:
            os.close(fd)
    _verify_runtime(runtime, receipt["version"], legacy=legacy)


def _verify_public(prefix: Path, launcher: Path, version: str) -> None:
    _expect_version(_check_command(launcher, "--version", cwd=prefix.parent), version)
    _check_command(launcher, "--help", cwd=prefix.parent)
    _check_command(launcher.with_name("cerebro-workspace"), "--help", cwd=prefix.parent)


def _manifest(prefix: Path, launcher: Path, target: str, active: dict, previous: str | None,
              path_records: list) -> dict:
    return {
        **active, "layout": 2, "prefix": str(prefix), "launcher": str(launcher),
        "workspace_launcher": str(launcher.with_name("cerebro-workspace")),
        "release": active.get("release", "legacy"),
        "active_release": target, "previous_release": previous,
        "runtime_prefix": str(layout.release_path(prefix, target)),
        "path_modified": bool(path_records), "path_updates": path_records,
        "path_config_files": [item["file"] for item in path_records],
    }


def _reconciled_manifest(prefix: Path, launcher: Path, target: str, active: dict) -> dict:
    cached = layout.record(prefix / layout.RECEIPT) if _exists(prefix / layout.RECEIPT) else {}
    intent_file = prefix / layout.MANAGEMENT / "activation.json"
    intent = layout.record(intent_file) if _exists(intent_file) else {}
    previous = (
        intent.get("previous") if intent.get("active") == target
        else cached.get("previous_release") if cached.get("active_release") == target else None
    )
    return _manifest(prefix, launcher, target, active, previous,
                     cached.get("path_updates", active.get("path_updates", [])))


def _save_manifest(prefix: Path, record: dict, updates=()) -> None:
    manifest = prefix / layout.RECEIPT
    if not updates and _exists(manifest) and layout.record(manifest) == record:
        return
    applied = []
    publishing = False
    try:
        _append_path_updates(updates, applied)
        if applied:
            records = record["path_updates"] + [{"file": str(path), "block": block}
                                                for path, block, *_ in applied]
            record.update(path_modified=True, path_updates=records,
                          path_config_files=[item["file"] for item in records])
        publishing = True
        layout.publish_record(manifest, record, scratch=prefix / layout.MANAGEMENT)
    except BaseException:
        if not publishing or not _receipt_matches(manifest, record):
            _rollback_path_updates(applied)
        raise


def _receipt_matches(path: Path, record: dict) -> bool:
    try:
        return layout.record(path) == record
    except (OSError, ValueError):
        return False


def _activate(prefix: Path, launcher: Path, target: str, active: dict, previous: str | None,
              updates=(), changes=()) -> None:
    lock = _command_lock(launcher.parent) if changes else nullcontext()
    with lock:
        _activate_locked(prefix, launcher, target, active, previous, updates, changes)


def _activate_locked(prefix: Path, launcher: Path, target: str, active: dict, previous: str | None,
                     updates, changes) -> None:
    scratch = prefix / layout.MANAGEMENT
    pointer = prefix / "current"
    before = _active_target(prefix)
    cached = layout.record(prefix / layout.RECEIPT) if _exists(prefix / layout.RECEIPT) else {}
    path_records = cached.get("path_updates", [])
    manifest = _manifest(prefix, launcher, target, active, previous, path_records)
    created = []
    restore = scratch / ".cerebro-restore"
    restore.unlink(missing_ok=True)
    verified_public = False
    try:
        if previous == "." and before is None:
            layout.select(pointer, ".", scratch)
            before = "."
        if previous == "." and not _exists(scratch / "manager"):
            layout.select(scratch / "manager", target, scratch)
        if before:
            restore.symlink_to(before)
        layout.publish_record(scratch / "activation.json", {"active": target, "previous": previous})
        if before is None or not changes:
            layout.select(pointer, target, scratch)
        for path in changes:
            absent = not _exists(path)
            if not absent and (path != launcher or layout.trusted_text(path) not in (
                    _launcher_content(prefix), _launcher_content(prefix).replace(" -I -B -m", " -I -m"))):
                raise ValueError(f"A public launcher appeared or changed during installation: {path}")
            layout.publish(path, layout.launcher_content(prefix, path.name), mode=0o755)
            if absent:
                created.append(path)
        if _active_target(prefix) != target:
            layout.select(pointer, target, scratch)
        _verify_public(prefix, launcher, active["version"])
        if _active_target(prefix) != target:
            raise ValueError("The active release selection changed unexpectedly.")
        verified_public = True
        _save_manifest(prefix, manifest, updates)
        if layout.record(prefix / layout.RECEIPT) != manifest:
            raise ValueError("The installation receipt could not be verified.")
    except BaseException:
        # Once the verified runtime and its receipt are both published, a
        # signal can arrive before Python returns from the atomic replacement.
        if verified_public and _receipt_matches(prefix / layout.RECEIPT, manifest):
            raise
        if _active_target(prefix) != before:
            if before is None:
                pointer.unlink(missing_ok=True)
            else:
                os.replace(restore, pointer)
        if before is None:
            for path in created:
                path.unlink(missing_ok=True)
        raise
    finally:
        restore.unlink(missing_ok=True)


def _stage(prefix: Path, wheel: Path, requirements: Path, version: str, digest: str) -> tuple[str, dict]:
    releases = prefix / "releases"
    create_private_directory(releases)
    identity = f"{version}-{digest}"
    for candidate in sorted(releases.glob(f"{identity}*")):
        if (not layout.RELEASE_ID.fullmatch(candidate.name)
                or candidate.name != identity and not candidate.name.startswith(f"{identity}-")):
            continue
        _owned_directory(candidate)
        if _exists(candidate / layout.RECEIPT):
            target = f"releases/{candidate.name}"
            record = layout.release_record(prefix, target, {})
            _verify_release(candidate, record)
            return target, record
    target = f"releases/{identity}"
    runtime = prefix / target
    if _exists(runtime):
        # An interrupted installer's child may still be writing there.
        target = f"{target}-{uuid4().hex}"
        runtime = prefix / target
    runtime.mkdir(mode=0o700)
    try:
        if venv is None:
            raise ValueError("Python venv support is required.")
        venv.EnvBuilder(with_pip=True).create(runtime)
        (runtime / "pyvenv.cfg").chmod(0o600)
        _pip(runtime, "install", "--no-cache-dir", "--no-index", "--only-binary=:all:",
             "--require-hashes", "--find-links", str(wheel.parent), "-r", str(requirements))
        if _release_digest(wheel, requirements) != digest:
            raise ValueError("The runtime artifacts changed during installation.")
        _verify_runtime(runtime, version)
        record = {
            "application": "cerebro-engine", "layout": 2, "version": version,
            "release": runtime.name, "prefix": str(runtime), "runtime_artifact_sha256": digest,
            "entries": _inventory(runtime),
        }
        layout.publish_record(runtime / layout.RECEIPT, record, scratch=prefix / layout.MANAGEMENT)
    except KeyboardInterrupt:
        raise
    except Exception:
        if runtime.is_dir() and not _exists(runtime / layout.RECEIPT):
            shutil.rmtree(runtime)
        raise
    return target, record


def install(bundle: Path, prefix: Path, bin_dir: Path, *, path_updates=()) -> str:
    """Stage an offline Engine, then atomically select it."""
    _validate_destination(prefix, bin_dir)
    requirements = bundle / "requirements.txt"
    wheels = bundle / "wheels"
    applications = tuple(wheels.glob("cerebro_engine-*.whl"))
    if not requirements.is_file() or len(applications) != 1:
        raise ValueError("The bundle must contain requirements.txt and wheels/cerebro_engine-*.whl.")
    wheel = applications[0]
    incoming = wheel.name.split("-")[1]
    incoming_version = _version(incoming)
    digest = _release_digest(wheel, requirements)
    launcher = bin_dir / "cerebro"
    with _installation_lock(prefix):
        config = None
        target = None
        active = None
        if _exists(prefix / layout.MANAGEMENT):
            config, target, active = _managed_installation(prefix, launcher)
        elif _exists(prefix) or _exists(launcher):
            active = _legacy_installation(prefix, launcher)
            target = "."
            for name in ("current", "releases"):
                if _exists(prefix / name):
                    raise ValueError(f"Unverified targets: {prefix / name}; existing files were preserved.")
        legacy = config["legacy"] if config else active
        changes = _launchers(prefix, bin_dir, legacy)
        cached = layout.record(prefix / layout.RECEIPT) if _exists(prefix / layout.RECEIPT) else {}
        if changes and cached.get("layout") == 2:
            raise ValueError("Unverified targets: a managed public launcher is missing or has changed.")
        if active:
            previous = active["version"]
            if incoming_version < _version(previous):
                raise ValueError(f"Downgrade rejected: installed {previous}, incoming {incoming}. Use --rollback.")
            if incoming_version == _version(previous):
                installed_digest = active.get("runtime_artifact_sha256")
                if installed_digest != digest:
                    reason = ("the application wheel or pinned requirements differ" if installed_digest
                              else "the installed receipt lacks a runtime artifact fingerprint")
                    raise ValueError(f"Cannot verify an identical Engine at version {incoming}: {reason}. "
                                     "Use a newer release or install into a separate prefix and command directory.")
                if config and target != "." and changes:
                    # Fresh install interrupted between selection and launcher publication.
                    _activate(prefix, launcher, target, active, None, path_updates, changes)
                elif config and not changes:
                    _verify_public(prefix, launcher, previous)
                    _save_manifest(prefix, _reconciled_manifest(prefix, launcher, target, active), path_updates)
                else:
                    _configure_receipt(prefix, path_updates)
                return "already_installed"
        create_private_directory(bin_dir)
        for parent in (prefix.parent, bin_dir):
            _owned_directory(parent)
            if not os.access(parent, os.W_OK | os.X_OK):
                raise PermissionError(f"The installation destination is not writable: {parent}")
        if prefix.exists() and not os.access(prefix, os.W_OK | os.X_OK):
            raise PermissionError(f"The installation destination is not writable: {prefix}")
        if shutil.disk_usage(prefix if prefix.exists() else prefix.parent).free < 24 * 1024 * 1024:
            raise OSError("Insufficient storage for the Engine virtual environment (24 MiB minimum).")
        created_layout = config is None
        fresh = created_layout and legacy is None
        if created_layout:
            _prepare_layout(prefix, launcher, legacy)
        elif target and not changes:
            _save_manifest(prefix, _reconciled_manifest(prefix, launcher, target, active))
        staged = None
        try:
            selected, release = _stage(prefix, wheel, requirements, incoming, digest)
            staged = layout.release_path(prefix, selected)
            _activate(prefix, launcher, selected, release, target, path_updates, changes)
        except KeyboardInterrupt:
            raise
        except Exception:
            if created_layout and _active_target(prefix) is None and (fresh or staged is None):
                if staged is not None:
                    shutil.rmtree(staged)
                if (prefix / "releases").is_dir():
                    (prefix / "releases").rmdir()
                shutil.rmtree(prefix / layout.MANAGEMENT)
                if fresh:
                    prefix.rmdir()
            raise
        return "upgraded" if active else "installed"


def rollback(prefix: Path, bin_dir: Path, release: str) -> str:
    _validate_destination(prefix, bin_dir)
    launcher = bin_dir / "cerebro"
    with _installation_lock(prefix):
        config, target, active = _managed_installation(prefix, launcher)
        if target is None or _launchers(prefix, bin_dir, config["legacy"]):
            raise ValueError("The public launchers are incomplete. Retry the installation first.")
        manifest = _reconciled_manifest(prefix, launcher, target, active)
        selected = manifest["previous_release"] if release == "previous" else (
            "." if release == "legacy" else f"releases/{release}"
        )
        if selected is None:
            raise ValueError("No previous installed release is recorded.")
        runtime = layout.release_path(prefix, selected)
        _owned_directory(runtime)
        candidate = layout.release_record(prefix, selected, config)
        _verify_release(runtime, candidate, legacy=(selected == "."))
        _save_manifest(prefix, manifest)
        if selected == target:
            _verify_public(prefix, launcher, candidate["version"])
        else:
            _activate(prefix, launcher, selected, candidate, target)
        return f'{candidate["version"]} ({candidate.get("release", "legacy")})'


def installation_status(prefix: Path, bin_dir: Path) -> dict:
    """Report the selected release without executing workspace commands."""
    for path in (prefix, bin_dir):
        validate_path(path)
    launcher = bin_dir / "cerebro"
    if _exists(prefix / layout.MANAGEMENT):
        config, target, active = _managed_installation(prefix, launcher)
        changes = _launchers(prefix, bin_dir, config["legacy"])
        manifest = _reconciled_manifest(prefix, launcher, target, active) if active else {}
        releases = prefix / "releases"
        installed = ["legacy"] if config["legacy"] else []
        incomplete = []
        if releases.is_dir():
            for entry in sorted(releases.iterdir()):
                if layout.RELEASE_ID.fullmatch(entry.name) and not entry.is_symlink() and entry.is_dir():
                    collection = installed if (entry / layout.RECEIPT).is_file() else incomplete
                    collection.append(entry.name)
        previous = manifest.get("previous_release")
        return {"version": active["version"] if active else None, "release": manifest.get("release"),
                "previous": "legacy" if previous == "." else Path(previous).name if previous else None,
                "launchers_ready": not changes or (target == "." and launcher.is_file()),
                "installed": installed, "incomplete": incomplete}
    if _exists(prefix) or _exists(launcher):
        active = _legacy_installation(prefix, launcher)
        return {"version": active["version"], "release": "legacy", "previous": None,
                "launchers_ready": True, "installed": ["legacy"], "incomplete": []}
    return {"version": None, "release": None, "previous": None,
            "launchers_ready": False, "installed": [], "incomplete": []}


def _prepare_source(source: Path, temporary: Path) -> Path:
    """Build an ephemeral offline bundle from a checkout using local build wheels."""
    wheels = source / ".artifacts/wheels"
    if not wheels.is_dir():
        raise ValueError("Offline wheels are missing: .artifacts/wheels. Use a prepared Cerebro bundle.")
    bootstrap = temporary / "builder"
    venv.EnvBuilder(with_pip=True).create(bootstrap)
    interpreter = bootstrap / "bin/python"
    subprocess.run(
        [str(interpreter), "-I", "-m", "pip", "--isolated", "install", "--no-index", "--no-cache-dir",
         "--only-binary=:all:", "--find-links", str(wheels), "setuptools==82.0.1", "wheel==0.46.3"],
        check=True, env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
    )
    bundle = temporary / "bundle"
    subprocess.run([str(interpreter), "-I", str(source / "scripts/build_bundle.py"),
                    "--output", str(bundle), "--wheel-source", str(wheels)], check=True)
    return bundle


def _has_path_entry(content: str, bin_dir: Path) -> bool:
    """Recognize literal PATH entries without evaluating shell configuration."""
    for line in content.splitlines():
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            continue
        if words and words[0] == "export":
            words = words[1:]
        if len(words) != 1 or not words[0].startswith("PATH="):
            continue
        for entry in words[0][5:].split(":"):
            expanded = entry.replace("${HOME}", str(Path.home())).replace("$HOME", str(Path.home()))
            if expanded.startswith("~/"):
                expanded = str(Path.home()) + expanded[1:]
            if expanded == str(bin_dir):
                return True
    return False


def _path_updates(bin_dir: Path) -> list[tuple[Path, str]]:
    """Validate every shell destination before installing or changing any file."""
    if str(bin_dir) in os.environ.get("PATH", "").split(os.pathsep):
        return []
    quoted = shlex.quote(str(bin_dir))
    block = ("\n# Cerebro CLI PATH\n"
             f'case ":$PATH:" in\n    *:{quoted}:*) ;;\n'
             f'    *) export PATH={quoted}:"$PATH" ;;\nesac\n')
    shell = Path(os.environ.get("SHELL", "/bin/bash")).name
    if shell not in {"bash", "zsh", "sh", "dash"}:
        raise ValueError("Automatic PATH setup supports sh, bash, and zsh; choose --bin-dir already on PATH.")
    login = ".profile"
    if shell == "bash":
        login = next((name for name in (".bash_profile", ".bash_login")
                      if (Path.home() / name).exists() or (Path.home() / name).is_symlink()), login)
    names = {login, ".zshrc" if shell == "zsh" else ".bashrc"}
    updates = []
    for name in sorted(names):
        path = Path.home() / name
        validate_path(path.parent)
        if path.exists() or path.is_symlink():
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o022 or info.st_nlink != 1):
                raise ValueError(f"Cannot safely add Cerebro to shell PATH: {path}")
            content = path.read_text(encoding="utf-8")
            if block in content or _has_path_entry(content, bin_dir):
                continue
        updates.append((path, block))
    return updates


def _append_path_updates(updates, applied) -> None:
    for path, block in updates:
        existed = path.exists()
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+", encoding="utf-8", newline="") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o022 or info.st_nlink != 1):
                raise ValueError(f"Cannot safely add Cerebro to shell PATH: {path}")
            original = stream.read()
            if block in original:
                continue
            applied.append((path, block, original, existed, (info.st_dev, info.st_ino)))
            stream.write(block)


def _rollback_path_updates(applied) -> None:
    for path, block, original, existed, identity in reversed(applied):
        fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
        with os.fdopen(fd, "r+", encoding="utf-8", newline="") as stream:
            info = os.fstat(stream.fileno())
            content = stream.read()
            suffix = content[len(original):]
            if ((info.st_dev, info.st_ino) != identity or not content.startswith(original)
                    or not block.startswith(suffix)):
                continue  # Preserve concurrent user edits.
            if existed:
                temporary_fd, temporary_name = tempfile.mkstemp(prefix=".cerebro-path-", dir=path.parent)
                temporary = Path(temporary_name)
                try:
                    with os.fdopen(temporary_fd, "w", encoding="utf-8", newline="") as replacement:
                        replacement.write(original)
                        replacement.flush()
                        os.fchmod(replacement.fileno(), stat.S_IMODE(info.st_mode))
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            else:
                path.unlink()


def configure_path(bin_dir: Path) -> bool:
    """Append managed blocks transactionally, preserving existing settings."""
    applied = []
    try:
        _append_path_updates(_path_updates(bin_dir), applied)
    except BaseException:
        _rollback_path_updates(applied)
        raise
    return bool(applied)


def _configure_receipt(prefix: Path, updates) -> None:
    if not updates:
        return
    manifest = prefix / "cerebro-install.json"
    record = json.loads(manifest.read_text(encoding="utf-8"))
    applied = []
    temporary = prefix / f".path-receipt-{uuid4()}"
    try:
        _append_path_updates(updates, applied)
        records = record.get("path_updates", [])
        records += [{"file": str(path), "block": block} for path, block, *_ in applied]
        record.update(path_modified=bool(records), path_updates=records,
                      path_config_files=[item["file"] for item in records])
        with temporary.open("x", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(json.dumps(record, indent=2) + "\n")
        temporary.replace(manifest)
    except BaseException:
        _rollback_path_updates(applied)
        raise
    finally:
        temporary.unlink(missing_ok=True)


def check_dependencies() -> None:
    """Probe ensurepip and pip in a disposable venv before touching destinations."""
    try:
        if venv is None:
            raise ValueError("The Python venv module is unavailable.")
        with tempfile.TemporaryDirectory(prefix="cerebro-preflight-") as temporary:
            probe = Path(temporary) / "venv"
            venv.EnvBuilder(with_pip=True).create(probe)
            subprocess.run([str(probe / "bin/python"), "-I", "-m", "pip", "--version"],
                           check=True, capture_output=True, text=True)
    except (OSError, ValueError, subprocess.CalledProcessError, SystemExit) as exc:
        detail = getattr(exc, "stderr", None) or getattr(exc, "stdout", None) or str(exc)
        raise ValueError(
            f"Python venv/pip preflight failed: {detail}\n"
            "On Debian/Ubuntu, install venv support yourself, then retry:\n"
            "  sudo apt install python3-venv\n"
            f"For a version-specific Python: sudo apt install python{sys.version_info.major}.{sys.version_info.minor}-venv\n"
            "No system packages were changed."
        ) from exc


def _confirm_path(updates) -> bool:
    if not updates:
        return False
    print("Command directory is missing from PATH.")
    print("Add Cerebro PATH configuration to: " + ", ".join(str(path) for path, _ in updates) + "? [y/N]")
    try:
        return input().strip().lower() in {"y", "yes"}
    except (EOFError, OSError):
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=Path(__file__).resolve().parent, help="Prepared bundle directory or source checkout.")
    parser.add_argument("--prefix", type=Path, default=Path.home() / ".local/share/cerebro", help="User Engine installation directory.")
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local/bin", help="Command directory.")
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--rollback", metavar="RELEASE", help="Select previous, legacy, or an installed release ID.")
    operation.add_argument("--status", action="store_true", help="Show the active release and recovery options.")
    operation.add_argument("--reconcile", action="store_true", help="Refresh the installation receipt from the active release.")
    args = parser.parse_args()
    try:
        if sys.platform != "linux" or sys.version_info < (3, 12):
            raise ValueError("Cerebro requires Linux and Python 3.12 or later.")
        if os.getuid() != os.geteuid() or os.geteuid() == 0:
            raise ValueError("Run the CLI installer as an ordinary user, without sudo.")
        if args.status:
            print(json.dumps(installation_status(args.prefix, args.bin_dir), indent=2))
            return
        if args.reconcile:
            _validate_destination(args.prefix, args.bin_dir)
            launcher = args.bin_dir / "cerebro"
            with _installation_lock(args.prefix):
                config, target, active = _managed_installation(args.prefix, launcher)
                if not active or _launchers(args.prefix, args.bin_dir, config["legacy"]):
                    raise ValueError("The public launchers are incomplete. Retry the installation first.")
                _verify_public(args.prefix, launcher, active["version"])
                _save_manifest(args.prefix, _reconciled_manifest(args.prefix, launcher, target, active))
            print(f'Cerebro active Engine: {active["version"]}')
            return
        if args.rollback:
            print(f"Cerebro active release: {rollback(args.prefix, args.bin_dir, args.rollback)}")
            return
        updates = _path_updates(args.bin_dir)
        accepted_updates = updates if _confirm_path(updates) else []
        check_dependencies()
        with tempfile.TemporaryDirectory(prefix="cerebro-install-") as temporary:
            bundle = args.bundle.resolve()
            if (bundle / "pyproject.toml").is_file():
                bundle = _prepare_source(bundle, Path(temporary))
            result = install(bundle, args.prefix, args.bin_dir, path_updates=accepted_updates)
    except (OSError, ValueError, RecursionError, subprocess.CalledProcessError, KeyboardInterrupt) as exc:
        detail = getattr(exc, "stderr", None) or str(exc) or "Interrupted."
        try:
            status = installation_status(args.prefix, args.bin_dir)
            active = status["version"]
            recovery = (
                f"Active Engine: {active}. The public launchers are ready; retry the operation if needed."
                if status["launchers_ready"] else
                f"Selected Engine: {active or 'none'}. Retry installation to complete setup."
            )
        except (OSError, ValueError, subprocess.CalledProcessError):
            recovery = "Active Engine could not be verified. Check the installation paths and the error above."
        parser.exit(1, f"CLI installation failed: {detail}\n{recovery}\n")
    print(f"Cerebro {result}: {args.bin_dir / 'cerebro'}")
    print(f"Run: {shlex.quote(str(args.bin_dir / 'cerebro'))} --help")
    if accepted_updates:
        print("PATH configured for new terminals. Open a new terminal to run cerebro by name.")
    if str(args.bin_dir) not in os.environ.get("PATH", "").split(os.pathsep):
        print(f"For this existing terminal: export PATH={shlex.quote(str(args.bin_dir))}:\"$PATH\"")


if __name__ == "__main__":
    main()
