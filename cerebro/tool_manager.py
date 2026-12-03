"""Manage bounded integration files and profile-local Hermes tool selection."""

from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import importlib.util
import json
import marshal
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4

from cerebro.core.modules import list_modules, install_new_workspace_module
from cerebro.integrations import hermes_manifest, hermes_runtime
from cerebro.native_tools import NativeToolEngine

PLUGIN_ID = "cerebro-notes"
ASSETS = Path(__file__).with_name("integrations") / "hermes_plugin"
FILES = ("__init__.py", "binding.json", "plugin.yaml")
RECEIPT = "cerebro-managed.json"


class IntegrationError(ValueError):
    def __init__(self, message, code="integration_error"):
        super().__init__(message)
        self.code = code


def _json(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def _hash(content):
    return hashlib.sha256(content).hexdigest()


def _ancestor_stat(path):
    return path.lstat()


def safe_path(path):
    """Check effective traversal access while keeping the write destination strict.

    An operator-owned ancestor without group/other search permission prevents
    other accounts from reaching later directories. Group-write bits on owned
    intermediate directories are safe only behind that barrier. Never relax
    ownership, canonical-path, world-write, or destination permission checks.
    """
    path = Path(path).absolute()
    if path != path.resolve() or any(char in str(path) for char in "\n\r"):
        raise IntegrationError("Use a canonical path without symbolic links.", "unsafe_path")
    private_ancestor = False
    for part in reversed((path, *path.parents)):
        if not part.exists():
            continue
        info = _ancestor_stat(part)
        sticky_root = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
        protected_ancestor = (private_ancestor and part != path and info.st_uid == os.getuid()
                              and not info.st_mode & 0o002)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in {0, os.getuid()}
                or info.st_mode & 0o022 and not sticky_root and not protected_ancestor):
            raise IntegrationError(f"Unsafe integration directory: {part} (mode {stat.S_IMODE(info.st_mode):04o}, uid {info.st_uid}); "
                                   "use an operator-owned directory protected from writes by other users.", "unsafe_path")
        if info.st_uid == os.getuid() and not info.st_mode & 0o011:
            private_ancestor = True
    if path.exists() and path.stat().st_uid != os.getuid():
        raise IntegrationError("The integration directory must belong to the operator.", "unsafe_path")
    return path


def _read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                or info.st_mode & 0o022 or info.st_size > 2 * 1024 * 1024):
            raise IntegrationError(f"Unsafe integration file: {path.name}", "unsafe_file")
        return stream.read(), stat.S_IMODE(info.st_mode)


def catalog(workspace):
    engine = NativeToolEngine(workspace)
    return [{"name": group.name, "description": group.description,
             "tools": len(engine.list_tools(group=group.name)),
             "read": sum(tool.effect.value == "read" for tool in engine.list_tools(group=group.name)),
             "write": sum(tool.effect.value == "write" for tool in engine.list_tools(group=group.name))}
            for group in engine.list_groups()]


def select_groups(workspace, selection):
    available = {group["name"] for group in catalog(workspace)}
    groups = sorted(available) if selection == "all" else selection.split(",")
    if not groups or len(groups) != len(set(groups)) or set(groups) - available:
        raise IntegrationError("Select distinct registered groups separated by commas, or all.", "unknown_group")
    return sorted(groups)


def missing_modules(workspace, groups):
    inventory = {entry["name"]: entry for entry in list_modules(workspace)}
    missing = []
    for group in groups:
        entry = inventory.get(group)
        if entry is None or entry["status"] == "invalid":
            raise IntegrationError(f"Cannot safely initialize required module: {group}.", "invalid_module")
        if entry["status"] != "installed":
            missing.append(group)
    return missing


def initialize_modules(workspace, modules):
    """Call only after operator approval, through the existing shared installation gate."""
    for module in modules:
        install_new_workspace_module(workspace, module)


def hermes(arguments, *, cwd=None, project=False):
    executable = shutil.which("hermes")
    if executable is None:
        raise IntegrationError("Hermes v0.22.2 is required for profile operations and live diagnostics.", "hermes_unavailable")
    environment = dict(os.environ)
    environment["NO_COLOR"] = "1"
    # Dependency admission must use installed/cached packages, never a package index.
    environment["UV_OFFLINE"] = "1"
    environment["PIP_NO_INDEX"] = "1"
    # Never inherit ambient project-plugin trust for management operations.
    environment.pop("HERMES_ENABLE_PROJECT_PLUGINS", None)
    if project:
        environment["HERMES_ENABLE_PROJECT_PLUGINS"] = "1"
    return subprocess.run([executable, *arguments], cwd=cwd, env=environment, input="",
                          text=True, capture_output=True, timeout=30, check=True).stdout


