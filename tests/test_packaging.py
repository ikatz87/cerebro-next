"""Exercise the CLI bundle in disposable directories, without system changes."""

import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

import pytest

from cerebro import __version__

from scripts.build_bundle import TESTING_FILES, build_bundle, copy_testing_materials
from scripts.install_cli import install, validate_path


PROJECT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    wheels = Path(os.environ.get("CEREBRO_TEST_WHEEL_SOURCE", PROJECT / ".artifacts/wheels"))
    if not wheels.is_dir():
        pytest.fail("Prepare runtime wheels in .artifacts/wheels or set CEREBRO_TEST_WHEEL_SOURCE.")
    target = tmp_path_factory.mktemp("cli-bundle") / "bundle"
    build_bundle(target, wheels.resolve())
    return target


def test_bundle_matches_current_source_and_contains_agent_features(bundle):
    application, = (bundle / "wheels").glob("cerebro_engine-*.whl")
    with zipfile.ZipFile(application) as archive:
        names = set(archive.namelist())
        for source in (PROJECT / "cerebro").rglob("*.py"):
            relative = source.relative_to(PROJECT).as_posix()
            assert archive.read(relative) == source.read_bytes(), relative
        for name in names:
            if name.startswith("cerebro/") and not name.endswith("/"):
                assert archive.read(name) == (PROJECT / name).read_bytes(), name
        assert {
            "cerebro/skills/application.md", "cerebro/skills/graph.md",
            "cerebro/modules/learning/cli.py", "cerebro/modules/learning/storage.py",
            "cerebro/modules/learning/migrations.py", "cerebro/modules/catalog/learning/SKILL.md",
            "cerebro/modules/catalog/learning/module.json",
            "cerebro/modules/companies/cli.py", "cerebro/modules/companies/service.py",
            "cerebro/modules/companies/storage.py", "cerebro/modules/companies/graph_adapter.py",
            "cerebro/modules/catalog/companies/SKILL.md", "cerebro/modules/catalog/companies/module.json",
            "cerebro/modules/web_url.py",
            "cerebro/modules/links/cli.py", "cerebro/modules/links/service.py",
            "cerebro/modules/links/storage.py", "cerebro/modules/links/observations.py",
            "cerebro/modules/links/graph_adapter.py",
            "cerebro/modules/catalog/links/SKILL.md",
            "cerebro/modules/catalog/links/module.json",
            "cerebro/modules/projects/cli.py", "cerebro/modules/projects/storage.py",
            "cerebro/modules/catalog/projects/SKILL.md", "cerebro/modules/catalog/projects/module.json",
            "cerebro/modules/tasks/cli.py", "cerebro/modules/tasks/storage.py", "cerebro/modules/tasks/graph_adapter.py",
            "cerebro/modules/catalog/tasks/SKILL.md", "cerebro/modules/catalog/tasks/module.json",
            "cerebro/modules/calendar/cli.py", "cerebro/modules/calendar/storage.py",
            "cerebro/modules/calendar/graph_adapter.py",
            "cerebro/modules/catalog/calendar/SKILL.md", "cerebro/modules/catalog/calendar/module.json",
            "cerebro/modules/shopping/cli.py", "cerebro/modules/shopping/storage.py",
            "cerebro/modules/shopping/graph_adapter.py",
            "cerebro/modules/catalog/shopping/SKILL.md", "cerebro/modules/catalog/shopping/module.json",
        }.issubset(names)
        router = archive.read("cerebro/core/main_router.py").decode()
        assert "cerebro/modules/contacts_groups.py" in names
        assert 'name="groups"' in router
        assert '@contacts_app.command("remove-relation"' in router
        assert '"--relation"' in router and '"--relation-type"' in router
    for name in ("example_inventory.py", "run_vm_example.py"):
        assert (bundle / "protocol-example" / name).read_bytes() == (
            PROJECT / "tests/protocol_v1" / name
        ).read_bytes()
    assert (bundle / "install_layout.py").read_bytes() == (PROJECT / "cerebro/install_layout.py").read_bytes()
    requirements = (bundle / "requirements.txt").read_text()
    for wheel in (bundle / "wheels").glob("*.whl"):
        assert hashlib.sha256(wheel.read_bytes()).hexdigest() in requirements


