"""Disposable Pi SSH receiver shared by PORT-4 and DIST-1 acceptance transports."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile


RUNTIME_SHA = "518e24b37e356775d82d5609cd9d48e27e211381a39ae416381ba696bf76c25c"
BUNDLE_SHAS = {
    "linux-aarch64": "d5034528015020be9316af23727b059164fd63bb7c09776a397e3b00b935047f",
    "linux-x86_64": "285ddcaae4e916126bf7d8d5ddf781b6c294fb626d67696a09d895e102dbb8e4",
}
DIST1_BUNDLES = {
    "ng-05e627f376350615760bc86e52069b3508c05dac": "16aed4d16310c9f5efae2f54d0782f7343119c28d60cc8c4b093f53e00951c39",
    "ng-9f3cb27d30ef35417123eff97b4dc4375d06e97b": "fdd58492c94134b98ab632995c446c2881163506c5c6c3794f82c308d5b5c962",
}
ROOT_PATTERN = re.compile(r"/tmp/cerebro-port4-[0-9a-f]{32}-[a-z0-9_]{8}")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def regular(path):
    details = path.lstat()
    if not stat.S_ISREG(details.st_mode) or details.st_uid != os.getuid():
        raise RuntimeError("Expected an owned regular file: " + str(path))


def owned_root(value, token):
    path = Path(value)
    if (not ROOT_PATTERN.fullmatch(str(path)) or not re.fullmatch(r"[0-9a-f]{32}", token)
            or not path.name.startswith("cerebro-port4-" + token + "-")):
        raise RuntimeError("Refusing an unrecognized disposable path")
    details = path.lstat()
    if (not stat.S_ISDIR(details.st_mode) or details.st_uid != os.getuid()
            or details.st_mode & 0o077 or path.resolve() != path):
        raise RuntimeError("Refusing an unsafe disposable directory")
    marker = path / ".run-id"
    regular(marker)
    if marker.read_text() != token + "\n":
        raise RuntimeError("Disposable ownership marker mismatch")
    return path



def inspect_host():
    model = Path("/proc/device-tree/model").read_text().rstrip("\0\n")
    if (os.getuid() == 0 or sys.platform != "linux" or platform.machine() != "aarch64"
            or sys.maxsize <= 2**32 or not model.startswith("Raspberry Pi 5")):
        raise RuntimeError("An ordinary user on a 64-bit Raspberry Pi 5 Linux host is required")
    return {"model": model, "architecture": platform.machine(), "uid": os.getuid(),
            "bootstrap_python": platform.python_version(), "libc": platform.libc_ver()}

def create(token):
    if os.getuid() == 0 or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise RuntimeError("Use an ordinary user and a valid run identity")
    root = Path(tempfile.mkdtemp(prefix=f"cerebro-port4-{token}-", dir="/tmp"))
    (root / ".run-id").write_text(token + "\n")
    (root / ".active").touch(mode=0o600)
    return str(root)


def lock_root(root):
    regular(root / ".active")
    fd = os.open(root / ".active", os.O_RDWR | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        os.close(fd)
        raise RuntimeError("Disposable run is still active; cleanup refused") from None
    return fd


def cleanup(value, token):
    if not os.path.lexists(value):
        return
    root = owned_root(value, token)
    fd = lock_root(root)
    try:
        owned_root(value, token)
        shutil.rmtree(root)
    finally:
        os.close(fd)


def extract_payload(archive, destination):
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            parts = Path(member.name).parts
            if (not parts or parts[0] != "payload" or Path(member.name).is_absolute()
                    or ".." in parts or not (member.isdir() or member.isfile())):
                raise RuntimeError("Unsafe transport archive member")
            output = destination / member.name
            if member.isdir():
                output.mkdir(mode=0o700, parents=True, exist_ok=True)
            else:
                output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with source.extractfile(member) as incoming, output.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                output.chmod(member.mode & 0o700)


def extract_runtime(archive, destination):
    """Use PORT-3's contained relative-link extraction contract."""
    destination = destination.resolve()
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            parts = Path(member.name).parts
            if (not parts or parts[0] != "python" or Path(member.name).is_absolute()
                    or ".." in parts or not (member.isfile() or member.isdir() or member.issym() or member.islnk())):
                raise RuntimeError("Unsafe runtime archive member")
            output = destination / member.name
            if not output.resolve().is_relative_to(destination):
                raise RuntimeError("Runtime path escapes disposable directory")
            if member.issym() or member.islnk():
                linked = (output.parent if member.issym() else destination) / member.linkname
                if Path(member.linkname).is_absolute() or not linked.resolve().is_relative_to(destination):
                    raise RuntimeError("Runtime link escapes disposable directory")
            options = {"filter": tarfile.data_filter} if hasattr(tarfile, "data_filter") else {}
            source.extract(member, destination, set_attrs=False, **options)
            if member.isfile():
                output.chmod(member.mode & 0o700)


