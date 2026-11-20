"""Install a Cerebro CLI bundle without root, a package index, or systemd."""

import argparse
import fcntl
import hashlib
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
from uuid import uuid4
try:
    import venv
except ModuleNotFoundError:
    venv = None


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


def _version(value: str) -> tuple[int, int, int]:
    """Support the project's plain major.minor.patch releases, fail closed otherwise."""
    if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value):
        raise ValueError(f"Unsupported release version (expected major.minor.patch): {value}")
    return tuple(int(part) for part in value.split("."))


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


def _relocate_scripts(staging: Path, prefix: Path) -> None:
    # Entry points contain absolute shebangs. Python itself finds the venv from
    # pyvenv.cfg; rewrite generated text scripts before publishing the candidate.
    for path in (staging / "bin").iterdir():
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError:
            continue
        path.write_text(text.replace(str(staging), str(prefix)), encoding="utf-8")


def install(bundle: Path, prefix: Path, bin_dir: Path, *, path_updates=()) -> str:
    """Serialize Engine updates without any shared profile state."""
    if os.getuid() != os.geteuid() or os.geteuid() == 0:
        raise ValueError("Run the CLI installer as an ordinary user, without sudo.")
    for path in (prefix, bin_dir):
        validate_path(path)
    if prefix == Path("/") or prefix == bin_dir or prefix in bin_dir.parents or bin_dir in prefix.parents:
        raise ValueError("The command directory must be outside the installation prefix.")
    if not (bundle / "requirements.txt").is_file() or not (bundle / "wheels").is_dir():
        raise ValueError("The bundle must contain requirements.txt and wheels/cerebro_engine-*.whl.")
    create_private_directory(prefix.parent)
    lock = prefix.parent / f".{prefix.name}-install.lock"
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise ValueError("Unsafe Engine installation lock; no installation changed.")
        fcntl.flock(fd, fcntl.LOCK_EX)
        return _install(bundle, prefix, bin_dir, path_updates=path_updates)
    finally:
        os.close(fd)


