"""Transfer sealed DIST-1 ARM64 candidates and collect independent disposable Pi acceptance."""

import argparse
import os
from pathlib import Path
import shutil
import signal
import sys
import tarfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import port4_pi_acceptance as transport  # noqa: E402


PROJECT = Path(__file__).resolve().parents[1]
CANDIDATES = PROJECT / ".artifacts/dist1/candidates"
BUNDLES = transport.receiver.DIST1_BUNDLES


def validate_local(root=None):
    root = CANDIDATES if root is None else root
    records = []
    for candidate, digest in BUNDLES.items():
        record = transport.release.verify(root / candidate / "linux-aarch64", digest)
        if (record["candidate"] != candidate or record["source_commit"] != candidate.removeprefix("ng-")
                or record["format"] != 4 or record["target"]["architecture"] != "aarch64"):
            raise ValueError("Unexpected sealed DIST-1 ARM64 candidate identity")
        records.append(record)
    if len({record["wheel_sha256"] for record in records}) != 1:
        raise ValueError("DIST-1 candidates do not share the same application wheel")


def package(destination):
    """Wrap private, reverified bundle copies; preserve the original sealed artifacts."""
    payload = destination / "payload"
    payload.mkdir(mode=0o700)
    snapshots = payload / "releases"
    for candidate in BUNDLES:
        shutil.copytree(CANDIDATES / candidate / "linux-aarch64", snapshots / candidate / "linux-aarch64",
                        symlinks=True, copy_function=transport.copy_snapshot)
    validate_local(snapshots)
    archive = destination / "payload.tar.gz"
    with tarfile.open(archive, "w:gz") as stream:
        stream.add(payload, arcname="payload")
    return archive, transport.receiver.sha(archive)


def plan():
    return transport.TransportPlan(validate_local, package, label="DIST-1",
                                   evidence_directory=".artifacts/dist1/pi-acceptance",
                                   run_action="run-dist1", result_prefix="DIST1_RESULT ",
                                   transfer_timeout=600, run_timeout=2100)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="micasa@100.87.152.94")
    parser.add_argument("--check", action="store_true", help="Verify and package locally without any SSH connection.")
    args = parser.parse_args()
    os.umask(0o077)

    def interrupted(signum, frame):
        raise KeyboardInterrupt(f"Interrupted by signal {signum}")

    for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, interrupted)
    try:
        return transport.perform(args.host, check_only=args.check, plan=plan())
    except (OSError, ValueError) as error:
        print(f"DIST-1 transport failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
