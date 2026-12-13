"""Integrity-verified, versioned offline CPython storage shared by both Linux architectures."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile


class LifecycleError(RuntimeError):
    def __init__(self, code, message, recovery):
        super().__init__(message)
        self.code, self.recovery = code, recovery


def fail(code, message, recovery=None):
    raise LifecycleError(code, message, recovery)


def descriptor(data):
    keys = {"format", "implementation", "python", "build", "architecture", "abi", "minimum_glibc",
            "archive", "sha256", "url", "source_commit"}
    if (not isinstance(data, dict) or set(data) != keys or type(data["format"]) is not int or data["format"] != 1
            or any(not isinstance(data[key], str) for key in keys - {"format"})
            or data["implementation"] != "cpython" or not re.fullmatch(r"3\.12\.[0-9]+", data["python"])
            or not re.fullmatch(r"[0-9]{8}", data["build"]) or data["architecture"] not in {"x86_64", "aarch64"}
            or data["abi"] != "cp312" or data["minimum_glibc"] != "2.34"
            or not re.fullmatch(r"[a-f0-9]{64}", data["sha256"])
            or not re.fullmatch(r"[a-f0-9]{40}", data["source_commit"])):
        fail("runtime_metadata_invalid", "Invalid standalone runtime descriptor.")
    filename = (f"cpython-{data['python']}+{data['build']}-{data['architecture']}"
                "-unknown-linux-gnu-install_only_stripped.tar.gz")
    url = ("https://github.com/astral-sh/python-build-standalone/releases/download/"
           + data["build"] + "/" + filename.replace("+", "%2B"))
    if data["archive"] != filename or data["url"] != url:
        fail("runtime_metadata_invalid", "Runtime identity and upstream URL do not match.")
    return data


def identity(data):
    descriptor(data)
    return f"cpython-{data['python']}-{data['build']}-{data['architecture']}-{data['sha256']}"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(root):
    records = {}
    for directory, folders, files in os.walk(root, followlinks=False):
        for name in sorted(folders + files):
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                link = os.readlink(path)
                if Path(link).is_absolute() or not path.resolve().is_relative_to(root.resolve()):
                    fail("runtime_unsafe", "Runtime contains an escaping symbolic link.")
                records[relative] = {"link": link}
            elif stat.S_ISDIR(mode):
                records[relative] = {"mode": stat.S_IMODE(mode), "directory": True}
            elif stat.S_ISREG(mode) and path.lstat().st_nlink == 1:
                records[relative] = {"mode": stat.S_IMODE(mode), "sha256": sha(path)}
            else:
                fail("runtime_unsafe", "Runtime contains an unsupported filesystem entry.")
    return records


def extract(archive, destination):
    """Extract regular files and contained relative symlinks without ownership or set-id modes."""
    (destination / "python").mkdir(mode=0o700)
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            parts = Path(member.name).parts
            if (not parts or parts[0] != "python" or Path(member.name).is_absolute() or ".." in parts
                    or not (member.isfile() or member.isdir() or member.issym())):
                fail("runtime_unsafe", "Unsafe standalone runtime archive member.")
            output = destination / member.name
            if not output.resolve().is_relative_to(destination.resolve()):
                fail("runtime_unsafe", "Runtime archive path escapes staging directory.")
            if member.issym():
                linked = output.parent / member.linkname
                if Path(member.linkname).is_absolute() or not linked.resolve().is_relative_to(destination.resolve()):
                    fail("runtime_unsafe", "Runtime archive link escapes staging directory.")
                output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                output.symlink_to(member.linkname)
            elif member.isdir():
                output.mkdir(mode=0o700, parents=True, exist_ok=True)
            else:
                output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with source.extractfile(member) as incoming, output.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                output.chmod(member.mode & 0o700)


def environment():
    result = {key: value for key, value in os.environ.items()
              if not key.startswith(("PYTHON", "PIP_", "LD_"))
              and key not in {"VIRTUAL_ENV", "__PYVENV_LAUNCHER__"}}
    return {**result, "PYTHONDONTWRITEBYTECODE": "1", "PIP_CONFIG_FILE": os.devnull}


def probe(root, data):
    python = root / "python/bin/python3.12"
    script = ("import platform,sqlite3,ssl,sys; from pathlib import Path; "
              "assert platform.python_version()==sys.argv[1]; "
              "machine=platform.machine(); "
              "assert ('aarch64' if machine=='arm64' else machine)==sys.argv[2] and sys.maxsize>2**32; "
              "assert sys.implementation.name=='cpython'; "
              "assert Path(sys.base_prefix).resolve()==Path(sys.argv[3]).resolve(); "
              "assert sqlite3.connect(':memory:').execute('select 1').fetchone()==(1,); "
              "assert ssl.create_default_context().verify_mode==ssl.CERT_REQUIRED")
    subprocess.run([str(python), "-I", "-B", "-c", script, data["python"], data["architecture"],
                    str(root / "python")], check=True, env=environment(), stdout=subprocess.DEVNULL)
    return python


def verify(root, data, installer):
    installer._owned_directory(root)
    installer._owned_directory(root / "python")
    receipt = installer._read_record(root / "runtime.json")
    if not isinstance(receipt, dict) or receipt.keys() != {"format", "runtime", "inventory_sha256"} or receipt["format"] != 1 or receipt["runtime"] != data:
        fail("runtime_corrupt", "Runtime receipt differs from the release reference.")
    index = root / "inventory.json"
    installer._owned_file(index)
    if sha(index) != receipt["inventory_sha256"] or json.loads(index.read_text()) != inventory(root / "python"):
        fail("runtime_corrupt", "Installed runtime integrity verification failed.",
             "Keep referenced runtimes in place. Restore the verified runtime offline or install into a new private prefix.")
    installer._owned_file(root / ".lease")
    installer._owned_file(root / ".app-lease")
    return root / "python/bin/python3.12"


def install(prefix, archive, data, installer):
    descriptor(data)
    root = prefix / "runtimes" / identity(data)
    if os.path.lexists(root):
        verify(root, data, installer)
        return probe(root, data)
    if installer._digest(archive) != data["sha256"]:
        fail("runtime_integrity_failed", "Standalone runtime archive SHA-256 mismatch.")
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=prefix / "runtimes") as temporary:
        stage = Path(temporary)
        installer._write(stage / ".dist-stage.json", json.dumps({"format": 1, "runtime": data}))
        extract(archive, stage)
        probe(stage, data)
        installer._write(stage / "inventory.json", json.dumps(inventory(stage / "python"), sort_keys=True) + "\n")
        installer._write(stage / ".lease", "")
        installer._write(stage / ".app-lease", "")
        installer._write(stage / "runtime.json", json.dumps({"format": 1, "runtime": data,
                                                            "inventory_sha256": sha(stage / "inventory.json")}) + "\n")
        verify(stage, data, installer)
        # Publish a complete versioned runtime; no existing runtime is overwritten.
        installer._sync_tree(stage)
        stage.rename(root)
    installer._sync_directory(root.parent)
    return probe(root, data)
