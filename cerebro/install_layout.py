"""Filesystem contract shared by the offline installer and CLI removal."""

import json
import os
from pathlib import Path
import re
import shlex
import stat
import tempfile


MANAGEMENT = ".cerebro-engine"
RECEIPT = "cerebro-install.json"
VERSION_COMPONENT = r"(0|[1-9][0-9]*)"
ENGINE_VERSION = rf"{VERSION_COMPONENT}\.{VERSION_COMPONENT}\.{VERSION_COMPONENT}(?:a{VERSION_COMPONENT})?"
RELEASE_ID = re.compile(rf"{ENGINE_VERSION}-[a-f0-9]{{64}}(?:-[a-f0-9]{{32}})?")


def launcher_content(prefix: Path, command: str) -> str:
    body = (
        "#!/bin/sh\n# Cerebro user CLI launcher v2\n"
        "unset CEREBRO_SKILLS_DIR\n"
        f"root={shlex.quote(str(prefix))}\n"
        'unavailable() { printf "%s\\n" "Cerebro installation unavailable. Retry the installer." >&2; exit 1; }\n'
        'read_selection() { PATH=/usr/bin:/bin readlink -- "$1"; }\n'
        'target=$(read_selection "$root/current") || unavailable\n'
    )
    if command == "cerebro":
        # A legacy Wheel does not understand the managed inventory. Keep its
        # application commands, and run only top-level removal with a manager.
        body += (
            'if [ "$target" = . ] && { [ "${1-}" = uninstall ] ||\n'
            '    { [ "${1-}" = -- ] && [ "${2-}" = uninstall ]; }; }; then\n'
            f'    target=$(read_selection "$root/{MANAGEMENT}/manager") || unavailable\n'
            'fi\n'
        )
    body += (
        'case "$target" in\n'
        '    .) runtime=$root ;;\n'
        '    releases/*/*|releases/.*|releases/) unavailable ;;\n'
        '    releases/*) runtime=$root/$target\n'
        '        [ ! -L "$root/releases" ] && [ ! -L "$runtime" ] &&\n'
        '        [ ! -L "$runtime/cerebro-install.json" ] &&\n'
        '        [ -f "$runtime/cerebro-install.json" ] || unavailable ;;\n'
        '    *) unavailable ;;\n'
        'esac\n'
    )
    entry = "-m cerebro" if command == "cerebro" else '"$runtime/bin/cerebro-workspace"'
    return body + f'export CEREBRO_HOME="$runtime"\nexec "$runtime/bin/python" -I -B {entry} "$@"\n'


def trusted_text(path: Path, *, maximum: int = 4 * 1024 * 1024) -> str:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o022 or info.st_nlink != 1 or info.st_size > maximum):
            raise ValueError(f"Unsafe installation file: {path}")
        return stream.read(maximum + 1).decode("utf-8")


def record(path: Path) -> dict:
    value = json.loads(trusted_text(path))
    if not isinstance(value, dict):
        raise ValueError(f"Invalid installation metadata: {path}")
    return value


def release_path(prefix: Path, target: str) -> Path:
    if target == ".":
        return prefix
    if not target.startswith("releases/") or not RELEASE_ID.fullmatch(target.removeprefix("releases/")):
        raise ValueError(f"Invalid installation selection: {target!r}")
    return prefix / target


def release_record(prefix: Path, target: str, config: dict) -> dict:
    runtime = release_path(prefix, target)
    if target == ".":
        value = config.get("legacy")
        if not isinstance(value, dict):
            raise ValueError("The installation has no legacy release.")
        return value
    value = record(runtime / RECEIPT)
    identity = runtime.name
    version = value.get("version")
    digest = value.get("runtime_artifact_sha256")
    if (not isinstance(version, str) or not isinstance(digest, str)
            or not RELEASE_ID.fullmatch(f"{version}-{digest}")
            or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or value.get("application") != "cerebro-engine" or value.get("layout") != 2
            or value.get("release") != identity or value.get("prefix") != str(runtime)
            or not isinstance(value.get("entries"), dict)
            or not (identity == f"{version}-{digest}" or identity.startswith(f"{version}-{digest}-"))):
        raise ValueError(f"Invalid release receipt: {identity}")
    return value


def configuration(prefix: Path, launcher: Path) -> dict:
    config = record(prefix / MANAGEMENT / "installation.json")
    if (config.get("layout") != 2 or config.get("prefix") != str(prefix)
            or config.get("launcher") != str(launcher)):
        raise ValueError("Installation metadata does not match the destination.")
    return config


def publish(path: Path, content: str, *, mode: int = 0o600, scratch: Path | None = None) -> None:
    fd, name = tempfile.mkstemp(prefix=".cerebro-write-", dir=scratch or path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def publish_record(path: Path, value: dict, *, scratch: Path | None = None) -> None:
    publish(path, json.dumps(value, indent=2) + "\n", scratch=scratch)


def select(path: Path, target: str, scratch: Path) -> None:
    temporary = scratch / ".cerebro-select"
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def verify_entries(prefix_fd: int, entries: dict, *, extra=()) -> None:
    """Traverse only receipt-listed directories; never enter unknown data trees."""
    if not isinstance(entries, dict) or not entries:
        raise ValueError("Invalid Engine file inventory.")
    children: dict[str, set[str]] = {"": {"cerebro-install.json"}}
    for name, kind in entries.items():
        if not isinstance(name, str):
            raise ValueError("Unsafe Engine inventory entry.")
        path = Path(name)
        if (path.is_absolute() or ".." in path.parts
                or str(path) != name or not isinstance(kind, str) or kind not in {"file", "directory", "link"}
                or ".cerebro" in path.parts):
            raise ValueError("Unsafe Engine inventory entry.")
        parent = str(path.parent) if path.parent != Path(".") else ""
        if parent and entries.get(parent) != "directory":
            raise ValueError("Incomplete Engine directory inventory.")
        children.setdefault(parent, set()).add(path.name)
        if kind == "directory":
            children.setdefault(name, set())
    device = os.fstat(prefix_fd).st_dev

    def check(directory_fd: int, relative: str) -> None:
        expected_names = children[relative] if relative else children[relative].union(extra)
        if set(os.listdir(directory_fd)) != expected_names:
            raise ValueError("Unrecognized or missing Engine files; unknown directories were not entered.")
        for name in children[relative]:
            if not relative and name == "cerebro-install.json":
                continue
            key = f"{relative}/{name}" if relative else name
            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            expected = entries[key]
            actual = "link" if stat.S_ISLNK(info.st_mode) else "directory" if stat.S_ISDIR(info.st_mode) else "file"
            if (actual != expected or info.st_uid != os.getuid() or info.st_dev != device
                    or actual != "link" and info.st_mode & 0o022
                    or actual == "file" and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1)):
                raise ValueError(f"Unsafe Engine inventory target: {key}")
        # Check all siblings first, then enter only verified, expected directories.
        for name in children[relative]:
            key = f"{relative}/{name}" if relative else name
            if entries.get(key) == "directory":
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
                try:
                    check(child, key)
                finally:
                    os.close(child)

    check(prefix_fd, "")
