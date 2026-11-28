"""Manage bounded integration files without owning agent configuration or workspace data."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
from uuid import uuid4

from cerebro.core.modules import list_modules, install_new_workspace_module
from cerebro.integrations import hermes_manifest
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


def _trusted_profile_container(part, path, info, private_ancestor):
    """Allow a group-writable container only behind an operator-private ancestor.

    Other users cannot traverse the private ancestor to replace a profile. The
    existing profile itself and all plugin write directories remain protected.
    """
    if (not private_ancestor or part.name != "profiles" or part == path
            or info.st_uid != os.getuid() or info.st_mode & 0o002):
        return False
    relative = path.relative_to(part)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", relative.parts[0]):
        return False
    child = part / relative.parts[0]
    if not child.exists():
        return False
    child_info = child.lstat()
    return (stat.S_ISDIR(child_info.st_mode) and child_info.st_uid == os.getuid()
            and not child_info.st_mode & 0o077)


def safe_path(path):
    """Reject symlinks and writable foreign ancestors before touching a destination."""
    path = Path(path).absolute()
    if path != path.resolve() or any(char in str(path) for char in "\n\r"):
        raise IntegrationError("Use a canonical path without symbolic links.", "unsafe_path")
    private_ancestor = False
    for part in reversed((path, *path.parents)):
        if not part.exists():
            continue
        info = _ancestor_stat(part)
        sticky_root = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in {0, os.getuid()}
                or info.st_mode & 0o022 and not sticky_root
                and not _trusted_profile_container(part, path, info, private_ancestor)):
            raise IntegrationError(f"Unsafe integration directory: {part} (mode {stat.S_IMODE(info.st_mode):04o}, uid {info.st_uid}); "
                                   "use an operator-owned directory protected from writes by other users.", "unsafe_path")
        if info.st_uid == os.getuid() and not info.st_mode & 0o077:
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
    # Never inherit ambient project-plugin trust for management operations.
    environment.pop("HERMES_ENABLE_PROJECT_PLUGINS", None)
    if project:
        environment["HERMES_ENABLE_PROJECT_PLUGINS"] = "1"
    return subprocess.run([executable, *arguments], cwd=cwd, env=environment, input="",
                          text=True, capture_output=True, timeout=30, check=True).stdout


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
            or not isinstance(record.get("files"), dict) or set(record["files"]) != set(FILES)
            or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                   for value in record["files"].values())):
        raise IntegrationError("Invalid managed integration receipt.", "invalid_receipt")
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
def _locked(target):
    safe_path(target)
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


def install(target, prefix, config, *, update=False):
    """Generate in staging, back up previous files, then publish with rollback on errors."""
    with _locked(target):
        present = target.exists()
        old = {}
        if present:
            state = inspect(target, prefix)
            old = {name: _read(target / name) for name in (*FILES, RECEIPT) if name != RECEIPT or state["managed"]}
        elif update:
            raise IntegrationError("Install the integration before updating it.", "not_installed")
        with tempfile.TemporaryDirectory(prefix=".cerebro-stage-", dir=target.parent.parent) as stage:
            staged = Path(stage)
            _write(staged / "__init__.py", (ASSETS / "__init__.py").read_bytes(), 0o600)
            _write(staged / "binding.json", _json(config), 0o600)
            manifest = hermes_manifest.render(ASSETS / "plugin.yaml", staged).encode()
            _write(staged / "plugin.yaml", manifest, 0o600)
            contents = {name: (staged / name).read_bytes() for name in FILES}
            record = {"format": 1, "integration": "hermes", "target": str(target),
                      "install_prefix": str(prefix), "files": {name: _hash(data) for name, data in contents.items()}}
            contents[RECEIPT] = _json(record)
            if old.keys() == contents.keys() and all(old[name][0] == data for name, data in contents.items()):
                return {"installation": "unchanged", "target": str(target), "binding": config}
            backup = _backup(target, old) if old else None
            if not present:
                target.mkdir(mode=0o700)
            replaced = []
            try:
                for name, data in contents.items():
                    temporary = staged / (name + ".publish")
                    _write(temporary, data, old[name][1] if name in old else 0o600)
                    os.replace(temporary, target / name)
                    replaced.append(name)
            except OSError:
                for name in reversed(replaced):
                    if name in old:
                        temporary = staged / (name + ".rollback")
                        _write(temporary, *old[name])
                        os.replace(temporary, target / name)
                    else:
                        (target / name).unlink()
                if not present:
                    target.rmdir()
                raise
    return {"installation": "updated" if present else "installed", "target": str(target),
            "binding": config, "backup": backup}


def uninstall(target, prefix):
    if not inspect(target, prefix)["installed"]:
        return {"installation": "absent", "target": str(target)}
    with _locked(target):
        state = inspect(target, prefix)
        if not state["managed"]:
            raise IntegrationError("Update the recognized legacy plugin before managed uninstall.", "unmanaged_plugin")
        if state["modified_files"]:
            raise IntegrationError("Managed files were modified; update to back them up before uninstalling.", "modified_files")
        backup = _backup(target, (*FILES, RECEIPT))
        removed = []
        try:
            for name in (*FILES, RECEIPT):
                (target / name).unlink()
                removed.append(name)
        except OSError:
            for name in removed:
                _write(target / name, *_read(Path(backup) / name))
            raise
        if not any(target.iterdir()):
            target.rmdir()
    return {"installation": "uninstalled", "target": str(target), "backup": backup}


def activation(target, profile):
    if profile:
        command = ["hermes", "-p", profile, "plugins", "enable", PLUGIN_ID]
        return {"activation": "Enable explicitly if needed; restart Hermes. Existing configuration is preserved.",
                "enable_command": shlex.join(command)}
    project = target.parents[2]
    return {"activation": "Project plugins execute local Python code. Trust this project explicitly for each session.",
            "project_directory": str(project),
            "enable_command": f"cd {shlex.quote(str(project))} && HERMES_ENABLE_PROJECT_PLUGINS=1 hermes plugins enable {PLUGIN_ID}",
            "session_command": f"cd {shlex.quote(str(project))} && HERMES_ENABLE_PROJECT_PLUGINS=1 hermes chat",
            "warning": "The session flag trusts all project plugins in this directory. No global trust setting was changed."}
