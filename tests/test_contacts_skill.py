"""Editable Markdown discovery, migration and isolation in disposable workspaces."""

import json
import os

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.modules import build_module_plan, execute_module_plan, install_module
from cerebro.core.profiles import register_profile
from cerebro.modules import contacts as c


@pytest.fixture
def roots(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    roots = [tmp_path / name for name in ("first", "second", "third")]
    for root in roots:
        root.mkdir(mode=0o700)
        register_profile(root)
        install_module(root, "contacts")
        c.create_contact(root, f"PRIVATE-{root.name}")
    monkeypatch.chdir(roots[0])
    return roots


def skill(root):
    return root / ".cerebro/contacts/skills/skill.md"


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def invoke(*args):
    return CliRunner().invoke(app, ["contacts", *map(str, args)])


def test_skill_is_fresh_markdown_read_only_and_isolated(roots):
    before = [snapshot(root) for root in roots]
    result = invoke("skill")
    assert result.exit_code == 0, result.output
    assert result.stdout == skill(roots[0]).read_text()
    assert "cerebro contacts import" in result.stdout
    assert "PRIVATE-" not in result.stdout
    assert [snapshot(root) for root in roots] == before
    skill(roots[0]).write_text("# Custom Čćšđž\n")
    assert invoke("skill").stdout == "# Custom Čćšđž\n"
    assert [snapshot(root) for root in roots[1:]] == before[1:]


def test_reinstall_and_uninstall_preserve_editable_skill(roots):
    skill(roots[0]).write_text("Custom instructions")
    install_module(roots[0], "contacts")
    execute_module_plan(roots[0], "contacts", build_module_plan(roots[0], "contacts"))
    assert skill(roots[0]).read_text() == "Custom instructions"
    assert invoke("skill").exit_code == 1
    install_module(roots[0], "contacts")
    assert invoke("skill").stdout == "Custom instructions"


@pytest.mark.parametrize("operation", ["import", "export", "edit"])
def test_no_skill_transfer_commands(roots, operation):
    assert invoke("skill", operation, "file.json").exit_code != 0


def test_missing_skill_is_not_regenerated(roots):
    skill(roots[0]).unlink()
    before = snapshot(roots[0])
    result = invoke("skill")
    assert result.exit_code == 1 and "skill_not_found" in result.stderr
    assert snapshot(roots[0]) == before
    install_module(roots[0], "contacts")
    assert invoke("skill").exit_code == 0


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "invalid_utf8", "permissions"])
def test_unsafe_skill_is_rejected(roots, tmp_path, kind):
    path = skill(roots[0])
    original = path.read_bytes()
    outside = tmp_path / "outside"
    outside.write_bytes(original)
    outside.chmod(0o600)
    path.unlink()
    if kind == "symlink":
        path.symlink_to(outside)
    elif kind == "hardlink":
        os.link(outside, path)
    elif kind == "fifo":
        os.mkfifo(path, 0o600)
    else:
        path.write_bytes(b"\xff" if kind == "invalid_utf8" else original)
        path.chmod(0o600 if kind == "invalid_utf8" else 0o644)
    assert invoke("skill").exit_code == 1
    assert outside.read_bytes() == original


def test_preserve_legacy_markdown_and_json_customizations(roots):
    root = roots[0]
    skill(root).unlink()
    legacy = root / "skills/cerebro-contacts/SKILL.md"
    legacy.parent.mkdir(parents=True, mode=0o700)
    legacy.parent.parent.chmod(0o700)
    legacy.write_text("Legacy customized Čćšđž")
    legacy.chmod(0o600)
    historical = root / ".cerebro/contacts-skill.json"
    historical.write_text(json.dumps({"guidance": ["Preserve this guidance"]}))
    historical.chmod(0o600)
    before = historical.read_bytes()
    install_module(root, "contacts")
    assert "Legacy customized Čćšđž" in invoke("skill").stdout
    assert "Preserve this guidance" in invoke("skill").stdout
    assert legacy.read_text() == "Legacy customized Čćšđž"
    assert historical.read_bytes() == before
