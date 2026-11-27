"""Verify and explicitly designate a sealed candidate in the primary release checkout."""

import argparse
import ast
from email.parser import BytesParser
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
RELEASE_BRANCH = "release/cerebro"
SEAL = "SHA256SUMS"
POINTER = "current.json"
HASH = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
BUNDLE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
FILE_PATH = re.compile(r"[A-Za-z0-9_./-]+")
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){2}")
MODULE_NAME = re.compile(r"[a-z][a-z_]*")
PIN = re.compile(rb"([a-z][a-z0-9-]*)==([^\s]+) --hash=sha256:([0-9a-f]{64})")
DISTRIBUTION = "cerebro_engine"
COPIED_FILES = {
    "install.sh": "scripts/install_bundle.sh",
    "install_cli.py": "scripts/install_cli.py",
    "install_layout.py": "cerebro/install_layout.py",
    "uninstall.sh": "uninstall.sh",
    "pull_bundle.py": "scripts/pull_bundle.py",
    "REAL_TEST.txt": "REAL_TEST.txt",
    "README.md": "README.md",
    "PRODUCT.md": "PRODUCT.md",
    "ROADMAP.md": "ROADMAP.md",
    "WORKFLOW.md": "WORKFLOW.md",
    "TESTER_README.md": "docs/testing/TESTER_README.md",
    "protocol-example/example_inventory.py": "tests/protocol_v1/example_inventory.py",
    "protocol-example/run_vm_example.py": "tests/protocol_v1/run_vm_example.py",
}
CANONICAL_DOCS = {
    "docs/skills/cerebro-application/SKILL.md": "cerebro/skills/application.md",
    "docs/skills/GRAPH.md": "cerebro/skills/graph.md",
}
DELIVERY_INPUTS = (
    "cerebro", "docs", "pyproject.toml", "README.md", "PRODUCT.md", "ROADMAP.md",
    "WORKFLOW.md", "REAL_TEST.txt", "copy_to_vm.sh", "uninstall.sh",
    "scripts/build_bundle.py", "scripts/release_candidate.py", "scripts/publish_vm_bundle.py",
    "scripts/install_bundle.sh", "scripts/install_cli.py", "scripts/requirements-runtime.txt",
    "scripts/pull_bundle.py", "tests/protocol_v1/example_inventory.py",
    "tests/protocol_v1/run_vm_example.py",
)
SEALED_CHECKOUT_CHANGES = (
    "REAL_TEST.txt", "CHANGELOG.md", "README.md", "PRODUCT.md", "ROADMAP.md",
    "WORKFLOW.md", "docs/**/*.md", "docs/testing/kopiranje-vm.txt",
    # The local verifier and its tests do not ship in the bundle.
    "scripts/release_candidate.py", "tests/test_release_candidate.py",
)


def _git(project, *arguments, check=True):
    env = {key: value for key, value in os.environ.items()
           if key not in {"GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}}
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(project), *arguments],
        capture_output=True, env=env, check=check,
    )
    return result.stdout if check else result.returncode


def _source_matches(project, source, revision, allowed_changes):
    exclusions = [f":(exclude,glob){path}" for path in allowed_changes]
    return _git(project, "diff", "--quiet", "--no-ext-diff", "--ignore-submodules=none",
                source, revision, "--", ".", *exclusions, check=False) == 0


def _checkout(project, source, *, sealed=False):
    try:
        git_dir, common_dir, top = (
            Path(result).resolve() for result in _git(
                project, "rev-parse", "--path-format=absolute", "--absolute-git-dir",
                "--git-common-dir", "--show-toplevel",
            ).decode().splitlines()
        )
        branch = _git(project, "symbolic-ref", "--short", "HEAD").decode().strip()
    except (ValueError, subprocess.CalledProcessError) as exc:
        raise ValueError("The release requires the primary Git checkout on release/cerebro.") from exc
    if git_dir != common_dir or top != project or branch != RELEASE_BRANCH:
        raise ValueError("The release requires the primary Git checkout on release/cerebro.")
    if _git(project, "status", "--porcelain", "--untracked-files=all", "--",
            *DELIVERY_INPUTS, "CHANGELOG.md").strip():
        raise ValueError("Commit changes to release sources and tester documentation before delivery.")
    head = _git(project, "rev-parse", "HEAD").decode().strip()
    if not COMMIT.fullmatch(source):
        raise ValueError("The candidate source must be a full Git commit SHA.")
    if _git(project, "merge-base", "--is-ancestor", source, head, check=False) != 0:
        raise ValueError("The candidate source commit is outside the authoritative checkout history.")
    allowed_changes = SEALED_CHECKOUT_CHANGES if sealed else ("REAL_TEST.txt",)
    if not _source_matches(project, source, head, allowed_changes):
        raise ValueError("The candidate source is stale. The release checkout changed outside the permitted paths.")
    return head