def runtime_hermes(arguments):
    """Use the same bounded, profile-aware Hermes subprocess for runtime configuration."""
    return hermes(arguments)


def check_hermes_version():
    output = hermes(["--version"])
    if not re.search(r"(?<![0-9.])0\.22\.2(?![0-9.])", output):
        raise IntegrationError("This integration supports Hermes v0.22.2.", "unsupported_hermes_version")


def profile_home(profile):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", profile):
        raise IntegrationError("Use a canonical Hermes profile ID.", "invalid_profile")
    check_hermes_version()
    output = hermes(["-p", profile, "profile"])
    labels = re.findall(r"^Active profile:\s*(.+)$", output, re.MULTILINE)
    paths = re.findall(r"^Path:\s*(.+)$", output, re.MULTILINE)
    if (len(labels) != 1 or len(paths) != 1
            or not (labels[0] == profile or labels[0].endswith(f" ({profile})"))):
        raise IntegrationError("Hermes did not verify the requested profile and its home.", "profile_mismatch")
    home = Path(paths[0]).expanduser()
    if not home.is_absolute() or not home.is_dir():
        raise IntegrationError("Hermes returned no existing absolute profile home.", "profile_mismatch")
    home = safe_path(home)
    if profile != "default" and home.name != profile:
        raise IntegrationError("Hermes profile path does not match the requested profile.", "profile_mismatch")
    return home


def discover_profiles():
    output = hermes(["profile", "list"])
    found = []
    for line in output.splitlines():
        match = re.match(
            r"^\s*(?:◆\s*)?(?:(.+) \(([a-z0-9][a-z0-9_-]{0,63})\)|([a-z0-9][a-z0-9_-]{0,63}))"
            r"\s+\S+\s+(?:running|stopped)(?:\s|$)", line,
        )
        if match:
            found.append(match.group(2) or match.group(3))
    return sorted(set(found))


def destination(*, directory=None, profile=None):
    if directory is not None and profile is not None:
        raise IntegrationError("Choose --directory or --profile, not both.", "invalid_arguments")
    if profile is not None:
        home = profile_home(profile)
        return safe_path(home / "plugins" / PLUGIN_ID)
    directory = safe_path(Path.cwd() if directory is None else directory)
    if not directory.is_dir():
        raise IntegrationError("The project directory must already exist.", "unsafe_path")
    return safe_path(directory / ".hermes/plugins" / PLUGIN_ID)


def binding(target, prefix):
    content, _ = _read(target / "binding.json")
    config = json.loads(content)
    if isinstance(config, dict):
        config.setdefault("allowed_effects", [])
    if (not isinstance(config, dict) or config.keys() - {"install_prefix", "groups", "allowed_effects"}
            or config.get("install_prefix") != str(prefix)
            or not isinstance(config.get("groups"), list) or not config["groups"]
            or any(not isinstance(group, str) for group in config["groups"])
            or len(config["groups"]) != len(set(config["groups"]))
            or not isinstance(config["allowed_effects"], list)
            or any(not isinstance(effect, str) or effect not in {"read", "write"} for effect in config["allowed_effects"])
            or len(config["allowed_effects"]) != len(set(config["allowed_effects"]))):
        raise IntegrationError("The existing binding does not belong to this installation or is invalid.", "binding_mismatch")
    return config