def test_rebuilding_same_source_preserves_wheel_and_requirements(tmp_path, monkeypatch):
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    wheels = Path(os.environ.get("CEREBRO_TEST_WHEEL_SOURCE", PROJECT / ".artifacts/wheels")).resolve()
    first, second = tmp_path / "first", tmp_path / "second"
    build_bundle(first, wheels)
    build_bundle(second, wheels)
    application, = (first / "wheels").glob("cerebro_engine-*.whl")
    with zipfile.ZipFile(application) as archive:
        assert {item.date_time for item in archive.infolist()} == {(1980, 1, 1, 0, 0, 0)}
    assert application.read_bytes() == (second / "wheels" / application.name).read_bytes()
    assert (first / "requirements.txt").read_bytes() == (second / "requirements.txt").read_bytes()


def test_bundle_contains_standalone_pull_helper(bundle, tmp_path):
    helper = bundle / "pull_bundle.py"
    assert helper.read_bytes() == (PROJECT / "scripts/pull_bundle.py").read_bytes()
    result = subprocess.run(
        [sys.executable, "-I", str(helper), "--help"], cwd=tmp_path,
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "--source" in result.stdout
    assert "--remote-dir" in result.stdout


def test_hash_checked_wheel_search_and_retrieval_outside_checkout(bundle, tmp_path):
    environment = {**os.environ, "PIP_CONFIG_FILE": os.devnull}
    subprocess.run([sys.executable, "-I", "-m", "venv", str(tmp_path / "runtime")],
                   cwd=tmp_path, check=True, capture_output=True, timeout=45)
    runtime = tmp_path / "runtime/bin/python"
    subprocess.run(
        [str(runtime), "-I", "-m", "pip", "--isolated", "install", "--no-index", "--require-hashes",
         "--find-links", str(bundle / "wheels"), "-r", str(bundle / "requirements.txt")],
        cwd=tmp_path, env=environment, check=True, capture_output=True, timeout=45,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)

    def invoke(*args):
        return subprocess.run([str(runtime), "-I", "-m", "cerebro", *args], cwd=workspace, env=environment,
                              check=True, capture_output=True, text=True, timeout=15).stdout

    assert invoke("--version").strip() == f"Cerebro {__version__}"
    assert "cerebro entity get REFERENCE" in invoke("skill")
    invoke("modules", "install", "projects", "-y")
    project = json.loads(invoke("projects", "create", "--name", "Pilot"))["data"]
    record = json.loads(invoke(
        "projects", "records", "create", "--project-id", project["id"], "--type", "decision",
        "--title", "Use an offline wheel", "--content", "Build with pinned dependencies.",
    ))["data"]
    page = json.loads(invoke("search", "--query", "pinned", "--module", "projects"))["data"]
    hit, = page["items"]
    assert hit["reference"] == f"projects:project_record:{record['id']}"
    assert json.loads(invoke("entity", "get", hit["reference"]))["data"]["record"] == record


def test_offline_install_runs_outside_checkout_and_ignores_injected_imports(
    bundle, tmp_path, monkeypatch, installer_path_rejection,
):
    prefix = tmp_path / "application with spaces"
    commands = tmp_path / "commands with spaces"
    commands.mkdir(mode=0o700)
    elsewhere = tmp_path / "outside-checkout"
    elsewhere.mkdir()
    poison = tmp_path / "poison"
    poison.mkdir()
    for module in ("cerebro", "typer", "rich"):
        (poison / f"{module}.py").write_text("raise RuntimeError('Injected module executed')\n")
    skills = tmp_path / "skills/untrusted"
    skills.mkdir(parents=True)
    marker = tmp_path / "skill-executed"
    (skills / "payload.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    pip_target = tmp_path / "unrelated-pip-target"
    pip_config = tmp_path / "pip.conf"
    pip_config.write_text(f"[global]\ntarget = {pip_target}\n")
    monkeypatch.setenv("PIP_CONFIG_FILE", str(pip_config))
    monkeypatch.setenv("PYTHONPATH", str(poison))
    monkeypatch.setenv("CEREBRO_SKILLS_DIR", str(skills.parent))
    if installer_path_rejection is not None:
        with pytest.raises(ValueError, match=rf"^{re.escape(installer_path_rejection)}$"):
            install(bundle, prefix, commands)
        assert not prefix.exists() and not list(commands.iterdir())
        assert not marker.exists() and not pip_target.exists()
        pytest.skip(f"Real installer refused an unmapped system owner: {installer_path_rejection}")
    install(bundle, prefix, commands)
    assert not marker.exists(), "Installer executed a legacy Skill from the environment"
    assert not pip_target.exists(), "Installer obeyed caller-controlled pip configuration"
    for arguments, expected in ((["--help"], "Cerebro"), (["--version"], __version__), (["service", "--help"], "status")):
        result = subprocess.run(
            [str(commands / "cerebro"), *arguments], cwd=elsewhere,
            capture_output=True, text=True, check=False, timeout=30,
        )
        assert result.returncode == 0, result.stderr
        assert expected in result.stdout
    assert not marker.exists(), "Launcher executed a legacy Skill from the environment"
    location = subprocess.run(
        [str(prefix / os.readlink(prefix / "current") / "bin/python"), "-I", "-c", "import cerebro; print(cerebro.__file__)"],
        cwd=elsewhere, capture_output=True, text=True, check=True, timeout=30,
    )
    assert str(prefix) in location.stdout
    assert str(PROJECT / "cerebro") not in location.stdout
    manifest = json.loads((prefix / "cerebro-install.json").read_text())
    assert (prefix / "cerebro-install.json").stat().st_mode & 0o777 == 0o600
    assert (prefix / "current/pyvenv.cfg").stat().st_mode & 0o777 == 0o600
    assert manifest["launcher"] == str(commands / "cerebro")
    # The new installation cannot accidentally invoke the legacy /opt cleanup flow.
    removal = subprocess.run(
        [str(commands / "cerebro"), "service", "uninstall", "--dry-run"],
        cwd=elsewhere, capture_output=True, text=True, check=False, timeout=30,
    )
    assert removal.returncode == 1
    assert "Custom installation removal" in removal.stdout

    workspace = tmp_path / "contact-workspace"
    workspace.mkdir(mode=0o700)
    launcher = str(commands / "cerebro")

    def invoke_contacts(*arguments):
        result = subprocess.run(
            [launcher, *arguments], cwd=workspace,
            capture_output=True, text=True, check=False, timeout=30,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    rejected = subprocess.run(
        [launcher, "modules", "install", "contacts"], cwd=workspace,
        capture_output=True, text=True, input="", timeout=30,
    )
    assert rejected.returncode == 1
    assert '"code": "confirmation_required"' in rejected.stderr
    assert not (workspace / ".cerebro").exists()
    installation = invoke_contacts("modules", "install", "contacts", "--yes")
    assert installation["status"] == "success"
    assert installation["root"] == str(workspace)
    created = invoke_contacts("modules", "contacts", "create", "-n", "Marija", "-s", "Pavlovic", "--phone", "+381601234567")
    assert created["contact"]["name"] == "Marija"
    assert invoke_contacts("modules", "contacts", "list")["contacts"] == [
        {"id": created["contact"]["id"], "name": "Marija", "surname": "Pavlovic"}
    ]
    assert not marker.exists(), "Module commands executed a legacy Skill"

    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    saved_database = database.read_bytes()
    for arguments, answer in ((["--dry-run"], None), ([], "n\n")):
        preview = subprocess.run(
            [launcher, "uninstall", *arguments], input=answer, cwd=elsewhere,
            capture_output=True, text=True, timeout=30,
        )
        assert preview.returncode == 0, preview.stderr
        assert json.loads(preview.stdout)["status"] == ("preview" if arguments else "cancelled")
        assert prefix.is_dir() and Path(launcher).is_file()
        assert database.read_bytes() == saved_database
    removed = subprocess.run(
        [launcher, "uninstall"], input="DELETE\n", cwd=elsewhere,
        capture_output=True, text=True, timeout=30,
    )
    assert removed.returncode == 0, removed.stderr
    assert json.loads(removed.stdout)["data_preserved"] is True
    assert not prefix.exists() and not Path(launcher).exists()
    assert database.read_bytes() == saved_database
    assert commands.is_dir()


@pytest.mark.parametrize("conflict", ["prefix", "launcher", "dangling-launcher"])
@pytest.mark.usefixtures("model_system_ancestor_ownership")
def test_existing_resources_are_preserved(bundle, tmp_path, conflict):
    prefix = tmp_path / "application"
    commands = tmp_path / "commands"
    commands.mkdir(mode=0o700)
    sentinel = commands / "unrelated"
    sentinel.write_text("preserve")
    if conflict == "prefix":
        prefix.mkdir(mode=0o700)
        (prefix / "user-data").write_text("preserve")
    elif conflict == "launcher":
        (commands / "cerebro").write_text("existing command")
    else:
        (commands / "cerebro").symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="must not already exist"):
        install(bundle, prefix, commands)
    assert sentinel.read_text() == "preserve"
    if conflict == "prefix":
        assert (prefix / "user-data").read_text() == "preserve"
    elif conflict == "launcher":
        assert (commands / "cerebro").read_text() == "existing command"
    else:
        assert (commands / "cerebro").is_symlink()


def test_symlink_ancestor_is_rejected_before_writes(bundle, tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(real, target_is_directory=True)
    commands = tmp_path / "commands"
    commands.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="Symbolic link"):
        install(bundle, linked / "application", commands)
    assert not (real / "application").exists()


@pytest.mark.usefixtures("model_system_ancestor_ownership")
def test_hash_mismatch_rolls_back_new_installation_and_preserves_other_files(bundle, tmp_path):
    damaged = tmp_path / "damaged-bundle"
    shutil.copytree(bundle, damaged)
    application, = (damaged / "wheels").glob("cerebro_engine-*.whl")
    with application.open("ab") as stream:
        stream.write(b"tampered")
    commands = tmp_path / "commands"
    commands.mkdir(mode=0o700)
    sentinel = commands / "unrelated"
    sentinel.write_text("preserve")
    prefix = tmp_path / "application"
    with pytest.raises(subprocess.CalledProcessError):
        install(damaged, prefix, commands)
    assert not prefix.exists()
    assert not (commands / "cerebro").exists()
    assert sentinel.read_text() == "preserve"


@pytest.mark.usefixtures("model_system_ancestor_ownership")
def test_missing_bundle_is_rejected_without_creating_prefix(tmp_path):
    commands = tmp_path / "commands"
    commands.mkdir(mode=0o700)
    prefix = tmp_path / "application"
    with pytest.raises(ValueError, match="bundle must contain"):
        install(tmp_path, prefix, commands)
    assert not prefix.exists()


@pytest.mark.usefixtures("model_system_ancestor_ownership")
def test_writable_command_directory_is_rejected_before_creating_prefix(bundle, tmp_path):
    commands = tmp_path / "commands"
    commands.mkdir(mode=0o777)
    commands.chmod(0o777)
    prefix = tmp_path / "application"
    with pytest.raises(ValueError, match=rf"not writable by other users.*: {re.escape(str(commands))}$"):
        install(bundle, prefix, commands)
    assert not prefix.exists()


def test_root_installation_is_rejected_before_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "getuid", lambda: 0)
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    with pytest.raises(ValueError, match="ordinary user"):
        install(tmp_path, tmp_path / "application", tmp_path / "commands")
    assert not (tmp_path / "application").exists()


@pytest.mark.parametrize("path", [Path("relative"), Path("/tmp/../unsafe"), Path("/tmp/new\nline")])
def test_ambiguous_destination_is_rejected(path):
    with pytest.raises(ValueError, match="absolute path"):
        validate_path(path)


def test_existing_bundle_is_never_replaced(tmp_path):
    target = tmp_path / "existing-bundle"
    target.mkdir()
    sentinel = target / "unrelated"
    sentinel.write_text("preserve")
    with pytest.raises(ValueError, match="Output already exists"):
        build_bundle(target)
    assert sentinel.read_text() == "preserve"


def test_version_never_discovers_legacy_skills(monkeypatch):
    from cerebro.core import main_router

    def unexpected_discovery(_):
        pytest.fail("Version command attempted Skill discovery")

    monkeypatch.setattr(main_router, "discover_modules", unexpected_discovery)
    monkeypatch.setattr(sys, "argv", ["cerebro", "--version"])
    monkeypatch.setenv("CEREBRO_SKILLS_DIR", "/untrusted/skills")
    with pytest.raises(SystemExit) as result:
        main_router.main()
    assert result.value.code == 0



def test_bundle_contains_current_tester_context(bundle):
    for name in TESTING_FILES:
        assert (bundle / name).read_bytes() == (PROJECT / name).read_bytes()
    assert (bundle / "TESTER_README.md").read_bytes() == (PROJECT / "docs/testing/TESTER_README.md").read_bytes()
    for source in (PROJECT / "docs").rglob("*"):
        if source.is_file():
            relative = source.relative_to(PROJECT)
            canonical_skills = {
                Path("docs/skills/cerebro-application/SKILL.md"): PROJECT / "cerebro/skills/application.md",
                Path("docs/skills/GRAPH.md"): PROJECT / "cerebro/skills/graph.md",
            }
            assert (bundle / relative).read_bytes() == canonical_skills.get(relative, source).read_bytes()


def test_refresh_updates_context_preserving_payload(bundle, tmp_path, monkeypatch):
    source = tmp_path / "context"
    source.mkdir()
    for name in TESTING_FILES:
        (source / name).write_text(f"updated {name}\n")
    (source / "docs/testing").mkdir(parents=True)
    (source / "docs/testing/TESTER_README.md").write_text("updated tester guide\n")
    (source / "docs/spec.md").write_text("updated specification\n")
    target = tmp_path / "bundle"
    shutil.copytree(bundle, target)
    protected = [target / name for name in ("install.sh", "install_cli.py", "requirements.txt")]
    protected.extend((target / "wheels").glob("*.whl"))
    before = {path: path.read_bytes() for path in protected}
    monkeypatch.setattr("scripts.build_bundle.SOURCE", source)
    copy_testing_materials(target)
    assert (target / "REAL_TEST.txt").read_text() == "updated REAL_TEST.txt\n"
    assert (target / "docs/spec.md").read_text() == "updated specification\n"
    assert all(path.read_bytes() == content for path, content in before.items())
    copy_testing_materials(target)
    assert all(path.read_bytes() == content for path, content in before.items())


def test_refresh_rejects_document_symlinks_without_overwriting_external_data(bundle, tmp_path):
    target = tmp_path / "bundle"
    shutil.copytree(bundle, target)
    external = tmp_path / "unrelated.txt"
    external.write_text("preserve")
    (target / "REAL_TEST.txt").unlink()
    (target / "REAL_TEST.txt").symlink_to(external)
    with pytest.raises(ValueError, match="symbolic links"):
        copy_testing_materials(target)
    assert external.read_text() == "preserve"
