#!/usr/bin/env python3
"""Stage only the reviewed lab runner, verifier and fixtures outside the checkout."""

from pathlib import Path
import shutil


def main():
    source = Path(__file__).resolve().parent
    root = Path("/home/ilija/codex/integration-lab/hermes")
    if root != root.resolve():
        raise ValueError("The lab must be a canonical path, not a symbolic link.")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    for directory in ("build", "fixtures", "evidence"):
        (root / directory).mkdir(mode=0o700, exist_ok=True)
    files = {source / "lab.py": root / "lab.py",
             source / "Containerfile": root / "build/Containerfile",
             source.parents[2] / "scripts/next_install.py": root / "next_install.py"}
    for name in ("runtime_test.py", "inventory.py"):
        files[source / name] = root / "fixtures" / name
    for incoming, outgoing in files.items():
        if outgoing.is_symlink():
            raise ValueError(f"Refuse a symbolic link: {outgoing}")
        shutil.copyfile(incoming, outgoing)
        outgoing.chmod(0o600)
    print(f"Staged reviewed scripts and fixtures in {root}; no source tree or credentials copied.")


if __name__ == "__main__":
    main()
