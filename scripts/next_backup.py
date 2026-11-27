"""Back up the committed Cerebro Next development branch and verify an offline restore."""

import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory


PROJECT = Path(__file__).resolve().parents[1]
BRANCH = "feature/ai-interface"
BRANCH_REF = f"refs/heads/{BRANCH}"
REQUIRED_COMMITS = (
    "6f5a8b3f0896f6337f6a6960f4964b3923cf2df4",
    "a5c10e11d33ec3689d9330ad1a1c35ad11eed142",
)
_HEX_COMMIT = re.compile(r"[0-9a-f]{40}")


def _git(directory: Path, *arguments: str) -> str:
    environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", "-c", f"core.hooksPath={os.devnull}", "-C", str(directory), *arguments],
        env=environment, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"Git {arguments[0]} failed.")
    return result.stdout.strip()


def _check_checkout(repository: Path) -> str:
    if Path(_git(repository, "rev-parse", "--show-toplevel")).resolve() != repository.resolve():
        raise ValueError("Select the root of the development checkout.")
    if _git(repository, "symbolic-ref", "HEAD") != BRANCH_REF:
        raise ValueError(f"Check out {BRANCH} before backing it up.")
    if _git(repository, "status", "--porcelain=v1", "--untracked-files=all"):
        raise ValueError("Commit all development source changes before backing up.")
    tip = _git(repository, "rev-parse", "HEAD")
    for commit in REQUIRED_COMMITS:
        try:
            _git(repository, "merge-base", "--is-ancestor", commit, tip)
        except ValueError as exc:
            raise ValueError(f"The branch is missing required NG1 commit {commit}.") from exc
    return tip


def _sidecar(bundle: Path) -> Path:
    if not bundle.name.endswith(".gitbundle") or any(character in bundle.name for character in "\n\r\\"):
        raise ValueError("Select a .gitbundle filename without line breaks or backslashes.")
    return bundle.with_name(bundle.name + ".sha256")


@contextmanager
def _read_file(path: Path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as incoming:
        if not stat.S_ISREG(os.fstat(incoming.fileno()).st_mode):
            raise ValueError(f"Expected a regular backup file: {path}")
        yield incoming


def _sha256(path: Path) -> str:
    with _read_file(path) as incoming:
        return hashlib.file_digest(incoming, "sha256").hexdigest()


def _checksum_record(bundle: Path, digest: str) -> bytes:
    return f"{digest}  {bundle.name}\n".encode("utf-8")


def _bundle_tip(path: Path) -> str:
    heads = _git(path.parent, "bundle", "list-heads", str(path)).splitlines()
    if len(heads) != 1 or not heads[0].endswith(f" {BRANCH_REF}"):
        raise ValueError(f"The backup must contain only the {BRANCH} branch ref.")
    commit = heads[0].split()[0]
    if not _HEX_COMMIT.fullmatch(commit):
        raise ValueError("The backup branch commit is malformed.")
    return commit


def _clone_and_check(bundle: Path, destination: Path, expected_tip: str) -> str:
    _git(bundle.parent, "clone", "--no-local", "--single-branch", "--branch", BRANCH,
         "--", str(bundle), str(destination))
    _git(destination, "remote", "remove", "origin")
    _git(destination, "fsck", "--full", "--strict")
    if _check_checkout(destination) != expected_tip:
        raise ValueError("The restored checkout differs from the backed-up commit.")
    return expected_tip


def _fsync(path: Path) -> None:
    with path.open("rb") as stream:
        os.fsync(stream.fileno())


def create(repository: Path, destination: Path) -> str:
    """Publish a Git bundle and its checksum only after a verified test restore."""
    destination = destination.absolute()
    sidecar = _sidecar(destination)
    if os.path.lexists(destination) or os.path.lexists(sidecar):
        raise FileExistsError("Choose an unused backup bundle and checksum path.")
    expected_tip = _check_checkout(repository)
    with TemporaryDirectory(prefix=".cerebro-next-backup-", dir=destination.parent) as work:
        staging = Path(work)
        bundle = staging / destination.name
        checksum = staging / sidecar.name
        _git(repository, "bundle", "create", str(bundle), BRANCH_REF)
        bundle.chmod(0o600)
        if _bundle_tip(bundle) != expected_tip:
            raise ValueError("The branch changed while the backup was being built.")
        digest = _sha256(bundle)
        _clone_and_check(bundle, staging / "restore-checkout", expected_tip)
        if _sha256(bundle) != digest:
            raise ValueError("The backup bundle changed during its test restore.")
        checksum.write_bytes(_checksum_record(destination, digest))
        checksum.chmod(0o600)
        _fsync(bundle)
        _fsync(checksum)
        os.link(checksum, sidecar)
        try:
            os.link(bundle, destination)
        except OSError:
            sidecar.unlink()
            raise
        descriptor = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    return expected_tip


@contextmanager
def _verified_bundle(source: Path):
    """Pin the verified bytes in private staging for subsequent Git commands."""
    with TemporaryDirectory(prefix="cerebro-next-verify-") as work:
        staging = Path(work)
        bundle = staging / source.name
        with _read_file(_sidecar(source)) as incoming:
            record_limit = len(os.fsencode(source.name)) + 68
            record = incoming.read(record_limit)
        with _read_file(source) as incoming, bundle.open("xb") as output:
            shutil.copyfileobj(incoming, output)
        if record != _checksum_record(source, _sha256(bundle)):
            raise ValueError("Backup bundle SHA-256 does not match its checksum file.")
        yield bundle, _bundle_tip(bundle), staging


def verify(source: Path) -> str:
    """Check integrity by restoring the bundled history in a temporary checkout."""
    with _verified_bundle(source) as (bundle, commit, staging):
        return _clone_and_check(bundle, staging / "restore-checkout", commit)


def restore(source: Path, destination: Path) -> str:
    """Restore a verified backup to a previously absent directory."""
    destination = destination.absolute()
    with _verified_bundle(source) as (bundle, commit, _):
        destination.mkdir(mode=0o700)
        try:
            return _clone_and_check(bundle, destination, commit)
        except (OSError, ValueError):
            shutil.rmtree(destination)
            raise


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Source history only. Keep workspace data and ignored build artifacts in separate backups. "
               "Store this backup and its SHA-256 record together in a trusted location.",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    create_action = actions.add_parser("create", help="Back up the clean committed NG development branch.")
    create_action.add_argument("--destination", type=Path, required=True)
    verify_action = actions.add_parser("verify", help="Verify the checksum and perform an offline test restore.")
    verify_action.add_argument("--bundle", type=Path, required=True)
    restore_action = actions.add_parser("restore", help="Restore the branch offline to an absent directory.")
    restore_action.add_argument("--bundle", type=Path, required=True)
    restore_action.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "create":
            tip = create(PROJECT, args.destination)
        elif args.action == "verify":
            tip = verify(args.bundle)
        else:
            tip = restore(args.bundle, args.destination)
    except (OSError, ValueError) as exc:
        print(f"NG backup {args.action} failed: {exc}", file=sys.stderr)
        return 1
    print(f"Verified {BRANCH} at {tip}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
