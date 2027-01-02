"""Owner-confirmed Tasks migration with separate source and Graph commits."""

from contextlib import closing
from itertools import zip_longest
import os
from pathlib import Path
import sqlite3
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4

from cerebro import recovery_snapshots, recovery_validation, workspace_recovery
from cerebro.core import modules
from cerebro.core.access import require_local_owner, require_write
from cerebro.core.graph.protocol import validate_entities
from cerebro.core.graph.registry import validate as validate_graph
from cerebro.core.graph.relationships import prepare_owned_types
from cerebro.core.graph.storage import database as graph_database
from cerebro.core.profiles import _read_registration, _workspace_directory, require_registration
from cerebro.module_sdk import ModuleError
from cerebro.mutation import _fingerprint, before_change, current_scope, is_internal, recovery_internal
from cerebro.recovery_storage import RecoveryStorage
from cerebro.workspace_recovery import RecoveryError

from . import storage
from .graph_adapter import TasksAdapter, TasksSession
from .storage import SCHEMA_VERSION, database


def _graph_blockers(graph, version, session):
    registration = graph.execute(
        "SELECT module_schema_version, status FROM graph_modules WHERE module_name='tasks'"
    ).fetchone()
    blockers = []
    resume = version == 2 and registration is not None and tuple(registration) == (1, "installed")
    if not resume and (registration is None or tuple(registration) != (version, "installed")):
        blockers.append("graph_module_registration_mismatch")

    # A pending delivery may legitimately have no node yet. Never deliver it during inspection.
    pending = session.pending()
    if any(not isinstance(revision, str) or not revision for revision in pending.values()):
        raise ModuleError("Tasks Graph outbox is invalid.", "invalid_tasks_schema")
    nodes = {
        (kind, uid): created for kind, uid, created in graph.execute(
            "SELECT entity_type, entity_uid, created_at FROM graph_nodes WHERE owner_module='tasks'"
        )
    }
    try:
        for entity in validate_entities(TasksAdapter(), session.entities()):
            created = nodes.pop((entity.entity_type, entity.entity_uid), None)
            if created is None:
                if entity.entity_uid not in pending and "missing_graph_node" not in blockers:
                    blockers.append("missing_graph_node")
            elif created != entity.created_at:
                raise ModuleError("Task creation identity conflicts with Graph.", "graph_entity_identity_conflict")
    except (ValueError, TypeError, AttributeError) as exc:
        raise ModuleError("Tasks contains an invalid task identity.", "invalid_tasks_schema") from exc
    if nodes:
        blockers.append("missing_authoritative_task")
    return blockers, resume


def preview_migration(root):
    """Acquire the existing Recovery lock before the workspace lock. Never register on preview."""
    require_local_owner()
    identity = require_registration(root)["profile_id"]
    with RecoveryStorage().workspace(identity) as catalog:
        if catalog.entry["workspace_path"] != str(root):
            raise ModuleError("Recovery belongs to a different workspace.", "profile_mismatch")
        plan = _inspect(root)
        if plan["profile_id"] != identity:
            raise ModuleError("Workspace identity changed during inspection.", "profile_mismatch")
        if catalog.pending() is not None:
            plan["blockers"].append("recovery_pending")
        if plan["changed"] and not catalog.retention().automatic_backup:
            plan["blockers"].append("backup_required")
        if plan["changed"] and catalog._shared():
            # Shared record publication refuses recoverable_incomplete historical sources.
            plan["blockers"].append("shared_recovery_requires_complete_source")
        return plan


def _inspect(root):
    with database(root, preview=True) as db, graph_database(root) as (graph, canonical, profile, *_):
        graph.execute("BEGIN")
        validate_graph(graph, canonical, profile)
        version = db.execute("PRAGMA user_version").fetchone()[0]
        blockers, resume = _graph_blockers(graph, version, TasksSession(db))
        if resume and db.execute("SELECT 1 FROM tasks WHERE due_date IS NOT NULL LIMIT 1").fetchone():
            blockers.append("unexpected_tasks_data")
        try:
            fingerprint = _fingerprint(canonical)
        except RecoveryError as exc:
            raise ModuleError("Cannot verify the workspace contents.", "unsafe_path") from exc
        return {
            "module": "tasks", "root": str(canonical), "profile_id": profile["profile_id"],
            "database_id": db.execute("SELECT database_id FROM tasks_metadata").fetchone()[0],
            "source_schema": version, "target_schema": SCHEMA_VERSION,
            "task_count": db.execute("SELECT count(*) FROM tasks").fetchone()[0],
            "changed": version != SCHEMA_VERSION or resume, "resume": resume,
            "blockers": blockers, "source_fingerprint": fingerprint,
        }


