"""Registered workflow cuts, shared protection and offline restore in disposable VM fixtures."""

from contextlib import closing, contextmanager
import json
import os
import sqlite3

import pytest

from cerebro import recovery_snapshots, recovery_storage
from cerebro.application.definitions.record_publication import RecordPublication
from cerebro.application.definitions.record_storage import RecordStorage
from cerebro.core import modules
from cerebro.modules.forge import service as forge
from cerebro.modules.notes import service
from cerebro.modules.notes.queries import get_note
from cerebro.mutation import _fingerprint, reestablish_protection
from test_declarative_record_recovery import _restore, _restore_selection, _settled_generation
import test_workflow_history as fixtures
from test_workflow_history import DENIED, RIGHTS, fresh_history
from test_workflow_plan import forbidden
from test_workflow_write import SOURCE, TARGET


registered_lab = fixtures.registered_lab
workflow_environment = fixtures.workflow_environment


def _physical(lab, key):
    with closing(sqlite3.connect(lab.member(TARGET).as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        rows = db.execute("SELECT id, version, fields FROM records").fetchall()
        counts = [db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                  for table in ("requests", "history", "outbox")]
        assert counts == [len(rows)] * 3
        if not rows:
            return None
        (identity, version, fields), = rows
        assert version == 1 and json.loads(fields) == {"cost": 57}
        (receipt,), = db.execute("SELECT response FROM requests WHERE request_id = ?", (key,)).fetchall()
        record = json.loads(receipt)["record"]
        assert record["ref"] == {"module_id": TARGET, "record_id": identity}
        return record


def _interrupt(lab, key, boundary):
    pid = os.fork()
    if pid == 0:
        try:
            publish = modules._publish_file
            finish = RecordPublication._finish
            begin = recovery_storage.WorkspaceRecovery.begin

            def interrupt_begin(self, pending):
                if boundary == "before_intent":
                    os._exit(71)
                begin(self, pending)
                if boundary == "intent":
                    os._exit(71)

            def interrupt_file(fd, name, content, **options):
                if boundary == "before_head" and name == "transition.json":
                    os._exit(71)
                publish(fd, name, content, **options)
                if name == {"head": "transition.json", "checkpoint": "record-checkpoint.json",
                            "ack": "completion.json"}.get(boundary):
                    os._exit(71)
                if boundary == "seal" and name.startswith("record-open-") and "generation_digest" in json.loads(content):
                    os._exit(71)

            def interrupt_finish(*args):
                result = finish(*args)
                if boundary == "image":
                    os._exit(71)
                return result

            recovery_storage.WorkspaceRecovery.begin = interrupt_begin
            modules._publish_file = interrupt_file
            RecordPublication._finish = interrupt_finish
            lab.confirm(key)
        except BaseException:
            os._exit(72)
        os._exit(73)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 71


@pytest.mark.parametrize("boundary", [
    "before_intent", "intent", "before_head", "head", "image", "seal", "checkpoint", "ack",
])
def test_restart_preserves_effect_and_generation(registered_lab, boundary, monkeypatch):
    lab = registered_lab
    key = lab.approve_write()
    prior = _settled_generation(lab.enrolled)
    _interrupt(lab, key, boundary)
    with lab.storage.workspace(lab.identity) as catalog:
        pending, completed = catalog._operation_records()
    record = _physical(lab, key)
    before = _fingerprint(lab.workspace), _fingerprint(lab.storage.root)
    outcome = fresh_history(lab, key)
    assert (_fingerprint(lab.workspace), _fingerprint(lab.storage.root)) == before
    if boundary == "before_intent":
        assert record is None and outcome == DENIED and pending == completed
    elif boundary in {"intent", "before_head", "head"}:
        assert record is None and outcome == {"status": "publication_pending", "protected": False}
        assert pending != completed
    else:
        assert record is not None and outcome["record"] == record
        assert outcome["generation_id"] == pending.generation_id and outcome["operation_id"] == pending.operation_id
        assert outcome["protected"] is (boundary == "ack")
        assert outcome["status"] == ("ok" if boundary == "ack" else "protection_pending")
    with monkeypatch.context() as patch:
        patch.setattr(forge, "tool_result", forbidden)
        if boundary != "before_intent":
            patch.setattr(RecordStorage, "change", forbidden)
        if boundary in {"image", "checkpoint"}:
            proof = reestablish_protection(lab.workspace)
            assert proof["operation_id"] == pending.operation_id and proof["generation_id"] == pending.generation_id
        result = lab.confirm(key)
        assert result["protected"] is True and result["status"] == "ok"
        assert result == lab.confirm(key) == lab.history(key)
    assert result["record"] == _physical(lab, key)
    if record is not None:
        assert result["record"] == record
    assert result["generation_id"] == _settled_generation(lab.enrolled) != prior
    if boundary != "before_intent":
        assert result["generation_id"] == pending.generation_id and result["operation_id"] == pending.operation_id
    assert lab.rows(SOURCE) == [lab.source] and len(lab.env.workers) == 3


def test_concurrent_lost_responses(registered_lab, monkeypatch):
    lab = registered_lab
    key = lab.approve_write()
    prior = recovery_snapshots.generations(lab.identity)["valid"]
    monkeypatch.setattr(forge, "tool_result", forbidden)
    read_fd, write_fd = os.pipe()
    children = []
    for _ in range(2):
        pid = os.fork()
        if pid == 0:
            try:
                os.close(write_fd)
                assert os.read(read_fd, 1) == b"x"
                assert lab.confirm(key)["status"] == "ok"
                os._exit(0)
            except BaseException:
                os._exit(1)
        children.append(pid)
    os.close(read_fd)
    os.write(write_fd, b"xx")
    os.close(write_fd)
    assert [os.waitpid(pid, 0)[1] for pid in children] == [0, 0]
    result = fresh_history(lab, key)
    assert result == lab.confirm(key) and result["record"] == _physical(lab, key)
    assert recovery_snapshots.generations(lab.identity)["valid"][1:] == prior


def _contend(monkeypatch, lab, failures, *, code="recovery_busy", uncertain=False, revoke=False):
    original = recovery_storage._lock
    attempts = []

    @contextmanager
    def acquire(fd, identity):
        assert identity == lab.identity
        attempts.append(identity)
        if len(attempts) <= failures:
            if revoke:
                lab.confirmations.clear()
            raise recovery_storage.RecoveryStorageError(
                "Private contention diagnostic", code, domain_changes_may_be_committed=uncertain,
            ) from BlockingIOError()
        with original(fd, identity):
            yield

    monkeypatch.setattr(recovery_storage, "_lock", acquire)
    return attempts


def test_busy_confirmation_reloads_winners_protected_receipt(registered_lab, monkeypatch):
    lab = registered_lab
    key = lab.approve_write()
    winner = lab.confirm(key)
    assert winner["status"] == "ok" and winner["protected"] is True
    with monkeypatch.context() as patch:
        attempts = _contend(patch, lab, 1)
        patch.setattr(forge, "tool_result", forbidden)
        patch.setattr(RecordStorage, "change", forbidden)
        assert lab.confirm(key) == winner
        assert len(attempts) == 2
    assert _settled_generation(lab.enrolled) == winner["generation_id"]
    assert _physical(lab, key) == winner["record"]


@pytest.mark.parametrize("case, expected", [
    ("exhausted", 2), ("revoked", 2), ("history", 1), ("other", 1), ("uncertain", 1),
])
def test_initial_contention_is_bounded_and_private(registered_lab, monkeypatch, case, expected):
    lab = registered_lab
    key = lab.approve_write()
    before = _fingerprint(lab.workspace), _fingerprint(lab.storage.root)
    with monkeypatch.context() as patch:
        attempts = _contend(
            patch, lab, 2 if case == "exhausted" else 1,
            code="invalid_declarative_publication" if case == "other" else "recovery_busy",
            uncertain=case == "uncertain", revoke=case == "revoked",
        )
        patch.setattr(forge, "tool_result", forbidden)
        patch.setattr(RecordStorage, "change", forbidden)
        assert (lab.history(key) if case == "history" else lab.confirm(key)) == DENIED
        assert len(attempts) == expected
    assert (_fingerprint(lab.workspace), _fingerprint(lab.storage.root)) == before
    assert _physical(lab, key) is None


def test_busy_after_publication_never_reenters_confirmation(registered_lab, monkeypatch):
    lab = registered_lab
    key = lab.approve_write()

    def lose_response(*args, **kwargs):
        raise recovery_storage.RecoveryStorageError("Private late diagnostic", "recovery_busy") from BlockingIOError()

    with monkeypatch.context() as patch:
        attempts = _contend(patch, lab, 0)
        patch.setattr(RecordPublication, "authorize_response", lose_response)
        assert lab.confirm(key) == DENIED
        assert len(attempts) == 1
    saved = lab.history(key)
    assert saved["protected"] is True and saved["record"] == _physical(lab, key)


@pytest.mark.parametrize("boundary", ["before_head", "image"])
def test_pending_requires_current_rights_and_intact_evidence(registered_lab, boundary):
    lab = registered_lab
    key = lab.approve_write()
    _interrupt(lab, key, boundary)
    record = _physical(lab, key)
    lab.rights(SOURCE, set())
    assert lab.history(key) == lab.confirm(key) == DENIED
    lab.rights(SOURCE, RIGHTS)
    lab.confirmations.clear()
    assert lab.confirm(key) == DENIED
    assert lab.history(key)["protected"] is False
    catalog = lab.storage.root / lab.identity
    pending = json.loads((catalog / "pending.json").read_bytes())
    image = catalog / "record-journal" / (pending["generation_id"] + ".new.sqlite3")
    image.rename(catalog / "preserved-image")
    assert lab.history(key) == DENIED and _physical(lab, key) == record


def test_late_denial_withholds_response_but_not_protection(registered_lab, monkeypatch):
    lab = registered_lab
    key = lab.approve_write()
    original = recovery_snapshots._snapshot_locked

    def revoke(*args, **kwargs):
        result = original(*args, **kwargs)
        lab.env.denied.add((SOURCE, "record.read"))
        return result

    monkeypatch.setattr(recovery_snapshots, "_snapshot_locked", revoke)
    assert lab.confirm(key) == lab.history(key) == DENIED
    assert _physical(lab, key) is not None
    lab.env.denied.clear()
    assert lab.history(key)["protected"] and len(lab.env.workers) == 3


def test_capture_failure_reports_written_but_not_acknowledged(registered_lab, monkeypatch):
    lab = registered_lab
    key = lab.approve_write()
    prior = _settled_generation(lab.enrolled)

    def unavailable(*args, **kwargs):
        raise OSError("Synthetic capture failure")

    with monkeypatch.context() as patch:
        patch.setattr(recovery_snapshots, "_snapshot_locked", unavailable)
        result = lab.confirm(key)
        assert result["status"] == "protection_pending" and result["protected"] is False
        assert result == lab.history(key) and result["record"] == _physical(lab, key)
        assert _settled_generation(lab.enrolled) == prior
    with monkeypatch.context() as patch:
        patch.setattr(RecordStorage, "change", forbidden)
        patch.setattr(forge, "tool_result", forbidden)
        assert lab.confirm(key) == {**result, "protected": True, "status": "ok"}


def test_revoked_confirmation_at_prepare_cannot_be_completed_by_generic_recovery(registered_lab, monkeypatch):
    lab = registered_lab
    key = lab.approve_write()
    original = recovery_storage.WorkspaceRecovery.begin

    def revoke(catalog, pending):
        original(catalog, pending)
        lab.confirmations.clear()

    monkeypatch.setattr(recovery_storage.WorkspaceRecovery, "begin", revoke)
    assert lab.confirm(key) == DENIED
    assert lab.history(key) == {"status": "publication_pending", "protected": False}
    with pytest.raises(recovery_storage.RecoveryStorageError):
        reestablish_protection(lab.workspace)
    assert lab.confirm(key) == DENIED and _physical(lab, key) is None


@pytest.mark.parametrize("revoked", [SOURCE, TARGET])
def test_offline_restore_history_fence_and_current_policy(registered_lab, tmp_path, revoked):
    lab = registered_lab
    note = service.create_note(lab.workspace, title="Control", content="Original")
    key = lab.approve_write()
    saved = lab.confirm(key)
    selected = recovery_snapshots.snapshot(lab.workspace)["generation_id"]
    other = lab.approve_write()
    assert lab.confirm(other)["record"]["ref"] != saved["record"]["ref"]
    service.update_note(lab.workspace, note["id"], content="Later")
    lab.rights(revoked, set())
    selection = _restore_selection(lab.enrolled, selected, _settled_generation(lab.enrolled))
    lab.workspace.rename(tmp_path / "preserved-original")
    assert _restore(lab.enrolled, selection)["status"] == "restored"
    assert lab.owner.rights(revoked) == (2, frozenset())
    assert lab.history(key) == lab.confirm(key) == DENIED
    assert get_note(lab.workspace, note["id"])["content"] == "Original"
    lab.rights(revoked, RIGHTS)
    assert fresh_history(lab, key) == lab.history(key) == lab.confirm(key) == saved
    assert lab.history(other) == lab.confirm(other) == DENIED
    assert _physical(lab, key) == saved["record"] and lab.rows(SOURCE) == [lab.source]
    assert _settled_generation(lab.enrolled) == selected and len(lab.env.workers) == 6