def _ordinary_directory(path):
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(f"Expected a regular directory at {path}.")
    return path


def _ordinary_file(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"Expected a regular file at {path}.")
    return path


def _hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _walk_error(exc):
    raise exc


def _file_hashes(bundle):
    _ordinary_directory(bundle)
    hashes = {}
    for directory, subdirectories, files in os.walk(bundle, followlinks=False, onerror=_walk_error):
        directory = Path(directory)
        for name in (*subdirectories, *files):
            path = directory / name
            relative = path.relative_to(bundle).as_posix()
            if not FILE_PATH.fullmatch(relative):
                raise ValueError(f"Unsafe bundle path: {relative!r}.")
            (_ordinary_directory if name in subdirectories else _ordinary_file)(path)
            if name in files and relative != SEAL:
                hashes[relative] = _hash(path)
    return hashes


def _checksums(hashes):
    return "".join(f"{digest}  {path}\n" for path, digest in sorted(hashes.items())).encode("ascii")


def _archive_source(project, revision):
    archived = _git(project, "archive", "--format=tar", revision, *DELIVERY_INPUTS)
    with tarfile.open(fileobj=BytesIO(archived)) as tree:
        return {member.name: tree.extractfile(member).read() for member in tree if member.isfile()}


def _sealed_source(project, bundle, source_commit, head):
    source = _archive_source(project, source_commit)
    report = _ordinary_file(bundle / "REAL_TEST.txt").read_bytes()
    if report == source["REAL_TEST.txt"]:
        return source

    # The final report may have been committed after the build, before sealing.
    revisions = _git(project, "log", "--format=%H", "--full-history", "--ancestry-path",
                     f"{source_commit}..{head}", "--", "REAL_TEST.txt").decode().splitlines()
    for revision in revisions:
        if not _source_matches(project, source_commit, revision, ("REAL_TEST.txt",)):
            continue
        if (_git(project, "cat-file", "-e", f"{revision}:REAL_TEST.txt", check=False) == 0
                and _archive_source(project, revision).get("REAL_TEST.txt") == report):
            source["REAL_TEST.txt"] = report
            return source
    raise ValueError("The sealed REAL_TEST.txt does not match the source or an eligible final-report commit.")


def _packaged_source(path):
    if not path.startswith("cerebro/"):
        return False
    if path.endswith(".py"):
        return True
    parts = PurePosixPath(path).parts
    return (len(parts) == 3 and parts[:2] == ("cerebro", "skills") and path.endswith(".md")
            or len(parts) == 5 and parts[:3] == ("cerebro", "modules", "catalog")
            and parts[-1] in {"module.json", "SKILL.md", "skillInit.md"})


def _verify_copied_files(bundle, hashes, source):
    copied = {path: path for path in source if path.startswith("docs/")}
    copied.update({path: src for path, src in CANONICAL_DOCS.items() if path in source})
    copied.update(COPIED_FILES)
    for path, src in copied.items():
        if path not in hashes or src not in source or (bundle / path).read_bytes() != source[src]:
            raise ValueError(f"Bundled file does not match the designated Git source: {path}.")
    if any(path not in copied and path != "requirements.txt" and not path.startswith("wheels/") for path in hashes):
        raise ValueError("The bundle contains files outside the designated Git source.")