def raise_blocked(plan):
    if "recovery_pending" in plan["blockers"]:
        raise ModuleError("Inspect Recovery and use recovery reprotect --workspace PATH before continuing. "
                          "Do not repeat a committed change.", "recovery_pending",
                          details={"domain_changes_may_be_committed": True})
    if "backup_required" in plan["blockers"]:
        raise ModuleError("Tasks migration requires automatic Recovery.", "backup_required")
    raise ModuleError("Resolve the Tasks migration blockers before proceeding.", "migration_blocked",
                      details={"blockers": plan["blockers"]})


def _protect_source(scope, plan):
    """Require a new verified generation, even when a historical baseline exists."""
    generation = str(uuid4())
    with recovery_internal():
        backup = recovery_snapshots._snapshot_locked(
            scope.root, storage=scope.storage, catalog=scope.catalog,
            generation_id=generation, include_pending=False,
        )
        with modules._child(scope.catalog._fd, "generations") as history:
            record = recovery_snapshots._bound_generation(history, scope.catalog, generation)
    manifest, state = record["manifest"], record["state"]
    if (backup["generation_id"] != generation or backup["workspace_id"] != scope.identity
            or manifest["workspace_path"] != str(scope.root)
            or manifest["archive_sha256"] != backup["archive_sha256"]
            or state["databases"]["tasks"]["schema_version"] != plan["source_schema"]
            or state["modules"]["tasks"]["state"] != "installed"):
        raise ModuleError("Recovery did not verify the Tasks source.", "backup_required")
    return backup


def _verify_resume(scope):
    """Prove the only Tasks change since a verified v1 backup was the new empty column."""
    with modules._child(scope.catalog._fd, "generations") as history:
        records = recovery_snapshots._generations(history, scope.catalog)["valid"]
        source = next((record for record in records
                       if record["state"]["databases"].get("tasks", {}).get("schema_version") == 1), None)
        if source is None:
            raise ModuleError("Cannot verify the prior Tasks v1 backup. Inspect Recovery.", "backup_required")
        manifest = source["manifest"]
        archive = Path(f"/proc/self/fd/{history}") / manifest["generation_id"]
        with modules._child(scope.catalog._fd, "staging") as staging, \
                TemporaryDirectory(dir=f"/proc/self/fd/{staging}") as directory:
            saved, digest = workspace_recovery._stage_backup(archive, Path(directory))
            if digest != manifest["archive_sha256"]:
                raise ModuleError("Tasks source backup changed.", "backup_required")
            _compare_source(scope, saved)


def _compare_source(scope, saved):
    """Compare logical rows because the SQLite backup API changes database headers."""
    copies = recovery_validation.database_paths(saved)
    binding = (scope.identity, str(scope.root), os.getuid())
    with closing(recovery_validation._connect(copies["tasks"])) as old, database(scope.root, preview=True) as db:
        if storage._validate(old, binding) != 1:
            raise ModuleError("Expected a verified Tasks schema 1 source.", "backup_required")
        for query in (
            "SELECT * FROM tasks_metadata",
            "SELECT id, title, description, priority, activity_key, due_at, started_at, completed_at, "
            "created_at, updated_at, deleted_at FROM tasks ORDER BY id",
            "SELECT * FROM graph_outbox ORDER BY entity_uid",
        ):
            if any(a != b for a, b in zip_longest(old.execute(query), map(tuple, db.execute(query)))):
                raise ModuleError("Tasks differs from the protected v1 source.", "migration_source_mismatch")
    with closing(recovery_validation._connect(copies["graph"])) as old, graph_database(scope.root) as (graph, *_):
        if any(a != b for a, b in zip_longest(old.iterdump(), graph.iterdump())):
            raise ModuleError("Graph differs from the protected v1 source.", "migration_source_mismatch")