def _receipt(target, prefix):
    record = json.loads(_read(target / RECEIPT)[0])
    if (not isinstance(record, dict) or record.get("format") != 1
            or record.get("integration") != "hermes" or record.get("target") != str(target)
            or record.get("install_prefix") != str(prefix)
            or record.get("group_selection", "explicit") not in ("all", "explicit")
            or not isinstance(record.get("files"), dict) or set(record["files"]) != set(FILES)
            or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                   for value in record["files"].values())):
        raise IntegrationError("Invalid managed integration receipt.", "invalid_receipt")
    if "runtime" in record:
        runtime = record["runtime"]
        if (not isinstance(runtime, dict) or not isinstance(runtime.get("profile"), str)
                or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", runtime["profile"])):
            raise IntegrationError("Invalid managed runtime profile receipt.", "invalid_receipt")
        hermes_runtime.validate(runtime, runtime["profile"])
    return record


def inspect(target, prefix):
    if not target.exists() or not any((target / name).exists() or (target / name).is_symlink()
                                      for name in (*FILES, RECEIPT)):
        return {"installed": False, "target": str(target)}
    config = binding(target, prefix)
    if not (target / RECEIPT).exists() and not (target / RECEIPT).is_symlink():
        if _read(target / "__init__.py")[0] != (ASSETS / "__init__.py").read_bytes():
            raise IntegrationError("The existing plugin is not recognized; no files were replaced.", "unmanaged_plugin")
        _read(target / "plugin.yaml")
        return {"installed": True, "managed": False, "target": str(target), "binding": config, "modified_files": []}
    record = _receipt(target, prefix)
    changed = [name for name in FILES if _hash(_read(target / name)[0]) != record["files"][name]]
    return {"installed": True, "managed": True, "target": str(target), "binding": config, "modified_files": changed}


@contextmanager
def _locked(target, *, create_parent=True):
    safe_path(target)
    if create_parent:
        target.parent.parent.mkdir(mode=0o700, exist_ok=True)
        target.parent.mkdir(mode=0o700, exist_ok=True)
    lock = target.parent.parent / ".cerebro-tools.lock"
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise IntegrationError("Unsafe integration lock.", "unsafe_file")
        fcntl.flock(fd, fcntl.LOCK_EX)
        safe_path(target)
        yield
    finally:
        os.close(fd)


def _backup(target, names):
    root = safe_path(target.parent.parent / ".cerebro-tools-backups")
    root.mkdir(mode=0o700, exist_ok=True)
    backup = root / uuid4().hex
    backup.mkdir(mode=0o700)
    for name in names:
        content, mode = _read(target / name)
        _write(backup / name, content, mode)
    return str(backup)


def _write(path, content, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
        os.fchmod(stream.fileno(), mode)


def install(target, prefix, config, *, update=False, profile=None, selection="explicit"):
    """Generate in staging, back up previous files, then publish with rollback on errors."""
    with _locked(target):
        directory_present = target.exists()
        state = inspect(target, prefix)
        present = state["installed"]
        old = {}
        if present:
            old = {name: _read(target / name) for name in (*FILES, RECEIPT) if name != RECEIPT or state["managed"]}
        elif update:
            raise IntegrationError("Install the integration before updating it.", "not_installed")
        prior_receipt = _receipt(target, prefix) if present and state["managed"] else {}
        if prior_receipt.get("runtime") and not profile:
            raise IntegrationError("Update this profile-managed integration with --profile.", "profile_required")
        if selection not in {"all", "explicit"}:
            raise IntegrationError("Invalid managed group selection policy.", "invalid_arguments")
        runtime = (hermes_runtime.prepare(runtime_hermes, profile, config["groups"], prior_receipt.get("runtime"))
                   if profile else None)
        with tempfile.TemporaryDirectory(prefix=".cerebro-stage-", dir=target.parent.parent) as stage:
            staged = Path(stage)
            _write(staged / "__init__.py", (ASSETS / "__init__.py").read_bytes(), 0o600)
            _write(staged / "binding.json", _json(config), 0o600)
            manifest = hermes_manifest.render(ASSETS / "plugin.yaml", staged).encode()
            _write(staged / "plugin.yaml", manifest, 0o600)
            contents = {name: (staged / name).read_bytes() for name in FILES}
            record = {"format": 1, "integration": "hermes", "target": str(target),
                      "install_prefix": str(prefix), "files": {name: _hash(data) for name, data in contents.items()}}
            record["group_selection"] = selection
            if runtime:
                record["runtime"] = runtime["receipt"]
            contents[RECEIPT] = _json(record)
            if old.keys() == contents.keys() and all(old[name][0] == data for name, data in contents.items()):
                if runtime:
                    with hermes_runtime.transaction(runtime_hermes, runtime):
                        hermes_runtime.verify_plugin(runtime_hermes, profile, target)
                return {"installation": "unchanged", "target": str(target), "binding": config}
            backup = _backup(target, old) if old else None
            if not directory_present:
                target.mkdir(mode=0o700)
            replaced = []
            try:
                for name, data in contents.items():
                    temporary = staged / (name + ".publish")
                    _write(temporary, data, old[name][1] if name in old else 0o600)
                    os.replace(temporary, target / name)
                    replaced.append(name)
                if runtime:
                    with hermes_runtime.transaction(runtime_hermes, runtime):
                        hermes_runtime.verify_plugin(runtime_hermes, profile, target)
            except (OSError, ValueError, subprocess.SubprocessError):
                for name in reversed(replaced):
                    if name in old:
                        temporary = staged / (name + ".rollback")
                        _write(temporary, *old[name])
                        os.replace(temporary, target / name)
                    else:
                        (target / name).unlink()
                if not directory_present:
                    target.rmdir()
                raise
    return {"installation": "updated" if present else "installed", "target": str(target),
            "binding": config, "backup": backup}


def _cleanup_plan(target, prefix, profile, state):
    # Discovery is metadata-only: no workspace is resolved or opened.
    groups = {group.name for group in NativeToolEngine(prefix).list_groups()}
    recorded = set()
    if state["installed"]:
        groups.update(state["binding"]["groups"])
        record = _receipt(target, prefix)
        previous = record.get("runtime")
        if previous:
            hermes_runtime.validate(previous, profile)
            recorded.update(previous["fields"]["platform_toolsets.cli"]["owned"])
    if any(not isinstance(group, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", group) for group in groups):
        raise IntegrationError("Invalid bound group identity; runtime cleanup cannot be verified.", "invalid_receipt")
    toolsets = recorded | {f"cerebro-{group.replace('_', '-')}" for group in groups}
    return hermes_runtime.prepare_cleanup(runtime_hermes, profile, toolsets)


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def _managed_caches(target, receipt):
    """Pin and validate only bytecode provably derived from the receipt-owned source."""
    root_fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    cache_fd = None
    candidates = []
    source_info = None
    try:
        try:
            source_fd = os.open("__init__.py", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root_fd)
            with os.fdopen(source_fd, "rb") as source:
                source_info = os.fstat(source.fileno())
                source_bytes = source.read(2 * 1024 * 1024 + 1)
            if (not stat.S_ISREG(source_info.st_mode) or source_info.st_uid != os.getuid()
                    or source_info.st_nlink != 1 or source_info.st_mode & 0o022
                    or _hash(source_bytes) != receipt["files"]["__init__.py"]):
                raise OSError("Managed source cannot prove bytecode ownership.")
            cache_fd = os.open("__pycache__", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
            cache_info = os.fstat(cache_fd)
            if cache_info.st_uid != os.getuid() or cache_info.st_mode & 0o022:
                os.close(cache_fd)
                cache_fd = None
                raise OSError("Cache directory ownership or permissions are unsafe.")
            pattern = re.compile(r"__init__\." + re.escape(sys.implementation.cache_tag) + r"(?:\.opt-([12]))?\.pyc")
            for name in sorted(os.listdir(cache_fd)):
                match = pattern.fullmatch(name)
                if not match:
                    continue
                try:
                    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=cache_fd)
                    with os.fdopen(descriptor, "rb") as stream:
                        info = os.fstat(stream.fileno())
                        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                                or info.st_mode & 0o022 or info.st_size > 2 * 1024 * 1024):
                            continue
                        content = stream.read(2 * 1024 * 1024 + 1)
                    if len(content) < 16 or content[:4] != importlib.util.MAGIC_NUMBER:
                        continue
                    flags = int.from_bytes(content[4:8], "little")
                    if flags == 0:
                        valid = (int.from_bytes(content[8:12], "little") == int(source_info.st_mtime) & 0xffffffff
                                 and int.from_bytes(content[12:16], "little") == source_info.st_size & 0xffffffff)
                    else:
                        valid = flags in {1, 3} and content[8:16] == importlib.util.source_hash(source_bytes)
                    # Never deserialize untrusted marshal data. Compare against locally compiled managed code.
                    code = compile(source_bytes, str(target / "__init__.py"), "exec",
                                   dont_inherit=True, optimize=int(match[1] or 0))
                    expected = marshal.dumps(code)
                    if valid and content[16:] == expected:
                        candidates.append((name, content, stat.S_IMODE(info.st_mode), _identity(info)))
                except (OSError, ValueError, SyntaxError):
                    continue  # Unknown, foreign, stale or concurrently replaced caches remain untouched.
        except OSError:
            pass
        yield root_fd, cache_fd, candidates, source_info
    finally:
        if cache_fd is not None:
            os.close(cache_fd)
        os.close(root_fd)


def uninstall(target, prefix, *, profile=None):
    if not profile and not inspect(target, prefix)["installed"]:
        return {"installation": "absent", "target": str(target)}
    with _locked(target, create_parent=target.exists()):
        state = inspect(target, prefix)
        if not state["installed"]:
            if not profile:
                return {"installation": "absent", "target": str(target)}
            runtime = _cleanup_plan(target, prefix, profile, state)
            with hermes_runtime.transaction(runtime_hermes, runtime):
                cleanup = hermes_runtime.verify_cleanup(runtime_hermes, runtime)
            return {"installation": "absent", "target": str(target), **cleanup}
        if not state["managed"]:
            raise IntegrationError("Update the recognized legacy plugin before managed uninstall.", "unmanaged_plugin")
        if state["modified_files"]:
            raise IntegrationError("Managed files were modified; update to back them up before uninstalling.", "modified_files")
        record = _receipt(target, prefix)
        if record.get("runtime") and not profile:
            raise IntegrationError("Uninstall this profile-managed integration with --profile.", "profile_required")
        runtime = _cleanup_plan(target, prefix, profile, state) if profile else None
        backup = _backup(target, (*FILES, RECEIPT))
        removed, cleanup, removed_caches = [], {}, []
        with _managed_caches(target, record) as (root_fd, cache_fd, caches, source_info):
            try:
                with hermes_runtime.transaction(runtime_hermes, runtime) if runtime else nullcontext():
                    # Validate source identity before removing anything derived from it.
                    if caches and _identity(os.stat("__init__.py", dir_fd=root_fd, follow_symlinks=False)) != _identity(source_info):
                        caches = []
                    for name, content, mode, identity in caches:
                        if _identity(os.stat(name, dir_fd=cache_fd, follow_symlinks=False)) != identity:
                            continue
                        cache_backup = Path(backup) / "__pycache__"
                        cache_backup.mkdir(mode=0o700, exist_ok=True)
                        _write(cache_backup / name, content, mode)
                        # Recheck after backup, immediately before descriptor-relative removal.
                        if _identity(os.stat(name, dir_fd=cache_fd, follow_symlinks=False)) == identity:
                            os.unlink(name, dir_fd=cache_fd)
                            removed_caches.append((name, content, mode))
                    for name in (*FILES, RECEIPT):
                        os.unlink(name, dir_fd=root_fd)
                        removed.append(name)
                    if runtime:
                        cleanup = hermes_runtime.verify_cleanup(runtime_hermes, runtime)
            except (OSError, ValueError, subprocess.SubprocessError):
                for name in removed:
                    _write(target / name, *_read(Path(backup) / name))
                for name, content, mode in removed_caches:
                    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=cache_fd)
                    with os.fdopen(descriptor, "wb") as stream:
                        stream.write(content)
                        stream.flush()
                        os.fsync(stream.fileno())
                        os.fchmod(stream.fileno(), mode)
                raise
            if cache_fd is not None and not os.listdir(cache_fd):
                cache_info = os.fstat(cache_fd)
                linked = os.stat("__pycache__", dir_fd=root_fd, follow_symlinks=False)
                if (linked.st_dev, linked.st_ino) == (cache_info.st_dev, cache_info.st_ino):
                    os.rmdir("__pycache__", dir_fd=root_fd)
        retained = sorted(entry.name for entry in target.iterdir())
        if not any(target.iterdir()):
            target.rmdir()
    return {"installation": "uninstalled", "target": str(target), "backup": backup,
            "retained_unknown_files": retained, **cleanup}


def activation(target, profile):
    if profile:
        return {"activation": "After successful install/update, start a fresh Hermes profile session.",
                "launch_command": shlex.join(["hermes", "-p", profile, "chat"])}
    project = target.parents[2]
    return {"runtime_ready": False, "runtime_scope": "project_staging_only",
            "activation": "Zero-configuration sessions require --profile. Project plugins require explicit session trust.",
            "project_directory": str(project),
            "enable_command": f"cd {shlex.quote(str(project))} && HERMES_ENABLE_PROJECT_PLUGINS=1 hermes plugins enable {PLUGIN_ID}",
            "session_command": f"cd {shlex.quote(str(project))} && HERMES_ENABLE_PROJECT_PLUGINS=1 hermes chat",
            "warning": "The session flag trusts all project plugins in this directory. No global trust setting was changed."}