def port4_arguments(payload, work, environment, execute, result):
    runtime = payload / "runtime.tar.gz"
    regular(runtime)
    if sha(runtime) != RUNTIME_SHA:
        raise RuntimeError("PORT-3 runtime SHA-256 mismatch")
    extract_runtime(runtime, work)
    python = work / "python/bin/python3.12"
    environment.update(PORT4_PYTHON=str(python), PIP_CONFIG_FILE=os.devnull)
    print("PORT4_PYTHON=" + str(python), flush=True)
    probe = ("import platform,sqlite3,ssl,sys; "
             "assert platform.machine() == 'aarch64' and sys.maxsize > 2**32; "
             "assert platform.python_implementation() == 'CPython'; "
             "assert platform.python_version() == '3.12.16'; "
             "assert sqlite3.sqlite_version == '3.54.1'; "
             "assert ssl.OPENSSL_VERSION.startswith('OpenSSL 3.5.9 '); "
             "print('PASS exact PORT-3 runtime', flush=True)")
    result["runtime_exit"] = execute([str(python), "-I", "-B", "-c", probe], environment, 60)
    if result["runtime_exit"] != 0:
        raise RuntimeError("Exact PORT-3 runtime probe failed")
    release = payload / "release"
    arm, x86 = release / "linux-aarch64", release / "linux-x86_64"
    arguments = [str(python), "-I", "-B", str(arm / "port4_acceptance.py"),
                 "--bundle", str(arm), "--sha256", BUNDLE_SHAS[arm.name],
                 "--other-bundle", str(x86), "--other-sha256", BUNDLE_SHAS[x86.name]]
    return arguments


def dist1_arguments(payload):
    if sys.version_info < (3, 11):
        raise RuntimeError("DIST-1 offline acceptance bootstrap requires system Python 3.11+")
    baseline, final = DIST1_BUNDLES
    first = payload / "releases" / baseline / "linux-aarch64"
    second = payload / "releases" / final / "linux-aarch64"
    regular(second / "dist_acceptance.py")
    return ["/usr/bin/python3", "-I", "-B", str(second / "dist_acceptance.py"),
            "--bundle", str(first), "--sha256", DIST1_BUNDLES[baseline],
            "--upgrade-bundle", str(second), "--upgrade-sha256", DIST1_BUNDLES[final]]


def run(value, token, archive_sha, *, suite="port4"):
    if suite not in {"port4", "dist1"}:
        raise RuntimeError("Unknown acceptance suite")
    prefix = "DIST1" if suite == "dist1" else "PORT4"
    root = owned_root(value, token)
    fd = lock_root(root)
    result = {"acceptance_exit": None, "runtime_exit": None, "cleanup": False, "error": None}
    child = None

    def interrupted(signum, frame):
        raise RuntimeError(f"Interrupted by signal {signum}")

    def execute(arguments, environment, timeout):
        nonlocal child
        child = subprocess.Popen(arguments, cwd=root, env=environment, stdin=subprocess.DEVNULL,
                                 start_new_session=True)
        try:
            return child.wait(timeout=timeout)
        finally:
            # Stop the entire disposable child group, including pip/installer descendants.
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait()

    for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, interrupted)
    try:
        archive = root / "payload.tar.gz"
        regular(archive)
        if not re.fullmatch(r"[0-9a-f]{64}", archive_sha) or sha(archive) != archive_sha:
            raise RuntimeError("Transferred payload SHA-256 mismatch")
        print(prefix + "_HOST " + json.dumps(inspect_host(), sort_keys=True), flush=True)
        extract_payload(archive, root)
        payload = root / "payload"
        work = root / "work"
        work.mkdir(mode=0o700)
        environment = {key: val for key, val in os.environ.items()
                       if not key.startswith(("PYTHON", "PIP_", "LD_"))
                       and key not in {"VIRTUAL_ENV", "__PYVENV_LAUNCHER__"}}
        for key, name in {"HOME": "home", "TMPDIR": "tmp", "XDG_CACHE_HOME": "cache",
                          "XDG_CONFIG_HOME": "config", "XDG_DATA_HOME": "data"}.items():
            directory = work / name
            directory.mkdir(mode=0o700)
            environment[key] = str(directory)
        environment["PIP_CONFIG_FILE"] = os.devnull
        if suite == "dist1":
            arguments = dist1_arguments(payload)
        else:
            arguments = port4_arguments(payload, work, environment, execute, result)
        result["acceptance_exit"] = execute(arguments, environment, 1800 if suite == "dist1" else 900)
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        print(result["error"], file=sys.stderr, flush=True)
    finally:
        try:
            owned_root(value, token)
            shutil.rmtree(root)
            result["cleanup"] = not os.path.lexists(root)
        except Exception as error:
            result["error"] = f"Cleanup failed: {error}"
            print(result["error"], file=sys.stderr, flush=True)
        os.close(fd)
    print(prefix + "_RESULT " + json.dumps(result, sort_keys=True), flush=True)
    return 0 if result["acceptance_exit"] == 0 and result["cleanup"] and result["error"] is None else 1


def main():
    os.umask(0o077)
    if sys.argv[1] == "inspect":
        print(json.dumps(inspect_host(), sort_keys=True), flush=True)
        return 0
    if sys.argv[1] == "create":
        print(create(sys.argv[2]), flush=True)
        return 0
    if sys.argv[1] == "cleanup":
        cleanup(sys.argv[2], sys.argv[3])
        print("PASS remote disposable cleanup", flush=True)
        return 0
    if sys.argv[1] == "cleanup-token":
        token = sys.argv[2]
        if not re.fullmatch(r"[0-9a-f]{32}", token):
            raise RuntimeError("Invalid cleanup identity")
        for root in Path("/tmp").glob(f"cerebro-port4-{token}-*"):
            cleanup(str(root), token)
        print("PASS remote disposable cleanup", flush=True)
        return 0
    if sys.argv[1] == "run-dist1":
        return run(*sys.argv[2:], suite="dist1")
    if sys.argv[1] == "run":
        return run(*sys.argv[2:])
    raise RuntimeError("Unknown receiver action")


if __name__ == "__main__":
    raise SystemExit(main())
