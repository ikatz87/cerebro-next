"""Build a transferable CLI bundle with pinned, hash-checked runtime wheels."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


SOURCE = Path(__file__).resolve().parents[1]


def build_bundle(output: Path, wheel_source: Path | None = None) -> None:
    if output.exists() or output.is_symlink():
        raise ValueError(f"Output already exists: {output}")
    if not output.parent.is_dir():
        raise ValueError("The output parent directory must already exist.")
    with tempfile.TemporaryDirectory(prefix=".cerebro-bundle-", dir=output.parent) as temporary:
        staging = Path(temporary)
        wheels = staging / "wheels"
        wheels.mkdir()
        pip = [sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
        source_args = ["--no-index", "--find-links", str(wheel_source)] if wheel_source else []
        subprocess.run(
            [*pip, "download", "--no-cache-dir", "--only-binary=:all:", "--require-hashes",
             "--dest", str(wheels), *source_args, "-r", str(SOURCE / "scripts/requirements-runtime.txt")],
            check=True, env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
        )
        subprocess.run(
            [*pip, "wheel", "--no-cache-dir", "--no-deps", "--no-build-isolation",
             "--wheel-dir", str(wheels), str(SOURCE)],
            check=True, env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
        )
        application, = wheels.glob("cerebro_engine-*.whl")
        version = application.name.split("-")[1]
        requirements = (SOURCE / "scripts/requirements-runtime.txt").read_text(encoding="utf-8")
        digest = hashlib.sha256(application.read_bytes()).hexdigest()
        (staging / "requirements.txt").write_text(
            requirements + f"cerebro-engine=={version} --hash=sha256:{digest}\n", encoding="utf-8",
        )
        shutil.copyfile(SOURCE / "scripts/install_cli.py", staging / "install_cli.py")
        shutil.copyfile(SOURCE / "scripts/install_bundle.sh", staging / "install.sh")
        if (SOURCE / "uninstall.sh").is_file():
            shutil.copyfile(SOURCE / "uninstall.sh", staging / "uninstall.sh")
        shutil.copyfile(SOURCE / "scripts/pull_bundle.py", staging / "pull_bundle.py")
        (staging / "install.sh").chmod(0o755)
        # Publishing happens only after every dependency and wheel is available.
        os.rename(staging, output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New bundle directory; its parent must exist.")
    parser.add_argument("--wheel-source", type=Path, help="Use only wheels in this local directory, without a package index.")
    args = parser.parse_args()
    try:
        build_bundle(args.output.absolute(), args.wheel_source.resolve() if args.wheel_source else None)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Bundle build failed: {exc}\n")
    print(f"Bundle ready: {args.output.absolute()}")


if __name__ == "__main__":
    main()
