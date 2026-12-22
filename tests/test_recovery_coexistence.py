"""Shared REC-3 acceptance in new, normally initialized synthetic VM workspaces."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import json
import os
from uuid import uuid4

import pytest

from cerebro import recovery_snapshots, recovery_storage, workspace_recovery
from cerebro.application.definitions.record_host import RecordHost
from cerebro.core import modules, profiles
from cerebro.modules.notes import service
from cerebro.modules.notes.queries import get_note, list_notes
from cerebro.mutation import _fingerprint, before_change, mutation_scope, reestablish_protection
from cerebro.recovery_storage import PendingOperation, RecoveryStorage, RecoveryStorageError
from test_declarative_cli_integration import _public
from test_declarative_definition_records_cli import _records
from test_declarative_definitions_cli import (
    APIARY, CARS, FIXTURES, _deny, _empty_workspace, _init, _prompt, _state,
)
from test_declarative_record_recovery import _GRAPH_RIGHTS, _restore, _restore_selection, _settled_generation


@pytest.fixture
def enrolled(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = _init(root)
    _prompt(root, "prepare-recovery")
    return root, identity, RecoveryStorage()


def _activate(root, module, filename):
    _prompt(root, "rights", "replace", module, "0", *sorted(_GRAPH_RIGHTS))
    _prompt(root, "activate", FIXTURES / filename)


def test_first_snapshot_recovers_bound_intent_before_head(enrolled, monkeypatch):
    root, identity, storage = enrolled
    prior = _state(identity)
    generation = str(uuid4())
    publish = modules._publish_file

    def interrupt(fd, name, content, **options):
        if name == "transition.json":
            raise RuntimeError("before first shared head")
        publish(fd, name, content, **options)

    with monkeypatch.context() as patch:
        patch.setattr(modules, "_publish_file", interrupt)
        with pytest.raises(RuntimeError, match="before first shared head"):
            recovery_snapshots.snapshot(root, generation_id=generation)
    with storage.workspace(identity) as catalog:
        pending = catalog.pending()
        assert pending.generation_id == generation
    assert recovery_snapshots.generations(identity)["valid"] == prior
    result = _public(root, "recovery", "reprotect", "--workspace", str(root))
    assert (result["generation_id"], result["operation_id"]) == (generation, pending.operation_id)
    assert _state(identity)[1:] == prior
    assert _state(identity)[0]["state"]["record_inventory"] == []
    assert reestablish_protection(root)["generation_id"] != generation


def test_sealed_snapshot_cannot_acknowledge_different_live_contents(enrolled, monkeypatch, tmp_path):
    root, identity, storage = enrolled
    note = service.create_note(root, title="Trip", content="Before")
    database = root / ".cerebro/notes/notes.sqlite3"
    previous = database.read_bytes()
    service.update_note(root, note["id"], content="After")
    history = _state(identity)

    def interrupt(*args, **kwargs):
        raise RuntimeError("before sealed rename")

    with monkeypatch.context() as patch:
        patch.setattr(workspace_recovery, "_rename_new", interrupt)
        with pytest.raises(RuntimeError, match="before sealed rename"):
            recovery_snapshots.snapshot(root)
    with storage.workspace(identity) as catalog:
        pending = catalog.pending()
    preserved = tmp_path / "preserved-notes.sqlite3"
    database.rename(preserved)
    database.touch(mode=0o600)
    database.write_bytes(previous)
    before = _fingerprint(root), _fingerprint(storage.root)
    with pytest.raises(RecoveryStorageError, match="contents differ"):
        reestablish_protection(root)
    assert (_fingerprint(root), _fingerprint(storage.root)) == before
    assert recovery_snapshots.generations(identity)["valid"] == history
    with storage.workspace(identity) as catalog:
        assert catalog.pending() == pending
    assert preserved.exists()


def test_shared_snapshot_restores_both_modules_graph_receipts_and_current_rights(enrolled, tmp_path):
    root, identity, storage = enrolled
    note = _public(root, "notes", "create", "--title", "Trip", "--content", "Original")["data"]["id"]
    for module, filename in ((CARS, "cars-r1.json"), (APIARY, "apiary.json")):
        _activate(root, module, filename)
    car = _records(root, "create", CARS, "--revision", "1", "--request-id", "car",
                   "--fields", '{"model":"Original"}')["record"]
    hive = _records(root, "create", APIARY, "--revision", "1", "--request-id", "hive",
                    "--fields", '{"label":"Control","inspection":"2026-01-01","occupied":false}')["record"]
    # Graph delivery and exact offline restore use the existing internal interfaces.
    host = RecordHost(identity)
    for module in (CARS, APIARY):
        assert host.sync_graph(module)["acknowledged"] == 1
    uid = host.resolve_graph(CARS, car["entity_ref"])["node_uid"]
    edge = host.link_graph(CARS, car["entity_ref"], f"notes:note:{note}", "RELATED_TO")
    service.update_note(root, note, content="At snapshot")
    update = ("update", car["reference"], "--revision", "1", "--version", "1", "--request-id", "edit",
              "--fields", '{"model":"At snapshot"}')
    saved = _records(root, *update)["record"]
    assert saved["version"] == 2
    assert host.sync_graph(CARS)["acknowledged"] == 1
    result = _public(root, "recovery", "snapshot", "--workspace", str(root))
    selected = result["generation_id"]
    assert selected == _settled_generation(enrolled)
    service.update_note(root, note, content="Later")
    _records(root, "update", car["reference"], "--revision", "1", "--version", "2",
             "--request-id", "later", "--fields", '{"model":"Later"}')
    _prompt(root, "rights", "revoke", APIARY, "1")
    rights = (storage.root / identity / "record-policy.json").read_bytes()
    selection = _restore_selection(enrolled, selected, _settled_generation(enrolled))
    root.rename(tmp_path / "preserved")
    assert _restore(enrolled, selection)["status"] == "restored"
    assert _public(root, "notes", "get", note)["data"]["content"] == "At snapshot"
    assert _records(root, "read", car["reference"])["record"] == saved
    assert _records(root, *update)["record"] == saved
    fresh = RecordHost(identity)
    assert fresh.rights(APIARY) == (2, frozenset())
    assert (storage.root / identity / "record-policy.json").read_bytes() == rights
    _deny(root, "operation_unavailable", "records", "read", hive["reference"])
    assert fresh.resolve_graph(CARS, saved["entity_ref"])["node_uid"] == uid
    assert {item["relationship_uid"] for item in fresh.traverse_graph(CARS, uid)["relationships"]} == {
        edge["relationship_uid"],
    }
    service.update_note(root, note, content="Continued")
    assert get_note(root, note)["content"] == "Continued"
    assert {item["relationship_uid"] for item in RecordHost(identity).traverse_graph(CARS, uid)["relationships"]} == {
        edge["relationship_uid"],
    }
    _prompt(root, "rights", "replace", APIARY, "2", *sorted(_GRAPH_RIGHTS))
    assert _records(root, "read", hive["reference"])["record"] == hive


@pytest.mark.parametrize("boundary", [
    "prepared", "committed", "source_committed", "bound", "head", "sealed", "published", "checkpoint", "completion",
])
def test_restart_protects_same_operation_without_replaying_notes(enrolled, boundary):
    root, identity, storage = enrolled
    _activate(root, CARS, "cars-r1.json")
    before = _state(identity)
    pid = os.fork()
    if pid == 0:
        try:
            publish = modules._publish_file
            rename = workspace_recovery._rename_new

            def interrupt_file(fd, name, content, **kwargs):
                publish(fd, name, content, **kwargs)
                if name == "pending.json":
                    value = json.loads(content)
                    if ((boundary == "source_committed" and value["phase"] == boundary)
                            or (boundary == "bound" and value["kind"] == "record_publication")):
                        os._exit(71)
                if name == {"head": "transition.json", "checkpoint": "record-checkpoint.json",
                            "completion": "completion.json"}.get(boundary):
                    os._exit(71)
                if boundary == "sealed" and name.startswith("record-open-") and "generation_digest" in json.loads(content):
                    os._exit(71)

            def interrupt_rename(source, destination):
                rename(source, destination)
                if boundary == "published":
                    os._exit(71)

            modules._publish_file = interrupt_file
            workspace_recovery._rename_new = interrupt_rename
            with mutation_scope(root):
                before_change()
                if boundary == "prepared":
                    os._exit(71)
                service.create_note(root, title="Only once", content="Durable")
                if boundary == "committed":
                    os._exit(71)
        except BaseException:
            os._exit(72)
        os._exit(73)

    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 71
    with storage.workspace(identity) as catalog:
        pending, completed = catalog._operation_records()
        assert (pending == completed) == (boundary == "completion")
    original = _fingerprint(root)
    if boundary != "completion":
        with pytest.raises(RecoveryStorageError):
            recovery_snapshots.snapshot(root)
        with pytest.raises(profiles.ProfileError):
            service.create_note(root, title="Unrelated", content="Refused")
        _deny(root, "invalid_declarative_publication", "records", "create", CARS, "--revision", "1",
              "--request-id", "competing", "--fields", '{"model":"Refused"}')
        result = _public(root, "recovery", "reprotect", "--workspace", str(root))
        assert result["generation_id"] == pending.generation_id
        assert result["operation_id"] == pending.operation_id
        if boundary == "prepared":
            assert result["reprotected"] == "source_unchanged"
        elif boundary in {"committed", "source_committed"}:
            assert result["reprotected"] == "source_changed"
    assert _fingerprint(root) == original
    history = _state(identity)
    assert history[1:] == before
    assert history[0]["manifest"]["generation_id"] == pending.generation_id
    assert history[0]["state"]["covered_intent"]["operation_id"] == pending.operation_id
    notes = list_notes(root)["items"]
    assert [item["title"] for item in notes] == ([] if boundary == "prepared" else ["Only once"])
    assert _records(root, "list", CARS)["items"] == []
    assert _state(identity) == history


@pytest.mark.parametrize("damage", ["foreign", "intent", "proof", "extra", "missing_builtin", "unrelated"])
def test_shared_denials_preserve_evidence(enrolled, damage):
    root, identity, storage = enrolled
    _activate(root, CARS, "cars-r1.json")
    catalog = storage.root / identity
    if damage == "foreign":
        profile = root / ".cerebro/profile.json"
        profile.write_text(json.dumps({**json.loads(profile.read_bytes()), "profile_id": str(uuid4())}))
    elif damage == "intent":
        pending = catalog / "pending.json"
        pending.write_text(json.dumps({**json.loads(pending.read_bytes()), "operation_id": str(uuid4())}))
    elif damage == "proof":
        proof = catalog / "record-generation.json"
        proof.write_bytes(proof.read_bytes() + b" ")
    elif damage == "extra":
        (root / ".cerebro/declarative-records/extra.sqlite3").touch(mode=0o600)
    elif damage == "missing_builtin":
        (root / ".cerebro/notes/notes.sqlite3").rename(root / "preserved.sqlite3")
    else:
        competing = PendingOperation(identity, str(uuid4()), str(uuid4()), "mutation")
        (catalog / "pending.json").write_bytes(recovery_storage._json(asdict(competing)))
    before = _fingerprint(root), _fingerprint(storage.root)
    for operation in (recovery_snapshots.snapshot, reestablish_protection):
        with pytest.raises((profiles.ProfileError, workspace_recovery.RecoveryError)):
            operation(root)
    with pytest.raises(profiles.ProfileError), mutation_scope(root):
        before_change()
    with storage.workspace(identity) as locked, pytest.raises(RecoveryStorageError):
        locked.complete(None)
    assert (_fingerprint(root), _fingerprint(storage.root)) == before


def test_shared_capture_excludes_competing_writers(enrolled, monkeypatch):
    root, identity, storage = enrolled
    _activate(root, CARS, "cars-r1.json")
    monkeypatch.setattr(recovery_storage, "_LOCK_TIMEOUT", 0)
    monkeypatch.setattr(profiles, "_WORKSPACE_LOCK_TIMEOUT", 0)
    with ThreadPoolExecutor(max_workers=1) as pool, mutation_scope(root):
        before_change()
        for operation, code in (
            (lambda: recovery_snapshots.snapshot(root), "workspace_busy"),
            (lambda: RecordHost(identity).call(CARS, "record.create", {"fields": {"model": "Competing"}},
                                               revision=1, request_id="competing"), "recovery_busy"),
        ):
            with pytest.raises(profiles.ProfileError) as denied:
                pool.submit(operation).result(timeout=10)
            assert denied.value.code == code
    with storage.workspace(identity) as catalog:
        assert catalog.pending() is None