def _pinned_wheels(bundle, hashes, engine_version, source):
    pins = {}
    requirements = (bundle / "requirements.txt").read_bytes()
    app_name = f"wheels/{DISTRIBUTION}-{engine_version}-py3-none-any.whl"
    app_hash = hashes.get(app_name)
    if not app_hash:
        raise ValueError("The Engine wheel does not match the designated Git version.")
    expected = source["scripts/requirements-runtime.txt"] + (
        f"cerebro-engine=={engine_version} --hash=sha256:{app_hash}\n".encode("ascii")
    )
    if requirements != expected:
        raise ValueError("The pinned requirements do not match the designated Git source and Engine wheel.")
    for line in requirements.splitlines():
        if not line.strip() or line.startswith(b"#"):
            continue
        pin = PIN.fullmatch(line)
        if pin is None:
            raise ValueError("Every runtime requirement must have a pinned version and SHA-256.")
        name, version, digest = (value.decode("ascii") for value in pin.groups())
        key = name.replace("-", "_"), version
        if key in pins:
            raise ValueError(f"Duplicate runtime requirement: {name}.")
        pins[key] = digest
    for path in hashes:
        if not path.startswith("wheels/"):
            continue
        wheel = PurePosixPath(path)
        tag = wheel.stem.split("-")
        if len(wheel.parts) != 2 or wheel.suffix != ".whl" or len(tag) not in (5, 6):
            raise ValueError(f"Unexpected wheel path: {path}.")
        if pins.pop(tuple(tag[:2]), None) != hashes[path]:
            raise ValueError(f"Wheel does not match its SHA-256 pin: {path}.")
    if pins:
        raise ValueError("Pinned runtime wheels are missing from the candidate.")
    return app_name


def _module_versions(sources):
    tree = ast.parse(sources["cerebro/modules/registration.py"])
    imports = {
        alias.asname or alias.name: (f"{node.module.replace('.', '/')}/__init__.py", alias.name)
        for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
        for alias in node.names
    }
    modules = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "ModuleDeclaration" and len(node.args) >= 2):
            continue
        name, version = node.args[:2]
        if isinstance(version, ast.Name):
            path, exported_name = imports[version.id]
            assignments = ast.parse(sources[path]).body
            version, = (
                statement.value for statement in assignments if isinstance(statement, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == exported_name for target in statement.targets)
            )
        name, version = ast.literal_eval(name), ast.literal_eval(version)
        if not (isinstance(name, str) and MODULE_NAME.fullmatch(name)
                and isinstance(version, str) and VERSION.fullmatch(version)) or name in modules:
            raise ValueError("Invalid packaged module declaration.")
        modules[name] = version
    if not {"assets", "notes", "projects", "shopping"} <= modules.keys():
        raise ValueError("Required module declarations are missing from the wheel.")
    return modules


def _app_metadata(wheel_path, version, source):
    packaged = {path for path in source if _packaged_source(path)}
    metadata_dir = f"{DISTRIBUTION}-{version}.dist-info/"
    with zipfile.ZipFile(wheel_path) as wheel:
        members = wheel.namelist()
        if len(set(members)) != len(members):
            raise ValueError("The Engine wheel contains repeated file names.")
        if not packaged <= set(members):
            raise ValueError("The Engine wheel is missing packaged source files.")
        for member in wheel.infolist():
            if (member.filename not in packaged
                    and (PurePosixPath(member.filename).parts[:-1] != (metadata_dir.rstrip("/"),)
                         or not FILE_PATH.fullmatch(member.filename)
                         or PurePosixPath(member.filename).name in {".", ".."})):
                raise ValueError(f"Unexpected Engine wheel member: {member.filename!r}.")
            if stat.S_ISLNK(member.external_attr >> 16):
                raise ValueError("The Engine wheel contains a symbolic link.")
        packaged_bytes = {name: wheel.read(name) for name in packaged}
        for name, data in packaged_bytes.items():
            if data != source[name]:
                raise ValueError(f"Engine wheel source differs from the designated Git commit: {name}.")
        metadata = BytesParser().parsebytes(wheel.read(f"{metadata_dir}METADATA"))
        if metadata["Version"] != version or metadata["Name"] != "cerebro-engine":
            raise ValueError("Invalid Engine wheel metadata: distribution name or version differs.")
        return _module_versions(packaged_bytes)


def _bundle_dir(project, name):
    if not BUNDLE_ID.fullmatch(name) or name == "history":
        raise ValueError("Specify a safe top-level candidate directory name under dist/.")
    return _ordinary_directory(_ordinary_directory(project / "dist") / name)


