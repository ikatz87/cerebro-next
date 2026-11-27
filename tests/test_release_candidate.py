"""Exercise explicit authority, provenance and sealed bundle verification."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

from scripts import release_candidate as release


BUNDLE_ID = "cerebro-0.4.28-integrated"
VERSION = "0.4.28"
WHEEL = f"wheels/cerebro_engine-{VERSION}-py3-none-any.whl"


def git(path, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "Release Test", "GIT_AUTHOR_EMAIL": "release-test@example.invalid",
           "GIT_COMMITTER_NAME": "Release Test", "GIT_COMMITTER_EMAIL": "release-test@example.invalid"}
    return subprocess.check_output(["git", "-C", str(path), *args], env=env, text=True).strip()


def write_tree(root, files):
    for filename, data in files.items():
        path = root / filename
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)


def engine_wheel(bundle, files):
    metadata = f"cerebro_engine-{VERSION}.dist-info/METADATA"
    app_files = {name: value for name, value in files.items() if release._packaged_source(name)}
    app_files[metadata] = f"Name: cerebro-engine\nVersion: {VERSION}\n".encode()
    wheel = bundle / WHEEL
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, value in app_files.items():
            archive.writestr(name, value)
    app_pin = f"cerebro-engine=={VERSION} --hash=sha256:{sha256(wheel.read_bytes()).hexdigest()}\n".encode()
    (bundle / "requirements.txt").write_bytes(files["scripts/requirements-runtime.txt"] + app_pin)


@pytest.fixture
def candidate(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    git(project, "init", "-q", "-b", release.RELEASE_BRANCH)
    dependency = b"test dependency bytes verified by pin"
    files = dict.fromkeys(release.DELIVERY_INPUTS, b"")
    for parent in ("cerebro", "docs"):
        del files[parent]
    files.update({source: f"{source}\n".encode() for source in release.COPIED_FILES.values()})
    files.update({
        ".gitignore": b"/dist/\n",
        "pyproject.toml": f'[project]\nversion = "{VERSION}"\n'.encode(),
        "cerebro/__init__.py": f'__version__ = "{VERSION}"\n'.encode(),
        "cerebro/modules/registration.py": b"""