def _install(bundle: Path, prefix: Path, bin_dir: Path, *, path_updates=()) -> str:
    if sys.platform != "linux" or sys.version_info < (3, 12):
        raise ValueError("Cerebro requires Linux and Python 3.12 or later.")
    if os.getuid() != os.geteuid() or os.geteuid() == 0:
        raise ValueError("Run the CLI installer as an ordinary user, without sudo.")
    for path in (prefix, bin_dir):
        validate_path(path)
    if prefix == Path("/") or prefix == bin_dir or prefix in bin_dir.parents or bin_dir in prefix.parents:
        raise ValueError("The command directory must be outside the installation prefix.")
    launcher = bin_dir / "cerebro"
    requirements = bundle / "requirements.txt"
    wheels = bundle / "wheels"
    applications = tuple(wheels.glob("cerebro_engine-*.whl"))
    if not requirements.is_file() or not wheels.is_dir() or len(applications) != 1:
        raise ValueError("The bundle must contain requirements.txt and wheels/cerebro_engine-*.whl.")
    incoming = applications[0].name.split("-")[1]
    incoming_version = _version(incoming)
    release_digest = _release_digest(applications[0], requirements)
    previous = None
    path_records = []
    legacy = False
    if prefix.exists() or launcher.exists() or launcher.is_symlink():
        # Never execute an unrelated interpreter or command. Check the private
        # installer receipt and exact launcher before asking the runtime to verify.
        prefix_info = prefix.lstat() if prefix.exists() else None
        if prefix_info is None or prefix_info.st_uid != os.getuid() or prefix_info.st_mode & 0o022:
            raise ValueError("Unverified targets must not already exist; existing files were preserved.")
        manifest = prefix / "cerebro-install.json"
        for path in (manifest, launcher, prefix / "pyvenv.cfg"):
            info = path.lstat() if path.exists() or path.is_symlink() else None
            if (info is None or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o022 or info.st_nlink != 1):
                raise ValueError("Unverified targets must not already exist; existing files were preserved.")
        if manifest.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("The installation manifest is too large.")
        record = json.loads(manifest.read_text(encoding="utf-8"))
        if (not isinstance(record, dict) or record.get("application") != "cerebro-engine"
                or record.get("prefix") != str(prefix) or record.get("launcher") != str(launcher)
                or type(record.get("layout")) is not int or record["layout"] != 1 or launcher.read_text() not in (_launcher_content(prefix), _launcher_content(prefix).replace(" -I -B -m", " -I -m"))):
            raise ValueError("Unverified targets must not already exist; existing files were preserved.")
        path_records = record.get("path_updates", [])
        legacy = "entries" not in record
        if not legacy:
            preview = json.loads(_run(prefix, "uninstall", "--dry-run").stdout)
            if preview.get("targets") != {"application": str(prefix), "launcher": str(launcher)}:
                raise ValueError("The existing installation could not be verified.")
        previous = _run(prefix, "--version").stdout.strip().removeprefix("Cerebro ")
        if incoming_version < _version(previous):
            raise ValueError(f"Downgrade rejected: installed {previous}, incoming {incoming}.")
        if incoming_version == _version(previous):
            installed_digest = record.get("runtime_artifact_sha256")
            if installed_digest != release_digest:
                reason = ("the application wheel or pinned requirements differ" if installed_digest
                          else "the installed receipt lacks a runtime artifact fingerprint")
                raise ValueError(f"Cannot verify an identical Engine at version {incoming}: {reason}. "
                                 "Use a newer release or install into a separate prefix and command directory.")
            _configure_receipt(prefix, path_updates)
            return "already_installed"
    for directory in (prefix.parent, bin_dir):
        create_private_directory(directory)
    for parent in (prefix.parent, bin_dir):
        info = parent.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError(f"Destination parent must be owned by you and not writable by other users: {parent}")
    staging = Path(tempfile.mkdtemp(prefix=".cerebro-candidate-", dir=prefix.parent))
    backup = prefix.with_name(f".cerebro-previous-{uuid4()}")
    activated = False
    created_launcher = None
    try:
        venv.EnvBuilder(with_pip=True).create(staging)
        (staging / "pyvenv.cfg").chmod(0o600)
        subprocess.run(
            [str(staging / "bin/python"), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
             "install", "--no-cache-dir", "--no-index", "--only-binary=:all:", "--require-hashes",
             "--find-links", str(wheels), "-r", str(requirements)],
            check=True, env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
        )
        if _release_digest(applications[0], requirements) != release_digest:
            raise ValueError("The runtime artifacts changed during installation.")
        reported = _run(staging, "--version").stdout.strip()
        if reported != f"Cerebro {incoming}":
            raise ValueError(f"Candidate version mismatch: expected {incoming}, received {reported!r}.")
        _run(staging, "--help")
        _relocate_scripts(staging, prefix)
        manifest = {"application": "cerebro-engine", "layout": 1, "version": incoming,
                    "runtime_artifact_sha256": release_digest,
                    "prefix": str(prefix), "launcher": str(launcher), "entries": _inventory(staging),
                    "path_modified": bool(path_records), "path_updates": path_records,
                    "path_config_files": [item["file"] for item in path_records]}
        (staging / "cerebro-install.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (staging / "cerebro-install.json").chmod(0o600)
        if previous is not None:
            # The active Engine remains in place until the candidate passes checks.
            if not legacy:
                _run(prefix, "uninstall", "--dry-run")
            prefix.rename(backup)
        elif prefix.exists() or launcher.exists() or launcher.is_symlink():
            raise ValueError("Installation targets appeared during preparation; nothing was replaced.")
        staging.rename(prefix)
        activated = True
        _run(prefix, "--help")
        if previous is None:
            with launcher.open("x", encoding="utf-8") as stream:
                created_launcher = os.fstat(stream.fileno())
                stream.write(_launcher_content(prefix))
                os.fchmod(stream.fileno(), 0o755)
        _run(prefix, "uninstall", "--dry-run")
        _configure_receipt(prefix, path_updates)
    except BaseException:
        if created_launcher and launcher.exists() and launcher.lstat().st_ino == created_launcher.st_ino:
            launcher.unlink()
        if activated:
            shutil.rmtree(prefix)
        if backup.exists():
            backup.rename(prefix)
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    if backup.exists():
        if legacy:
            # Old receipts cannot establish ownership of their entire contents.
            # Preserve them without traversing or deleting unknown user data.
            print(f"Legacy Engine backup preserved (not inventoried): {backup}")
        else:
            shutil.rmtree(backup)
    return "upgraded" if previous else "installed"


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
    args = parser.parse_args()
    try:
        if sys.platform != "linux" or sys.version_info < (3, 12):
            raise ValueError("Cerebro requires Linux and Python 3.12 or later.")
        if os.getuid() != os.geteuid() or os.geteuid() == 0:
            raise ValueError("Run the CLI installer as an ordinary user, without sudo.")
        updates = _path_updates(args.bin_dir)
        accepted_updates = updates if _confirm_path(updates) else []
        check_dependencies()
        with tempfile.TemporaryDirectory(prefix="cerebro-install-") as temporary:
            bundle = args.bundle.resolve()
            if (bundle / "pyproject.toml").is_file():
                bundle = _prepare_source(bundle, Path(temporary))
            result = install(bundle, args.prefix, args.bin_dir, path_updates=accepted_updates)
    except (OSError, ValueError, RecursionError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"CLI installation failed: {exc}\n")
    print(f"Cerebro {result}: {args.bin_dir / 'cerebro'}")
    print(f"Run: {shlex.quote(str(args.bin_dir / 'cerebro'))} --help")
    if accepted_updates:
        print("PATH configured for new terminals. Open a new terminal to run cerebro by name.")
    if str(args.bin_dir) not in os.environ.get("PATH", "").split(os.pathsep):
        print(f"For this existing terminal: export PATH={shlex.quote(str(args.bin_dir))}:\"$PATH\"")


if __name__ == "__main__":
    main()