def _atomic_write(path, contents, *, replace):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}-", delete=False) as output:
        temporary = Path(output.name)
        try:
            with output:
                output.write(contents)
                output.flush()
                os.fsync(output.fileno())
            if replace:
                os.replace(temporary, path)
            else:
                os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _candidate_details(bundle, source, source_commit):
    version = tomllib.loads(source["pyproject.toml"].decode())["project"]["version"]
    if not VERSION.fullmatch(version) or not bundle.name.startswith(f"cerebro-{version}-"):
        raise ValueError("The candidate name must identify the Engine version from the designated source.")
    hashes = _file_hashes(bundle)
    _verify_copied_files(bundle, hashes, source)
    app_name = _pinned_wheels(bundle, hashes, version, source)
    module_versions = _app_metadata(bundle / app_name, version, source)
    checksums = _checksums(hashes)
    record = {
        "bundle_id": bundle.name,
        "engine_version": version,
        "source_commit": source_commit,
        "wheel_sha256": hashes[app_name],
        "requirements_sha256": hashes["requirements.txt"],
        "checksums_sha256": hashlib.sha256(checksums).hexdigest(),
        "module_versions": module_versions,
    }
    return record, checksums


def publish(project, bundle_id, source_commit):
    head = _checkout(project, source_commit)
    bundle = _bundle_dir(project, bundle_id)
    pointer = project / "dist" / POINTER
    if pointer.exists() or pointer.is_symlink():
        _ordinary_file(pointer)
    record, checksums = _candidate_details(bundle, _archive_source(project, head), source_commit)
    seal = bundle / SEAL
    if seal.exists():
        if _ordinary_file(seal).read_bytes() != checksums:
            raise ValueError("A sealed candidate cannot be overwritten. Build into a new directory.")
    else:
        _atomic_write(seal, checksums, replace=False)
    _atomic_write(pointer, (json.dumps(record, indent=2, sort_keys=True) + "\n").encode(), replace=True)
    return record


def _read_pointer(project):
    try:
        pointer = _ordinary_file(_ordinary_directory(project / "dist") / POINTER)
    except FileNotFoundError as exc:
        raise ValueError("No authoritative release candidate is designated in dist/current.json.") from exc
    if pointer.stat().st_size > 8192:
        raise ValueError("Invalid authoritative candidate manifest.")
    record = json.loads(pointer.read_bytes())
    expected = {"bundle_id": BUNDLE_ID, "engine_version": VERSION, "source_commit": COMMIT,
                "wheel_sha256": HASH, "requirements_sha256": HASH, "checksums_sha256": HASH}
    if (not isinstance(record, dict) or record.keys() != expected.keys() | {"module_versions"}
            or any(not isinstance(record[key], str) or not validation.fullmatch(record[key])
                   for key, validation in expected.items())):
        raise ValueError("Invalid authoritative candidate manifest.")
    modules = record["module_versions"]
    if (not isinstance(modules, dict) or not {"assets", "notes", "projects", "shopping"} <= modules.keys()
            or any(not MODULE_NAME.fullmatch(name) or not isinstance(version, str) or not VERSION.fullmatch(version)
                   for name, version in modules.items())):
        raise ValueError("Invalid module versions in authoritative candidate manifest.")
    return record


def verify(project):
    record = _read_pointer(project)
    source_commit = record["source_commit"]
    head = _checkout(project, source_commit, sealed=True)
    bundle = _bundle_dir(project, record["bundle_id"])
    seal = _ordinary_file(bundle / SEAL)
    source = _sealed_source(project, bundle, source_commit, head)
    expected, checksums = _candidate_details(bundle, source, source_commit)
    if seal.read_bytes() != checksums or record != expected:
        raise ValueError("The designated candidate failed package integrity verification.")
    return record


def _summary(record):
    modules = ", ".join(f"{name} {version}" for name, version in sorted(record["module_versions"].items()))
    return "|".join([*(record[key] for key in ("bundle_id", "engine_version", "source_commit", "wheel_sha256",
                                              "requirements_sha256", "checksums_sha256")), modules])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("verify", help="Verify the designated candidate and print its metadata.")
    designation = commands.add_parser("publish", help="Seal and explicitly designate a reviewed bundle.")
    designation.add_argument("bundle_id", help="Top-level directory name under dist/.")
    designation.add_argument("source_commit", help="Full Git SHA of the wheel source.")
    args = parser.parse_args()
    try:
        result = (verify(PROJECT) if args.command == "verify"
                  else publish(PROJECT, args.bundle_id, args.source_commit))
    except (OSError, ValueError, KeyError, SyntaxError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Release candidate error: {exc}\n")
    print(_summary(result))


if __name__ == "__main__":
    main()
