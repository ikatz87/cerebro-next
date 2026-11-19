"""Exercise maintenance JSON, authorization and isolated CLI workflows."""

import json
import sqlite3

from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.modules import install_module
from cerebro.core.profiles import register_profile
from cerebro.modules import contacts
from test_graph_entities import root as root


runner = CliRunner()


def invoke(root, *args):
    return runner.invoke(app, ["graph", "-d", str(root), *args])


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_cli_read_only_and_explicit_apply(root):
    with sqlite3.connect(root / ".cerebro/contacts/contacts.sqlite3") as db:
        db.execute("INSERT INTO contacts(name) VALUES ('Pending')")
    before = snapshot(root)
    for arguments in [("check",), ("reconcile",), ("repair",), ("repair", "--dry-run")]:
        result = invoke(root, *arguments)
        assert result.exit_code == 0, result.output
        payload = json.loads(result.stdout)
        assert payload["status"] == "success"
        assert payload["data"]["integrity"] == "warning"
        assert snapshot(root) == before
    invalid = invoke(root, "repair", "--dry-run", "--apply")
    assert invalid.exit_code == 1 and snapshot(root) == before
    result = invoke(root, "repair", "--apply")
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)["data"]
    assert report["mode"] == "apply" and report["backups"]
    assert report["integrity"] == "ok"
    assert json.loads(invoke(root, "check").stdout)["data"]["integrity"] == "ok"
    repaired = snapshot(root)
    assert invoke(root, "repair", "--apply").exit_code == 0
    assert snapshot(root) == repaired


def test_cli_corruption_nonzero_with_structured_findings(root):
    with sqlite3.connect(root / ".cerebro/graph.sqlite3") as db:
        db.execute("DROP TABLE graph_relationships")
    before = snapshot(root)
    for command in ("check", "reconcile", "repair"):
        result = invoke(root, command)
        assert result.exit_code == 1
        payload = json.loads(result.stdout)
        assert payload["status"] == "error"
        assert "MISSING_GRAPH_TABLE" in {issue["code"] for issue in payload["data"]["issues"]}
        assert snapshot(root) == before


def test_cli_repair_workspace_isolation(root, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, "contacts")
    contacts.create_contact(other, "Isolated")
    untouched = snapshot(other)
    with sqlite3.connect(root / ".cerebro/contacts/contacts.sqlite3") as db:
        db.execute("INSERT INTO contacts(name) VALUES ('Repair here')")
    assert invoke(root, "repair", "--apply").exit_code == 0
    assert snapshot(other) == untouched
