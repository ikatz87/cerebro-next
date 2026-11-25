"""Read-only entity resolution and opaque adapter identity workflows."""

import json
import sqlite3

import pytest
from typer.testing import CliRunner

from cerebro.core.graph.registry import get_node
from cerebro.core.graph.resolver import parse_reference, resolve_endpoint, resolve_reference
from cerebro.core.main_router import app
from cerebro.core.modules import build_module_plan, execute_module_plan, install_module
from cerebro.core.profiles import ProfileError, contacts_database, register_profile
from cerebro.modules import contacts
from cerebro.modules.graph_adapters import entity_resolvers
from graph_fixtures import install_fixture


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    install_module(root, "contacts")
    return root


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def resolve(root, reference):
    return resolve_reference(root, reference, adapters=entity_resolvers())


def test_person_alias_resolves_existing_contact_without_writes(root):
    contacts.create_contact(root, "Resolved")
    before = snapshot(root)
    person = resolve(root, "contacts:person:1")
    assert person == resolve(root, "contacts:contact:1")
    assert person["local_id"] == 1 and person["entity_type"] == "contact" and person["status"] == "active"
    assert person["node_uid"] == get_node(root, person["node_uid"])["node_uid"]
    result = CliRunner().invoke(app, ["graph", "-d", str(root), "nodes", "resolve", "contacts:person:1"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"] == {
        **person, "reference": "contacts:contact:1",
        "retrieval": {"command": ["contacts", "get"],
                      "arguments": [{"name": "contact_id", "type": "positive_integer", "value": 1}]},
    }
    result = CliRunner().invoke(app, ["graph", "-d", str(root), "nodes", "get", person["node_uid"]])
    assert result.exit_code == 0
    result = CliRunner().invoke(app, ["graph", "-d", str(root), "nodes", "get", "1"])
    assert result.exit_code == 1
    assert json.loads(result.stderr)["error"]["code"] == "graph_node_not_found"
    assert snapshot(root) == before


@pytest.mark.parametrize("reference,code", [
    ("contacts:person:999", "graph_entity_not_found"),
    ("contacts:topic:1", "graph_entity_type_unsupported"),
    ("contacts:person:0", "invalid_entity_reference"),
    ("contacts:person:abc", "invalid_entity_reference"),
    ("contacts:person:999999999999999999999999999999", "invalid_entity_reference"),
    ("missing:thing:foo", "graph_module_unavailable"),
])
def test_resolution_deterministic_failures(root, reference, code):
    before = snapshot(root)
    with pytest.raises(ProfileError) as error:
        resolve(root, reference)
    assert error.value.code == code
    assert snapshot(root) == before


@pytest.mark.parametrize("reference", [
    "", "contacts", "contacts:person", "contacts:person:", "Contacts:person:1",
    "contacts:person:1:2", "contacts:person:../file", "../contacts:person:1",
    "contacts:person:has space", "contacts:person:%", "contacts:person:%XX",
    "contacts:person:%FF", "contacts:person:%00", "contacts:person:%0A",
    "contacts:person:" + "x" * 513, "contacts:person:1\n",
    "contacts:person:1' OR 1=1 --", "contacts:person:$(touch marker)",
])
def test_malformed_reference_is_rejected(reference):
    with pytest.raises(ProfileError) as error:
        parse_reference(reference)
    assert error.value.code == "invalid_entity_reference"


def test_unavailable_module_and_unsupported_learning_entity_type(root):
    contacts.create_contact(root, "Preserved")
    execute_module_plan(root, "contacts", build_module_plan(root, "contacts"))
    with pytest.raises(ProfileError) as error:
        resolve(root, "contacts:person:1")
    assert error.value.code == "graph_module_unavailable"
    install_module(root, "learning")
    with pytest.raises(ProfileError) as error:
        resolve(root, "learning:topic:42")
    assert error.value.code == "graph_entity_type_unsupported"


def test_source_without_graph_node_returns_sync_required_without_writes(root):
    # Simulate a source commit before its post-write delivery.
    with contacts_database(root) as (db, *_), db:
        db.execute("INSERT INTO contacts(name) VALUES ('Pending')")
    before = snapshot(root)
    with pytest.raises(ProfileError) as error:
        resolve(root, "contacts:person:1")
    assert error.value.code == "graph_sync_required"
    assert snapshot(root) == before


def test_authoritative_delete_blocks_even_direct_node_uid(root):
    contact = contacts.create_contact(root, "Delete pending")
    node = resolve(root, "contacts:person:1")
    with contacts_database(root) as (db, *_), db:
        db.execute("UPDATE contacts SET deleted_at='2026-11-18T12:00:00+00:00' WHERE id=?", (contact["id"],))
    assert get_node(root, node["node_uid"])["status"] == "active"
    before = snapshot(root)
    for value in ("contacts:person:1", node["node_uid"]):
        with pytest.raises(ProfileError) as error:
            resolve_endpoint(root, value, adapters=entity_resolvers())
        assert error.value.code == "graph_node_inactive"
    assert snapshot(root) == before


def test_read_only_lookup_rejects_wal_without_sidecar_writes(root):
    contacts.create_contact(root, "WAL")
    path = root / ".cerebro/contacts/contacts.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA journal_mode=WAL")
    before = snapshot(root)
    with pytest.raises(ProfileError, match="DELETE"):
        resolve(root, "contacts:person:1")
    assert snapshot(root) == before


def test_read_only_lookup_does_not_upgrade_contacts(root):
    path = root / ".cerebro/contacts/contacts.sqlite3"
    # Deliberately inconsistent version must be rejected, not repaired.
    with sqlite3.connect(path) as db:
        db.execute("UPDATE profile SET schema_version=7")
    before = snapshot(root)
    with pytest.raises(ProfileError):
        resolve(root, "contacts:person:1")
    assert snapshot(root) == before


def test_opaque_id_adapter_uses_targeted_identity_and_workspace(root):
    fixture = install_fixture(root)
    available = {"contacts", "fixture"}
    adapters = {**entity_resolvers(), "fixture": fixture}
    before = snapshot(root)
    node = resolve_reference(root, "fixture:item:opaque%2Fkey%3A%CE%B1", adapters=adapters,
                             available_modules=available)
    assert node["local_id"] == "opaque/key:α" and node["entity_uid"] == "fixture-stable-uid"
    assert snapshot(root) == before
    assert resolve_endpoint(root, node["node_uid"], adapters=adapters, available_modules=available) == node


def test_misbehaving_uid_lookup_cannot_resolve_an_unrelated_node(root, monkeypatch):
    contacts.create_contact(root, "Requested")
    contacts.create_contact(root, "Unrelated")
    requested = resolve(root, "contacts:person:1")
    adapter = entity_resolvers()["contacts"]
    unrelated = adapter.resolve_local(root, "contact", "2")
    monkeypatch.setattr(adapter, "resolve_uid", lambda *args: unrelated)
    with pytest.raises(ProfileError) as error:
        resolve_endpoint(root, requested["node_uid"], adapters={"contacts": adapter})
    assert error.value.code == "invalid_graph_entity"
