"""Build, select, verify and transfer independent Cerebro Next development candidates."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from zipfile import ZipFile


PROJECT = Path(__file__).resolve().parents[1]
BRANCH = "develop"
BTS_BRANCH = "feature/bts-schema-core"
BTS_BASE = "c36255b49de988e6421df13a3d9a733ae84a8372"
NG1 = ("6f5a8b3f0896f6337f6a6960f4964b3923cf2df4", "a5c10e11d33ec3689d9330ad1a1c35ad11eed142")
CHANNEL = "cerebro-next-development"
DIST = "cerebro-next"
HEX = re.compile(r"[0-9a-f]{64}")
CANDIDATE = re.compile(r"ng-[0-9a-f]{40}")
HOST = re.compile(r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*@)?[A-Za-z0-9][A-Za-z0-9.-]*")
SAFE_REMOTE_PATH = re.compile(r"/[A-Za-z0-9_./-]+")
REMOTE_BUNDLE = Path("/home/ilija/profiles/ilija/cerebro_next/bundle_for_testing")
SSH_OPTIONS = ("-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes")


def _git(project, *args):
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0")
    return subprocess.check_output(["git", "-C", str(project), *args], env=environment)


def _source_commit(project, source_branch=BRANCH, *, expected_commit=None):
    if source_branch == BTS_BRANCH:
        if not isinstance(expected_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", expected_commit):
            raise ValueError("The internal BTS build requires the full reviewed --expected-source-commit.")
    elif expected_commit is not None:
        raise ValueError("The reviewed source commit is only supported on the internal BTS branch.")
    if Path(_git(project, "rev-parse", "--show-toplevel").decode().strip()) != project:
        raise ValueError("Build from the root of the Next checkout.")
    if source_branch in {"main", "master"}:
        raise ValueError("Build development candidates from develop or an explicit task branch.")
    _git(project, "check-ref-format", "--branch", source_branch)
    branch_args = ("HEAD",) if source_branch == BTS_BRANCH else ("--short", "HEAD")
    expected_ref = f"refs/heads/{source_branch}" if source_branch == BTS_BRANCH else source_branch
    if _git(project, "symbolic-ref", *branch_args).decode().strip() != expected_ref:
        raise ValueError(f"Build candidates on {source_branch}.")
    if source_branch not in {BRANCH, BTS_BRANCH}:
        _git(project, "merge-base", "--is-ancestor", BRANCH, "HEAD")
    if _git(project, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError("Commit all source changes before building a candidate.")
    commit = _git(project, "rev-parse", "HEAD").decode().strip()
    if source_branch == BTS_BRANCH:
        if commit != expected_commit or commit == BTS_BASE:
            raise ValueError("HEAD must match the reviewed source commit after the BTS base.")
        _git(project, "merge-base", "--is-ancestor", BTS_BASE, commit)
        _git(project, "merge-base", "--is-ancestor", BRANCH, commit)
    for ancestor in NG1:
        _git(project, "merge-base", "--is-ancestor", ancestor, commit)
    return commit


def _private_directory(path, *, create=False):
    if path.resolve() != path:
        raise ValueError(f"Use a canonical directory: {path}")
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError(f"Use a private development artifact directory: {path}")


def _sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _candidate_path(artifacts, candidate):
    if not isinstance(candidate, str) or not CANDIDATE.fullmatch(candidate):
        raise ValueError("Invalid Next candidate ID.")
    _private_directory(artifacts)
    _private_directory(artifacts / "candidates")
    return artifacts / "candidates" / candidate


def _package(source, output, wheel_source, commit, *, target_options=(), application_wheel=None):
    metadata = source / "pyproject.toml"
    content = metadata.read_text(encoding="utf-8")
    base = tomllib.loads(content)["project"]
    if base["name"] != "cerebro-engine":
        raise ValueError("Unexpected baseline distribution name.")
    content = content.replace('name = "cerebro-engine"', f'name = "{DIST}"', 1)
    content = re.sub(r"(?ms)^\[project\.scripts\]\n.*?(?=^\[|\Z)", "", content)
    development = tomllib.loads(content)["project"]
    if development["name"] != DIST or "scripts" in development:
        raise ValueError("Next packaging must have an independent name and no legacy entry points.")
    metadata.write_text(content, encoding="utf-8")

    wheels = output / "wheels"
    wheels.mkdir()
    pins = source / "scripts/requirements-runtime.txt"
    pip = [sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    environment = {key: value for key, value in os.environ.items() if not key.startswith("PIP_")}
    environment.update(PIP_CONFIG_FILE=os.devnull, SOURCE_DATE_EPOCH="315532800")
    subprocess.run([*pip, "download", "--no-cache-dir", "--only-binary=:all:", "--require-hashes", "--no-index",
                    "--find-links", str(wheel_source), "--dest", str(wheels), *target_options, "-r", str(pins)],
                   check=True, env=environment, stdout=sys.stderr)
    if application_wheel is not None:
        shutil.copyfile(application_wheel, wheels / application_wheel.name)
    else:
        subprocess.run([*pip, "wheel", "--no-cache-dir", "--no-deps", "--no-index", "--no-build-isolation",
                        "--wheel-dir", str(wheels), str(source)], check=True, env=environment, stdout=sys.stderr)
    wheel, = wheels.glob("cerebro_next-*.whl")
    with ZipFile(wheel) as archive:
        package_files = {name for name in archive.namelist() if name.startswith("cerebro/") and not name.endswith("/")}
        source_files = {p.relative_to(source).as_posix() for p in (source / "cerebro").rglob("*.py")}
        if not source_files <= package_files or any(archive.read(name) != (source / name).read_bytes()
                                                    for name in package_files):
            raise ValueError("Wheel package files differ from the Git source.")
    requirements = output / "requirements.txt"
    wheel_hash = _sha(wheel)
    version = development["version"]
    requirements.write_text(pins.read_text(encoding="utf-8").rstrip() + "\n"
                            + f"{DIST}=={version} --hash=sha256:{wheel_hash}\n", encoding="utf-8")
    for name in ("README.md", "PRODUCT.md", "ROADMAP.md", "WORKFLOW.md"):
        shutil.copyfile(source / name, output / name)
    shutil.copyfile(source / "REAL_TEST.txt", output / "REAL_TEST.txt")
    shutil.copyfile(source / "docs/testing/NEXT_TESTER_README.md", output / "TESTER_README.md")
    shutil.copytree(source / "docs", output / "docs")
    shutil.copytree(source / "integrations/hermes", output / "hermes")
    shutil.copyfile(source / "scripts/next_install.py", output / "next_install.py")
    for name in ("cerebro-install", "cerebro-next-install"):
        shutil.copyfile(source / "scripts/cerebro-install", output / name).chmod(0o700)
    manifest = {"format": 2, "channel": CHANNEL, "candidate": f"ng-{commit}", "source_commit": commit,
                "distribution": DIST, "version": version, "wheel": wheel.name,
                "wheel_sha256": wheel_hash, "requirements_sha256": _sha(requirements)}
    (output / "candidate.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    inventory = sorted(path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file())
    sums = output / "SHA256SUMS"
    sums.write_text("".join(f"{_sha(output / name)}  {name}\n" for name in inventory), encoding="ascii")
    return manifest, _sha(sums)


def _verify(project, bundle, digest):
    _private_directory(bundle)
    if not isinstance(digest, str) or not HEX.fullmatch(digest):
        raise ValueError("Use the expected SHA-256 of SHA256SUMS.")
    verifier = runpy.run_path(str(project / "scripts/next_install.py"))["verify_bundle"]
    manifest = verifier(bundle, digest)
    if manifest["candidate"] != bundle.name:
        raise ValueError("The manifest does not identify the candidate directory.")
    return {**manifest, "path": str(bundle), "sha256": digest}


def build(project, artifacts, wheel_source, *, source_branch=BRANCH):
    commit = _source_commit(project, source_branch)
    if not wheel_source.is_dir():
        raise ValueError("Supply an existing offline runtime wheelhouse.")
    _private_directory(artifacts, create=True)
    _private_directory(artifacts / "candidates", create=True)
    candidate = _candidate_path(artifacts, f"ng-{commit}")
    if candidate.exists() or candidate.is_symlink():
        raise ValueError("This commit already has a candidate. Verify or select the existing artifact.")
    with tempfile.TemporaryDirectory(prefix=".build-", dir=artifacts) as directory:
        temporary = Path(directory)
        source = temporary / "source"
        source.mkdir()
        # Build only from the selected Git object, insulated from untracked copies and caches.
        with tarfile.open(fileobj=io.BytesIO(_git(project, "archive", commit)), mode="r:") as snapshot:
            snapshot.extractall(source, filter="data")
        staged = temporary / candidate.name
        staged.mkdir(mode=0o700)
        _, digest = _package(source, staged, wheel_source, commit)
        _verify(project, staged, digest)
        staged.rename(candidate)
    return _verify(project, candidate, digest)


def select(project, artifacts, candidate, digest):
    record = _verify(project, _candidate_path(artifacts, candidate), digest)
    pointer = {"candidate": candidate, "sha256": digest}
    fd, temporary = tempfile.mkstemp(prefix=".current-", dir=artifacts)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(pointer, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, artifacts / "current.json")
    finally:
        Path(temporary).unlink(missing_ok=True)
    return record


def verify(project, artifacts):
    _private_directory(artifacts)
    pointer = artifacts / "current.json"
    info = pointer.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
            or info.st_size > 1024):
        raise ValueError("Invalid private Next candidate selector.")
    selection = json.loads(pointer.read_text(encoding="utf-8"))
    if not isinstance(selection, dict) or selection.keys() != {"candidate", "sha256"}:
        raise ValueError("Invalid Next candidate selector contents.")
    return _verify(project, _candidate_path(artifacts, selection["candidate"]), selection["sha256"])


def transfer(project, artifacts, host, *, print_only=False):
    if not HOST.fullmatch(host):
        raise ValueError("Use an SSH host or user@host without SSH options.")
    selected = verify(project, artifacts)
    if selected["format"] != 2:
        raise ValueError("Build and select a Next candidate with transfer-receipt support.")
    destination = shlex.quote(str(REMOTE_BUNDLE))
    if print_only:
        return {**selected, "host": host, "destination": str(REMOTE_BUNDLE)}
    helper = (project / "scripts/publish_vm_bundle.py").read_bytes()
    ssh = ["ssh", *SSH_OPTIONS, "--", host]
    outcome = subprocess.run([*ssh, f"python3 -I - stage {destination} --next"], input=helper,
                             stdout=subprocess.PIPE, check=True)
    stage = outcome.stdout.decode("utf-8").strip()
    path = Path(stage)
    if (not SAFE_REMOTE_PATH.fullmatch(stage) or ".." in path.parts or stage != str(path)
            or path.parent != REMOTE_BUNDLE.parent
            or not re.fullmatch(r"\.cerebro-incoming-[0-9a-f]{32}", path.name)):
        raise ValueError("The VM returned an invalid Next staging directory.")
    subprocess.run(["scp", *SSH_OPTIONS, "-r", "--", f"{selected['path']}/.", f"{host}:{stage}/"], check=True)
    if verify(project, artifacts) != selected:
        raise ValueError("The selected Next candidate changed during transfer. The active VM bundle was preserved.")
    subprocess.run([*ssh, f"python3 -I - publish {destination} {shlex.quote(stage)} {selected['sha256']} --next"],
                   input=helper, check=True, stdout=sys.stderr)
    return {**selected, "host": host, "destination": str(REMOTE_BUNDLE)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, default=PROJECT / ".artifacts/next")
    actions = parser.add_subparsers(dest="action", required=True)
    package = actions.add_parser("build")
    package.add_argument("--wheel-source", type=Path, required=True)
    package.add_argument("--source-branch", default=BRANCH, help="Explicit clean task branch descended from develop; no integration implied.")
    choose = actions.add_parser("select")
    choose.add_argument("candidate")
    choose.add_argument("--sha256", required=True)
    actions.add_parser("verify")
    send = actions.add_parser("transfer")
    send.add_argument("--host", required=True)
    send.add_argument("--print", action="store_true", dest="print_only")
    args = parser.parse_args()
    paths = args.artifacts.absolute()
    try:
        if args.action == "build":
            result = build(PROJECT, paths, args.wheel_source.resolve(), source_branch=args.source_branch)
        elif args.action == "select":
            result = select(PROJECT, paths, args.candidate, args.sha256)
        elif args.action == "verify":
            result = verify(PROJECT, paths)
        else:
            result = transfer(PROJECT, paths, args.host, print_only=args.print_only)
    except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Next candidate failed: {error}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