def _convert_v1(db, binding, plan):
    """SQLite adds the nullable column without rewriting rows or firing task triggers."""
    if (not db.in_transaction or storage._validate(db, binding) != 1
            or db.execute("SELECT database_id FROM tasks_metadata").fetchone()[0] != plan["database_id"]):
        raise ModuleError("Tasks source changed. Review a new preview.", "confirmation_required")
    db.execute(f"ALTER TABLE tasks ADD COLUMN {storage.DUE_DATE_COLUMN}")
    db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    if (storage._validate(db, binding) != SCHEMA_VERSION
            or db.execute("SELECT count(*), count(due_date) FROM tasks").fetchone() != (plan["task_count"], 0)
            or db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
        raise ModuleError("Tasks migration failed validation.", "invalid_tasks_schema")


def _upgrade_source(scope, plan):
    # Only this transaction can write v1. Ordinary database() sessions always refuse it.
    if scope is not current_scope() or scope.pending is None or scope.catalog.pending() != scope.pending:
        raise ModuleError("Tasks migration requires a prepared Recovery intent.", "recovery_pending")
    with _workspace_directory(scope.root, write=True) as (root, workspace_fd):
        profile = _read_registration(workspace_fd, root)
        binding = (profile["profile_id"], str(root), os.getuid())
        if profile["profile_id"] != scope.identity:
            raise ModuleError("Tasks workspace identity changed.", "profile_mismatch")
        with modules._child(workspace_fd, "tasks") as directory, \
                storage._database_file(directory, False) as (filename, created), \
                storage._connect(directory, filename, write=True, created=created) as db, db:
            db.execute("BEGIN IMMEDIATE")
            _convert_v1(db, binding, plan)


def _reconcile_registration(root, plan):
    """Update only the existing module version. Full Graph sync would consume the outbox."""
    current = _inspect(root)
    if (not current["resume"] or current["blockers"]
            or any(current[key] != plan[key] for key in ("profile_id", "database_id", "root", "task_count"))):
        raise ModuleError("Tasks registration requires inspection.", "tasks_registration_pending")
    prepare_owned_types(root, {}, apply=True, module_version=("tasks", SCHEMA_VERSION))
    final = _inspect(root)
    if final["changed"] or final["blockers"]:
        raise ModuleError("Tasks Graph registration is incomplete.", "tasks_registration_pending")


def _apply_locked(scope, plan):
    """Apply a locally confirmed plan inside the caller's outer Recovery scope."""
    require_local_owner()
    require_write()
    if scope is None or scope is not current_scope() or is_internal():
        raise ModuleError("Tasks migration requires a protected operation.", "mutation_scope_required")
    if not scope.automatic_backup or scope.initial is None:
        raise ModuleError("Migration requires automatic Recovery and a verifiable workspace.", "backup_required")
    if scope.catalog.pending() is not None:
        raise_blocked({"blockers": ["recovery_pending"]})
    if scope.catalog._shared():
        raise_blocked({"blockers": ["shared_recovery_requires_complete_source"]})
    if (not plan["changed"] or plan["blockers"] or scope.identity != plan["profile_id"]
            or scope.initial != plan["source_fingerprint"] or _inspect(scope.root) != plan):
        raise ModuleError("Tasks migration target or contents changed. Review a new preview.", "confirmation_required")
    try:
        if plan["resume"]:
            _verify_resume(scope)
        backup = _protect_source(scope, plan)
    except ModuleError:
        raise
    except (OSError, RecoveryError, sqlite3.Error, tarfile.TarError, KeyError, TypeError, ValueError,
            OverflowError, RecursionError) as exc:
        raise ModuleError("Cannot verify the source backup. Inspect Recovery before migration.", "backup_required") from exc

    before_change()
    if _inspect(scope.root) != plan:
        raise ModuleError("The source changed during protection. Review a new preview.", "confirmation_required")
    if not plan["resume"]:
        try:
            _upgrade_source(scope, plan)
        except sqlite3.Error as exc:
            raise ModuleError("Tasks schema conversion failed.", "tasks_database_error") from exc
    try:
        _reconcile_registration(scope.root, plan)
    except (ModuleError, OSError, sqlite3.Error) as exc:
        raise ModuleError(
            "Tasks schema 2 is committed. Inspect Recovery and preview Tasks migration again before resuming.",
            "tasks_registration_pending", details={"source_schema_committed": True,
                                                    "backup_generation_id": backup["generation_id"]},
        ) from exc
    return backup