from cerebro.modules.notes import MODULE_VERSION as NOTES_VERSION
ModuleDeclaration("assets", "1.3.0")
ModuleDeclaration("notes", NOTES_VERSION)
ModuleDeclaration("projects", "1.4.0")
ModuleDeclaration("shopping", "1.0.0")
""",
        "cerebro/modules/notes/__init__.py": b'MODULE_VERSION = "1.0.1"\n',
        "docs/assets/CLI.md": b"Assets CLI contract\n",
        "scripts/release_candidate.py": Path(release.__file__).read_bytes(),
        "scripts/requirements-runtime.txt": (
            f"dependency==1.0.0 --hash=sha256:{sha256(dependency).hexdigest()}\n"
        ).encode(),
    })
    write_tree(project, files)
    git(project, "add", ".")
    git(project, "commit", "-qm", "Build source")
    head = git(project, "rev-parse", "HEAD")
    bundle = project / "dist" / BUNDLE_ID
    write_tree(bundle, {destination: files[source] for destination, source in release.COPIED_FILES.items()})
    write_tree(bundle, {"docs/assets/CLI.md": files["docs/assets/CLI.md"],
                        "docs/testing/TESTER_README.md": files["docs/testing/TESTER_README.md"],
                        "wheels/dependency-1.0.0-py3-none-any.whl": dependency})
    engine_wheel(bundle, files)
    return project, bundle, head, files


def test_verify_only_explicit_designation(candidate):
    project, bundle, source, _ = candidate
    for name in ("cerebro-0.4.26-older", "cerebro-99.0.0-other-development"):
        unrelated = bundle.parent / name
        shutil.copytree(bundle, unrelated)
        os.utime(unrelated, (4_000_000_000, 4_000_000_000))
    with pytest.raises(ValueError, match="No authoritative release candidate"):
        release.verify(project)

    designated = release.publish(project, bundle.name, source)
    assert release.verify(project) == designated
    assert designated["module_versions"] == {"assets": "1.3.0", "notes": "1.0.1",
                                            "projects": "1.4.0", "shopping": "1.0.0"}
    result = subprocess.run([sys.executable, "-I", project / "scripts/release_candidate.py", "verify"],
                            check=True, capture_output=True, text=True)
    assert result.stderr == ""
    assert result.stdout == release._summary(designated) + "\n"
    assert len(result.stdout.strip().split("|")) == 7
    subprocess.run(["sha256sum", "--strict", "-c", release.SEAL], check=True, cwd=bundle, capture_output=True)


def test_branch_and_checkout_are_authoritative(candidate, tmp_path):
    project, bundle, source, _ = candidate
    release.publish(project, bundle.name, source)
    git(project, "switch", "-qc", "feature/unrelated")
    with pytest.raises(ValueError, match="primary Git checkout on release/cerebro"):
        release.verify(project)
    with pytest.raises(ValueError, match="primary Git checkout on release/cerebro"):
        release.publish(project, bundle.name, source)

    linked = tmp_path / "linked"
    git(project, "worktree", "add", "-q", str(linked), release.RELEASE_BRANCH)
    with pytest.raises(ValueError, match="primary Git checkout on release/cerebro"):
        release.publish(linked, bundle.name, source)


@pytest.mark.parametrize("session", ["remove", "wheel", "docs", "link", "manifest"])
def test_invalid_designation_never_falls_back(candidate, session):
    project, bundle, source, _ = candidate
    shutil.copytree(bundle, bundle.parent / "cerebro-99.0.0-fallback")
    record = release.publish(project, bundle.name, source)
    pointer = bundle.parent / release.POINTER
    if session == "remove":
        bundle.rename(bundle.parent / "preserved")
    elif session == "wheel":
        with (bundle / WHEEL).open("ab") as stream:
            stream.write(b"tampering")
    elif session == "docs":
        (bundle / "docs/assets/CLI.md").write_text("tampering")
    elif session == "link":
        (bundle / "docs/foreign").symlink_to(project)
    else:
        record["module_versions"]["assets"] = "99.0.0"
        pointer.write_text(json.dumps(record))
    with pytest.raises((OSError, ValueError)):
        release.verify(project)


def test_rejects_unsafe_paths_and_unrelated_wheel(candidate):
    project, bundle, source, files = candidate
    with pytest.raises(ValueError, match="safe top-level"):
        release.publish(project, f"../{bundle.name}", source)
    files["cerebro/modules/notes/__init__.py"] = b'MODULE_VERSION = "1.0.2"\n'
    engine_wheel(bundle, files)
    with pytest.raises(ValueError, match="wheel source differs"):
        release.publish(project, bundle.name, source)
    assert not (bundle.parent / release.POINTER).exists()
    assert not (bundle / release.SEAL).exists()


def test_sealed_candidate_survives_later_documentation_commits(candidate):
    project, bundle, source, _ = candidate
    report = "Final verification report\n"
    (project / "REAL_TEST.txt").write_text(report)
    git(project, "commit", "-qam", "Report final verification")
    (bundle / "REAL_TEST.txt").write_text(report)
    record = release.publish(project, bundle.name, source)
    assert record["source_commit"] == source
    (project / "docs/assets/CLI.md").write_text("Changed contract\n")
    with pytest.raises(ValueError, match="Commit changes to release sources"):
        release.verify(project)
    (project / "REAL_TEST.txt").write_text("Record independent acceptance\n")
    (project / "README.md").write_text("Update released documentation\n")
    git(project, "commit", "-qam", "Update documentation after sealing")
    manifest = bundle.parent / release.POINTER
    seal = bundle / release.SEAL
    original = {path: path.read_bytes() for path in (manifest, seal, bundle / "REAL_TEST.txt")}
    assert release.verify(project) == record
    assert all(path.read_bytes() == data for path, data in original.items())
    with pytest.raises(ValueError, match="candidate source is stale"):
        release.publish(project, bundle.name, source)

    (bundle / "REAL_TEST.txt").write_text("Record independent acceptance\n")
    checksums = release._checksums(release._file_hashes(bundle))
    seal.write_bytes(checksums)
    manifest.write_text(json.dumps({**record, "checksums_sha256": sha256(checksums).hexdigest()}))
    with pytest.raises(ValueError, match="eligible final-report commit"):
        release.verify(project)


def test_sealed_candidate_can_verify_an_older_report_after_its_removal(candidate):
    project, bundle, source, _ = candidate
    report = b"Final verification report\n"
    (project / "REAL_TEST.txt").write_bytes(report)
    git(project, "commit", "-qam", "Record verification")
    (bundle / "REAL_TEST.txt").write_bytes(report)
    record = release.publish(project, bundle.name, source)
    git(project, "rm", "REAL_TEST.txt")
    git(project, "commit", "-qm", "Remove the superseded report")
    assert release.verify(project) == record


def test_symlink_in_report_history_cannot_authorize_a_sealed_report(candidate):
    project, bundle, source, _ = candidate
    record = release.publish(project, bundle.name, source)
    report = project / "REAL_TEST.txt"
    report.unlink()
    report.symlink_to("README.md")
    git(project, "commit", "-qam", "Replace report with a symlink")

    (bundle / report.name).write_bytes(b"README.md")
    checksums = release._checksums(release._file_hashes(bundle))
    (bundle / release.SEAL).write_bytes(checksums)
    (bundle.parent / release.POINTER).write_text(
        json.dumps({**record, "checksums_sha256": sha256(checksums).hexdigest()})
    )
    with pytest.raises(ValueError, match="eligible final-report commit"):
        release.verify(project)


@pytest.mark.parametrize("path", [
    "cerebro/skills/application.md", "pyproject.toml", "scripts/install_bundle.sh",
    "copy_to_vm.sh", "scripts/publish_vm_bundle.py", "docs/example.py",
])
def test_verify_rejects_non_documentation_source_changes(candidate, path):
    project, bundle, source, _ = candidate
    release.publish(project, bundle.name, source)
    write_tree(project, {path: b"Changed after sealing\n"})
    git(project, "add", path)
    git(project, "commit", "-qm", "Change a release input")
    with pytest.raises(ValueError, match="candidate source is stale"):
        release.verify(project)
