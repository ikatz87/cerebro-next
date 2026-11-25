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


TESTING_FILES = ("REAL_TEST.txt", "README.md", "PRODUCT.md", "ROADMAP.md", "WORKFLOW.md")


def copy_testing_materials(output: Path) -> None:
    """Refresh tester context only; application wheels and installers stay intact.

    REAL_TEST is finalized after building/verifying the application wheel, so VM
    transfer refreshes documentation once more before SSH/SCP starts.
    """
    files = [(SOURCE / name, output / name) for name in TESTING_FILES]
    files.append((SOURCE / "docs/testing/TESTER_README.md", output / "TESTER_README.md"))
    if (any(not source.is_file() or source.is_symlink() for source, _ in files)
            or not (SOURCE / "docs").is_dir() or (SOURCE / "docs").is_symlink()):
        raise ValueError("Tester documentation is incomplete; update REAL_TEST.txt and docs before delivery.")
    if not output.is_dir() or output.is_symlink():
        raise ValueError("Testing materials require an existing bundle directory.")
    if (any(not (output / name).is_file() or (output / name).is_symlink()
            for name in ("install.sh", "install_cli.py", "requirements.txt"))
            or not (output / "wheels").is_dir() or (output / "wheels").is_symlink()):
        raise ValueError("Testing materials require a prepared application bundle.")
    skill_documents = {
        "application.md": "docs/skills/cerebro-application/SKILL.md",
        "graph.md": "docs/skills/GRAPH.md",
    }
    bundled_skills = [(SOURCE / "cerebro/skills" / skill, output / destination)
                      for skill, destination in skill_documents.items() if (SOURCE / destination).is_file()]
    if any(not source.is_file() or source.is_symlink() for source, _ in bundled_skills):
        raise ValueError("Canonical tester skills are incomplete.")
    source_paths = list((SOURCE / "docs").rglob("*"))
    destinations = [destination for _, destination in files] + [output / "docs"]
    if (output / "docs").is_dir() and not (output / "docs").is_symlink():
        destinations.extend((output / "docs").rglob("*"))
    if (any(path.is_symlink() or not (path.is_file() or path.is_dir()) for path in source_paths)
            or any(path.is_symlink() or (path.exists() and not (path.is_file() or path.is_dir()))
                   for path in destinations)):
        raise ValueError("Tester documentation must contain regular files/directories without symbolic links.")
    for source, destination in files:
        shutil.copyfile(source, destination)
    shutil.copytree(SOURCE / "docs", output / "docs", dirs_exist_ok=True)
    for source, destination in bundled_skills:
        shutil.copyfile(source, destination)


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
        build_environment = {**os.environ, "PIP_CONFIG_FILE": os.devnull}
        # Use the ZIP epoch by default so a checkout rebuild retains its runtime fingerprint.
        build_environment.setdefault("SOURCE_DATE_EPOCH", "315532800")
        source_args = ["--no-index", "--find-links", str(wheel_source)] if wheel_source else []
        subprocess.run(
            [*pip, "download", "--no-cache-dir", "--only-binary=:all:", "--require-hashes",
             "--dest", str(wheels), *source_args, "-r", str(SOURCE / "scripts/requirements-runtime.txt")],
            check=True, env=build_environment,
        )
        subprocess.run(
            [*pip, "wheel", "--no-cache-dir", "--no-deps", "--no-build-isolation",
             "--wheel-dir", str(wheels), str(SOURCE)],
            check=True, env=build_environment,
        )
        application, = wheels.glob("cerebro_engine-*.whl")
        version = application.name.split("-")[1]
        requirements = (SOURCE / "scripts/requirements-runtime.txt").read_text(encoding="utf-8")
        digest = hashlib.sha256(application.read_bytes()).hexdigest()
        (staging / "requirements.txt").write_text(
            requirements + f"cerebro-engine=={version} --hash=sha256:{digest}\n", encoding="utf-8",
        )
        shutil.copyfile(SOURCE / "scripts/install_cli.py", staging / "install_cli.py")
        shutil.copyfile(SOURCE / "cerebro/install_layout.py", staging / "install_layout.py")
        shutil.copyfile(SOURCE / "scripts/install_bundle.sh", staging / "install.sh")
        if (SOURCE / "uninstall.sh").is_file():
            shutil.copyfile(SOURCE / "uninstall.sh", staging / "uninstall.sh")
        shutil.copyfile(SOURCE / "scripts/pull_bundle.py", staging / "pull_bundle.py")
        copy_testing_materials(staging)
        reference = SOURCE / "tests/protocol_v1"
        example = reference / "example_inventory.py"
        # Historical source trees may predate the protocol fixture.
        if example.exists() or example.is_symlink():
            destination = staging / "protocol-example"
            destination.mkdir()
            for name in ("example_inventory.py", "run_vm_example.py"):
                path = reference / name
                if not path.is_file() or path.is_symlink():
                    raise ValueError(f"Invalid protocol example file: {path}")
                shutil.copyfile(path, destination / name)
        (staging / "install.sh").chmod(0o755)
        # Publishing happens only after every dependency and wheel is available.
        os.rename(staging, output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Bundle directory: new for builds, existing for --refresh-test-docs.")
    parser.add_argument("--wheel-source", type=Path, help="Use only wheels in this local directory, without a package index.")
    parser.add_argument("--refresh-test-docs", action="store_true",
                        help="Refresh only current tester documentation in an existing bundle, without rebuilding wheels.")
    args = parser.parse_args()
    try:
        if args.refresh_test_docs:
            copy_testing_materials(args.output.absolute())
        else:
            build_bundle(args.output.absolute(), args.wheel_source.resolve() if args.wheel_source else None)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Bundle build failed: {exc}\n")
    print(f"{'Tester documentation refreshed' if args.refresh_test_docs else 'Bundle ready'}: {args.output.absolute()}")


if __name__ == "__main__":
    main()
