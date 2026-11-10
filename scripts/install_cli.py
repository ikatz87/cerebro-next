"""Install a Cerebro CLI bundle without root, a package index, or systemd."""

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import venv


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


def install(bundle: Path, prefix: Path, bin_dir: Path) -> None:
    if sys.platform != "linux" or sys.version_info < (3, 12):
        raise ValueError("Cerebro requires Linux and Python 3.12 or later.")
    if os.getuid() != os.geteuid() or os.geteuid() == 0:
        raise ValueError("Run the CLI installer as an ordinary user, without sudo.")
    for path in (prefix, bin_dir):
        validate_path(path)
    if prefix == Path("/") or prefix == bin_dir or prefix in bin_dir.parents:
        raise ValueError("The command directory must be outside the installation prefix.")
    launcher = bin_dir / "cerebro"
    if prefix.exists() or launcher.exists() or launcher.is_symlink():
        raise ValueError("The installation prefix and cerebro launcher must not already exist.")
    requirements = bundle / "requirements.txt"
    wheels = bundle / "wheels"
    if not requirements.is_file() or not wheels.is_dir() or not tuple(wheels.glob("cerebro_engine-*.whl")):
        raise ValueError("The bundle must contain requirements.txt and wheels/cerebro_engine-*.whl.")
    # Prepare destinations only after validating the requested layout and bundle.
    for directory in (prefix.parent, bin_dir):
        create_private_directory(directory)
    for parent in (prefix.parent, bin_dir):
        info = parent.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError(f"Destination parent must be owned by you and not writable by other users: {parent}")
    prefix.mkdir(mode=0o700)
    created_prefix = prefix.stat()
    created_launcher = None
    try:
        venv.EnvBuilder(with_pip=True).create(prefix)
        (prefix / "pyvenv.cfg").chmod(0o600)
        interpreter = prefix / "bin/python"
        subprocess.run(
            [str(interpreter), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
             "install", "--no-cache-dir", "--no-index", "--only-binary=:all:", "--require-hashes",
             "--find-links", str(wheels), "-r", str(requirements)],
            check=True, env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
        )
        smoke_environment = {**os.environ, "CEREBRO_HOME": str(prefix)}
        smoke_environment.pop("CEREBRO_SKILLS_DIR", None)
        subprocess.run(
            [str(interpreter), "-I", "-m", "cerebro", "--version"],
            check=True, cwd=prefix, env=smoke_environment,
        )
        manifest = {"application": "cerebro-engine", "layout": 1, "prefix": str(prefix), "launcher": str(launcher)}
        (prefix / "cerebro-install.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (prefix / "cerebro-install.json").chmod(0o600)
        # The new installation must not inherit legacy Skills or target /opt on uninstall.
        content = (
            "#!/bin/sh\n# Cerebro user CLI launcher v1\n"
            "unset CEREBRO_SKILLS_DIR\n"
            f"export CEREBRO_HOME={shlex.quote(str(prefix))}\n"
            f"exec {shlex.quote(str(interpreter))} -I -m cerebro \"$@\"\n"
        )
        with launcher.open("x", encoding="utf-8") as stream:
            created_launcher = os.fstat(stream.fileno())
            stream.write(content)
            os.fchmod(stream.fileno(), 0o755)
    except BaseException:
        if created_launcher and launcher.exists() and launcher.lstat().st_ino == created_launcher.st_ino:
            launcher.unlink()
        if prefix.exists() and not prefix.is_symlink() and prefix.stat().st_ino == created_prefix.st_ino:
            shutil.rmtree(prefix)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=Path(__file__).resolve().parent, help="Prepared bundle directory.")
    parser.add_argument("--prefix", type=Path, default=Path.home() / ".local/share/cerebro", help="New installation directory.")
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local/bin", help="Command directory.")
    args = parser.parse_args()
    try:
        install(args.bundle.resolve(), args.prefix, args.bin_dir)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"CLI installation failed: {exc}\n")
    print(f"Cerebro installed: {args.bin_dir / 'cerebro'}")
    print(f"Run: {shlex.quote(str(args.bin_dir / 'cerebro'))} --help")
    print(f"To use 'cerebro' in this terminal: export PATH={shlex.quote(str(args.bin_dir))}:\"$PATH\"")


if __name__ == "__main__":
    main()
