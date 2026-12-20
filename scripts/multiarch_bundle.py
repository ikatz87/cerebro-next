"""Build immutable offline CPython 3.12 Linux bundles without changing Next selection."""

import argparse
import ast
from email.parser import BytesHeaderParser
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from urllib.parse import urlparse
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

sys.dont_write_bytecode = True

# Support isolated execution from a checkout; never search the working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import next_candidate as candidate  # noqa: E402
import next_install as installer  # noqa: E402
import private_runtime as private  # noqa: E402


ARCHITECTURES = ("x86_64", "aarch64")
PROJECT = Path(__file__).resolve().parents[1]
LOCKS = Path("scripts/locks")
BTS_VERSION = "1.0.0a5.dev1"


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def target(architecture):
    return {"format": 1, "os": "linux", "architecture": architecture,
            "implementation": "cpython", "python": "3.12", "abi": "cp312",
            "libc": "glibc", "minimum_glibc": "2.34"}


def read_lock(project, architecture):
    lock = json.loads((project / LOCKS / f"linux-{architecture}.json").read_text())
    if lock.keys() != {"format", "target", "wheels"} or lock["format"] != 1 or lock["target"] != target(architecture):
        raise ValueError("Invalid dependency lock target.")
    installer.validate_target(lock["target"], [entry["filename"] for entry in lock["wheels"]])
    expected = {}
    for line in (project / "scripts/requirements-runtime.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            match = installer._REQUIREMENT.fullmatch(line)
            if match is None:
                raise ValueError("Invalid baseline runtime requirement.")
            name, version, _ = match.groups()
            expected[name] = version
    if architecture == "x86_64":
        expected["pillow"] = "13.0.0"
    found = {}
    for entry in lock["wheels"]:
        if entry.keys() != {"name", "version", "filename", "sha256", "url", "index"}:
            raise ValueError("Invalid dependency provenance fields.")
        name, version, filename = entry["name"], entry["version"], entry["filename"]
        if name in found or Path(filename).name != filename or not filename.endswith(".whl"):
            raise ValueError("Invalid or duplicate locked wheel.")
        if not installer._DIGEST.fullmatch(entry["sha256"]):
            raise ValueError("Invalid locked wheel SHA-256.")
        if (entry["index"] != f"https://pypi.org/pypi/{name}/{version}/json"
                or urlparse(entry["url"]).scheme != "https"
                or urlparse(entry["url"]).netloc != "files.pythonhosted.org"
                or not entry["url"].endswith("/" + filename)):
            raise ValueError("Untrusted dependency provenance URL.")
        normalized = name.replace("-", "_")
        if not filename.startswith(f"{normalized}-{version}-"):
            raise ValueError("Locked wheel identity mismatch.")
        found[name] = version
    if found != expected:
        raise ValueError("Dependency locks differ from baseline distribution versions.")
    return lock


def fetch(project, cache, *, audit=False, architecture=None):
    """Verify PyPI index provenance and retrieve only exact, reviewed locked wheels."""
    cache.mkdir(parents=True, exist_ok=True)
    checked = set()
    architectures = ARCHITECTURES if architecture is None else (architecture,)
    for selected in architectures:
        lock = read_lock(project, selected)
        for entry in lock["wheels"]:
            if entry["filename"] in checked:
                continue
            with urlopen(entry["index"], timeout=60) as response:
                metadata = json.load(response)
            matches = [asset for asset in metadata["urls"] if asset["filename"] == entry["filename"]]
            if (len(matches) != 1 or matches[0]["digests"]["sha256"] != entry["sha256"]
                    or matches[0]["url"] != entry["url"] or matches[0].get("yanked")):
                raise ValueError("PyPI provenance mismatch: " + entry["filename"])
            path = cache / entry["filename"]
            if not path.exists():
                if audit:
                    raise ValueError("Missing cached wheel: " + path.name)
                with urlopen(entry["url"], timeout=120) as response:
                    payload = response.read()
                if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
                    raise ValueError("Downloaded wheel digest mismatch.")
                with path.open("xb") as stream:
                    stream.write(payload)
            if candidate._sha(path) != entry["sha256"]:
                raise ValueError("Cached wheel digest mismatch: " + path.name)
            checked.add(path.name)
    return {"verified_pypi_wheels": len(checked), "cache": str(cache)}


def seal(bundle):
    inventory = sorted(path.relative_to(bundle).as_posix() for path in bundle.rglob("*")
                       if path.is_file() and path.name != "SHA256SUMS")
    (bundle / "SHA256SUMS").write_text("".join(f"{candidate._sha(bundle / name)}  {name}\n"
                                                for name in inventory), encoding="ascii")
    return candidate._sha(bundle / "SHA256SUMS")


def verify(bundle, digest, *, internal_bts=False):
    data = installer.verify_bundle(bundle, digest)
    if data["format"] not in {3, 4}:
        raise ValueError("Expected a multi-architecture release bundle.")
    if data["format"] == 4:
        private.descriptor(json.loads((bundle / "runtime.json").read_text()))
    lock = json.loads((bundle / "dependency-lock.json").read_text())
    platform = json.loads((bundle / "target.json").read_text())
    if lock["target"] != platform:
        raise ValueError("Dependency lock target mismatch.")
    actual = {path.name: candidate._sha(path) for path in (bundle / "wheels").iterdir()
              if path.name != data["wheel"]}
    if actual != {entry["filename"]: entry["sha256"] for entry in lock["wheels"]}:
        raise ValueError("Dependency provenance does not match wheel inventory.")
    if internal_bts:
        if data["format"] != 4 or platform != target("x86_64"):
            raise ValueError("Expected an internal BTS Linux x86_64 private-runtime bundle.")
        source = json.loads((bundle / "source.json").read_text())
        if source != {"source_branch": candidate.BTS_BRANCH, "source_commit": data["source_commit"]}:
            raise ValueError("Internal BTS bundle source identity mismatch.")
        if data["version"] != BTS_VERSION:
            raise ValueError(f"Internal BTS manifest and installation pin must use {BTS_VERSION}.")
        with ZipFile(bundle / "wheels" / data["wheel"]) as wheel:
            metadata_files = [name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")]
            if metadata_files != [f"cerebro_next-{BTS_VERSION}.dist-info/METADATA"]:
                raise ValueError("Invalid internal BTS wheel metadata path.")
            metadata = BytesHeaderParser().parsebytes(wheel.read(metadata_files[0]))
            if metadata.get_all("Version") != [BTS_VERSION]:
                raise ValueError(f"Internal BTS wheel metadata must use version {BTS_VERSION}.")
    return {**data, "target": platform, "path": str(bundle), "sha256": digest}


def pin_bootstrap_runtime(bundle, runtime):
    """Embed the verified private Python identity in both offline entry points."""
    private.descriptor(runtime)
    for name in ("cerebro-install", "cerebro-next-install"):
        entry = bundle / name
        script = entry.read_text()
        for token, key in (("@RUNTIME_ARCH@", "architecture"), ("@RUNTIME_ARCHIVE@", "archive"),
                           ("@RUNTIME_SHA256@", "sha256")):
            if script.count(token) != 1:
                raise ValueError(f"Missing bootstrap runtime placeholder in {name}: {token}")
            script = script.replace(token, runtime[key])
        entry.write_text(script)


def source_commit(project, source_branch):
    """Validate BTS provenance even when develop exists only as a tracking ref."""
    if source_branch != "delivery/bts-installer-001":
        return candidate._source_commit(project, source_branch)
    git = candidate._git
    if Path(git(project, "rev-parse", "--show-toplevel").decode().strip()) != project:
        raise ValueError("Build from the root of the Next checkout.")
    if git(project, "symbolic-ref", "--short", "HEAD").decode().strip() != source_branch:
        raise ValueError(f"Build candidates on {source_branch}.")
    if git(project, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError("Commit all source changes before building a candidate.")
    commit = git(project, "rev-parse", "HEAD").decode().strip()
    try:
        develop = git(project, "rev-parse", "--verify", "refs/heads/develop^{commit}").decode().strip()
    except subprocess.CalledProcessError:
        develop = git(project, "rev-parse", "--verify", "refs/remotes/origin/develop^{commit}").decode().strip()
    for ancestor in (develop, *candidate.NG1):
        git(project, "merge-base", "--is-ancestor", ancestor, commit)
    return commit


def check_bts_source_version(source):
    project = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    module = ast.parse((source / "cerebro/__init__.py").read_text(encoding="utf-8"))
    versions = [node.value.value for node in module.body
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                and any(isinstance(name, ast.Name) and name.id == "__version__" for name in node.targets)]
    if project["version"] != BTS_VERSION or versions != [BTS_VERSION]:
        raise ValueError(f"Both internal BTS source version declarations must use {BTS_VERSION}.")


def build(project, artifacts, cache, runtime_source=None, *, source_branch=None, architecture=None,
          internal_bts=False, expected_source_commit=None):
    if architecture is not None and architecture not in ARCHITECTURES:
        raise ValueError(f"Unsupported build architecture: {architecture}")
    if internal_bts:
        if source_branch not in {None, candidate.BTS_BRANCH}:
            raise ValueError(f"Internal BTS builds require {candidate.BTS_BRANCH}.")
        if architecture not in {None, "x86_64"} or runtime_source is None:
            raise ValueError("Internal BTS builds require Linux x86_64 and --runtime-source.")
        architecture = "x86_64"
        source_branch = candidate.BTS_BRANCH
        commit = candidate._source_commit(project, source_branch, expected_commit=expected_source_commit)
    else:
        if expected_source_commit is not None:
            raise ValueError("--expected-source-commit requires --internal-bts.")
        commit = source_commit(project, source_branch or candidate.BRANCH)
    architectures = ARCHITECTURES if architecture is None else (architecture,)
    artifacts.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = artifacts / f"ng-{commit}"
    if os.path.lexists(destination):
        raise ValueError("Release artifacts already exist for this commit; never overwrite them.")
    records = []
    with tempfile.TemporaryDirectory(prefix=".multiarch-", dir=artifacts) as temporary:
        stage = Path(temporary)
        release = stage / destination.name
        release.mkdir(mode=0o700)
        application_wheel = None
        for architecture in architectures:
            source = stage / architecture
            source.mkdir()
            with tarfile.open(fileobj=io.BytesIO(candidate._git(project, "archive", commit)), mode="r:") as archive:
                archive.extractall(source, filter="data")
            if internal_bts:
                check_bts_source_version(source)
            lock = read_lock(source, architecture)
            for entry in lock["wheels"]:
                if candidate._sha(cache / entry["filename"]) != entry["sha256"]:
                    raise ValueError("Cached dependency differs from reviewed provenance lock.")
            pins = source / "scripts/requirements-runtime.txt"
            pins.write_text("".join(f"{entry['name']}=={entry['version']} --hash=sha256:{entry['sha256']}\n"
                                    for entry in lock["wheels"]), encoding="ascii")
            bundle = release / f"linux-{architecture}"
            bundle.mkdir(mode=0o700)
            options = ["--python-version", "3.12", "--implementation", "cp", "--abi", "cp312", "--abi", "abi3"]
            for minor in range(17, 35):
                options.extend(["--platform", f"manylinux_2_{minor}_{architecture}"])
            options.extend(["--platform", f"manylinux2014_{architecture}"])
            data, _ = candidate._package(source, bundle, cache, commit, target_options=options,
                                         application_wheel=application_wheel)
            application_wheel = application_wheel or bundle / "wheels" / data["wheel"]
            if not data["wheel"].endswith("-py3-none-any.whl"):
                raise ValueError("Cerebro application wheel must be architecture independent.")
            if architecture == "x86_64":
                with ZipFile(bundle / "wheels" / data["wheel"]) as wheel:
                    for name in ("worker.py", "DejaVuSans.ttf", "DejaVu-LICENSE.txt", "pillow-files.json"):
                        resource = f"cerebro/modules/forge/{name}"
                        if wheel.read(resource) != (source / resource).read_bytes():
                            raise ValueError(f"Forge resource differs from source: {resource}")
            write_json(bundle / "target.json", lock["target"])
            shutil.copyfile(source / LOCKS / f"linux-{architecture}.json", bundle / "dependency-lock.json")
            shutil.copyfile(source / "scripts/multiarch_bundle.py", bundle / "multiarch_bundle.py")
            # The verifier reuses the same candidate and installer helpers offline.
            shutil.copyfile(source / "scripts/next_candidate.py", bundle / "next_candidate.py")
            shutil.copyfile(source / "scripts/port4_acceptance.py", bundle / "port4_acceptance.py")
            data.update(format=3, target_sha256=candidate._sha(bundle / "target.json"))
            # Ship the descriptor validator with both verifier formats.
            shutil.copyfile(source / "scripts/private_runtime.py", bundle / "private_runtime.py")
            if runtime_source is not None:
                runtime = private.descriptor(json.loads((source / LOCKS / f"runtime-linux-{architecture}.json").read_text()))
                (bundle / "runtime").mkdir()
                installer._copy_regular(runtime_source / runtime["archive"], bundle / "runtime" / runtime["archive"])
                if candidate._sha(bundle / "runtime" / runtime["archive"]) != runtime["sha256"]:
                    raise ValueError("Standalone runtime differs from reviewed upstream lock.")
                for name in ("dist_install.py", "dist_acceptance.py", "check_a5_installation.py",
                             "check_mcp_bindings.py", "check_hermes_mcp.py"):
                    shutil.copyfile(source / "scripts" / name, bundle / name)
                pin_bootstrap_runtime(bundle, runtime)
                write_json(bundle / "runtime.json", runtime)
                data.update(format=4, runtime_sha256=candidate._sha(bundle / "runtime.json"))
            write_json(bundle / "candidate.json", data)
            write_json(bundle / "source.json", {
                "source_branch": source_branch or candidate.BRANCH, "source_commit": commit,
            })
            digest = seal(bundle)
            records.append(verify(bundle, digest, internal_bts=internal_bts))
        if len({record["wheel_sha256"] for record in records}) != 1:
            raise ValueError("Application wheel differs across architectures.")
        # Publish the requested bundles together after verification.
        write_json(release / "release.json", [{**record, "path": f"linux-{record['target']['architecture']}"}
                                              for record in records])
        if internal_bts:
            candidate._source_commit(project, source_branch, expected_commit=expected_source_commit)
        release.rename(destination)
    return [{**record, "path": str(destination / f"linux-{record['target']['architecture']}")} for record in records]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("fetch", "audit-provenance", "build"):
        command = commands.add_parser(action)
        command.add_argument("--wheel-source", required=True, type=Path)
        if action == "build":
            command.add_argument("--artifacts", type=Path)
            command.add_argument("--architecture", choices=ARCHITECTURES,
                                 help="Build only this Linux architecture (default: build both).")
            command.add_argument("--source-branch", help="Explicit authorized pre-integration task branch.")
            command.add_argument("--runtime-source", type=Path, help="Include pinned standalone runtimes for DIST-1.")
            command.add_argument("--internal-bts", action="store_true", help="Build the reviewed internal BTS x86_64 bundle.")
            command.add_argument("--expected-source-commit", help="Full SHA of the independently reviewed internal BTS commit.")
    command = commands.add_parser("verify")
    command.add_argument("--bundle", required=True, type=Path)
    command.add_argument("--sha256", required=True)
    command.add_argument("--internal-bts", action="store_true", help="Verify the internal BTS bundle contract.")
    args = parser.parse_args()
    try:
        if args.action == "verify":
            result = verify(args.bundle.resolve(), args.sha256, internal_bts=args.internal_bts)
        elif args.action == "build":
            default_artifacts = ".artifacts/dist1/candidates" if args.runtime_source else ".artifacts/port4/releases"
            if args.internal_bts:
                default_artifacts = ".artifacts/bts-schema/candidates"
            artifacts = args.artifacts or PROJECT / default_artifacts
            result = build(PROJECT, artifacts.resolve(), args.wheel_source.resolve(),
                           args.runtime_source.resolve() if args.runtime_source else None,
                           source_branch=args.source_branch, architecture=args.architecture,
                           internal_bts=args.internal_bts, expected_source_commit=args.expected_source_commit)
        else:
            result = fetch(PROJECT, args.wheel_source.resolve(), audit=args.action == "audit-provenance")
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (OSError, ValueError, KeyError, RuntimeError, SyntaxError, BadZipFile, subprocess.CalledProcessError) as error:
        print(f"Multi-architecture bundle failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
