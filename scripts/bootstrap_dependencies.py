"""Prepare a private DIST-1 bundle from a clean Linux x86_64 Git checkout."""

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import venv

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import multiarch_bundle as bundle  # noqa: E402


def download(url, destination, digest):
    with urlopen(url, timeout=120) as response, destination.open("xb") as output:
        shutil.copyfileobj(response, output)
    with destination.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Downloaded input failed SHA-256 verification: {destination.name}")


def main(output):
    if (sys.platform != "linux" or platform.machine() != "x86_64"
            or sys.version_info[:2] != (3, 12)):
        raise ValueError("Source preparation requires Linux x86_64 and Python 3.12 with venv.")
    project = bundle.PROJECT
    branch = bundle.candidate._git(project, "symbolic-ref", "--short", "HEAD").decode().strip()
    commit = bundle.source_commit(project, branch)
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    bundle.candidate._private_directory(output)
    with tempfile.TemporaryDirectory(prefix=".inputs-", dir=output) as directory:
        inputs = Path(directory)
        wheels = inputs / "wheels"
        bundle.fetch(project, wheels, architecture="x86_64")
        runtime = bundle.private.descriptor(json.loads(
            (project / bundle.LOCKS / "runtime-linux-x86_64.json").read_text()))
        download(runtime["url"], inputs / runtime["archive"], runtime["sha256"])
        tool = json.loads((project / "scripts/bootstrap-inputs.json").read_text())
        download(tool["url"], inputs / tool["filename"], tool["sha256"])
        builder = inputs / "builder"
        venv.EnvBuilder(with_pip=True).create(builder)
        python = builder / "bin/python"
        environment = {key: value for key, value in os.environ.items() if not key.startswith("PIP_")}
        environment["PIP_CONFIG_FILE"] = os.devnull
        subprocess.run([str(python), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
                        "install", "--no-index", "--no-deps", "--no-cache-dir",
                        str(inputs / tool["filename"])], check=True, env=environment, stdout=sys.stderr)
        subprocess.run([str(python), "-I", str(project / "scripts/multiarch_bundle.py"), "build",
                        "--source-branch", branch, "--architecture", "x86_64", "--artifacts", str(output),
                        "--wheel-source", str(wheels), "--runtime-source", str(inputs)],
                       check=True, env=environment, stdout=sys.stderr)
    result = output / f"ng-{commit}" / "linux-x86_64"
    digest = bundle.candidate._sha(result / "SHA256SUMS")
    bundle.verify(result, digest)
    print(result)
    print(digest)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: bootstrap_dependencies.py PRIVATE_ARTIFACT_DIRECTORY")
    try:
        main(Path(sys.argv[1]).absolute())
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Source bundle preparation failed: {error}") from error
