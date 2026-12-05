"""Explicit, backed-up repair of verified derived registrations and durable delivery."""

from pathlib import Path
import sqlite3

from cerebro.mutation import mutation_scope
from contextlib import nullcontext
from cerebro.core.modules import available_module_keys
from cerebro.core.profiles import ProfileError, _workspace_directory
from .integrity import Issues, bound_details, inspect_structure, json_safe
from .migrations import utc_now
from .protocol import entity_delivery_keys, validate_entities
from .reconcile import inspect_modules
from .registry import apply_entities, validate
from .storage import _backup, database


def _bounded_report(result, limit):
    return json_safe(bound_details(result, ("actions", "applied", "skipped", "backups"), limit))


def _plan(context, snapshots, available):
    plans = []
    for module in sorted(set(context["modules"]) | set(snapshots)):
        registration = context["modules"].get(module)
        nodes = [node for node in context["nodes"] if node["owner_module"] == module]
        if module not in available:
            if ((registration and registration["status"] != "unavailable")
                    or any(node["status"] != "unavailable" for node in nodes)):
                plans.append({"module": module, "action": "mark_unavailable", "entities": len(nodes)})
            continue
        snapshot = snapshots.get(module)
        if snapshot is None:
            continue
        indexed = {(node["entity_type"], node["entity_uid"]): node for node in nodes}
        changed, conflicts = 0, 0
        for entity in snapshot["entities"]:
            node = indexed.get((entity.entity_type, entity.entity_uid))
            if node is not None and node["created_at"] != entity.created_at:
                conflicts += 1
                continue
            state = "active" if entity.deleted_at is None else "soft_deleted"
            changed += (node is None or node["status"] != state or node["deleted_at"] != entity.deleted_at
                        or node["updated_at"] != entity.updated_at)
        adapter = snapshot["adapter"]
        metadata = (registration is None or registration["status"] != "installed"
                    or registration["module_schema_version"] != adapter.schema_version)
        if changed or metadata or snapshot["pending"]:
            plans.append({"module": module, "action": "synchronize_module", "entities": changed,
                          "pending_events": len(snapshot["pending"]), "registration": metadata,
                          "identity_conflicts": conflicts})
    return plans


def _write_registration(db, module, version):
    db.execute("INSERT INTO graph_modules VALUES (?, ?, 'installed', ?, ?) "
               "ON CONFLICT(module_name) DO UPDATE SET module_schema_version=excluded.module_schema_version, "
               "status='installed', updated_at=excluded.updated_at "
               "WHERE status!='installed' OR module_schema_version!=excluded.module_schema_version",
               (module, version, utc_now(), utc_now()))


def repair(root: Path, *, apply=False, adapters=None, available_modules=None, limit=100):
    """Apply only supported non-destructive actions; every retry is idempotent.

    The workspace lock coordinates Cerebro writers, not unrestricted shell users.
    Each database commits independently. A failed acknowledgement leaves the
    durable revision pending after an already committed, retry-safe Graph update.
    """
    with (mutation_scope(root) if apply else nullcontext()), _workspace_directory(root) as (canonical, _):
        available = available_module_keys(canonical) if available_modules is None else set(available_modules)
        issues = Issues(limit)
        context = inspect_structure(canonical, issues)
        structural_errors = issues.errors
        snapshots = (inspect_modules(canonical, context, issues, adapters=adapters, available_modules=available)
                     if context["schema_valid"] and not structural_errors else {})
        plans = _plan(context, snapshots, available) if not structural_errors else []
        result = {"mode": "apply" if apply else "dry_run", "actions": plans, "applied": [],
                  "skipped": [], "backups": [], "inspected": context["inspected"]}
        if not apply:
            result.update(issues.report())
            return _bounded_report(result, limit)
        if structural_errors or not context["schema_valid"]:
            result["skipped"] = [{**plan, "reason": "manual_intervention_required"} for plan in plans]
            issues.add("REPAIR_REQUIRES_MANUAL_INTERVENTION", "schema", severity="error")
            result.update(issues.report())
            return _bounded_report(result, limit)
        if not plans:
            result.update(issues.report())
            return _bounded_report(result, limit)
        try:
            with database(canonical) as (db, _, _, _, directory_fd):
                result["backups"].append(_backup(db, directory_fd, "repair"))
        except (ProfileError, sqlite3.Error, OSError) as exc:
            result["skipped"] = [{**plan, "reason": "backup_failed"} for plan in plans]
            issues.add("REPAIR_BACKUP_FAILED", "sqlite", severity="error", message=str(exc))
            result.update(issues.report())
            return _bounded_report(result, limit)
        failures = []
        for plan in plans:
            module = plan["module"]
            if plan.get("identity_conflicts"):
                result["skipped"].append({**plan, "reason": "identity_conflict"})
                continue
            committed = False
            try:
                if plan["action"] == "mark_unavailable":
                    with database(canonical, install=True, create=False) as (db, root, registration, *_):
                        validate(db, root, registration)
                        with db:
                            db.execute("UPDATE graph_modules SET status='unavailable', updated_at=? "
                                       "WHERE module_name=? AND status!='unavailable'", (utc_now(), module))
                            db.execute("UPDATE graph_nodes SET status='unavailable', updated_at=? "
                                       "WHERE owner_module=? AND status!='unavailable'", (utc_now(), module))
                    result["applied"].append(plan)
                    continue
                snapshot = snapshots[module]
                adapter = snapshot["adapter"]
                replay_supported = False
                if snapshot["pending"]:
                    with adapter.read_session(canonical) as session:
                        backup = getattr(session, "backup", None)
                        if callable(backup):
                            with database(canonical) as (_, _, _, _, directory_fd):
                                result["backups"].append(backup(directory_fd))
                            replay_supported = True
                session_factory = adapter.session if replay_supported else adapter.read_session
                with session_factory(canonical) as session:
                    entities = sorted(validate_entities(adapter, session.entities()),
                                      key=lambda entity: (entity.entity_type, entity.entity_uid))
                    pending = dict(session.pending())
                    if entities != snapshot["entities"] or pending != snapshot["pending"]:
                        raise ProfileError("Module changed after repair planning; retry diagnostics.", "repair_snapshot_changed")
                    authoritative_uids = entity_delivery_keys(adapter, entities)
                    with database(canonical, install=True, create=False) as (db, root, registration, *_):
                        validate(db, root, registration)
                        with db:
                            db.execute("BEGIN IMMEDIATE")
                            _write_registration(db, module, adapter.schema_version)
                            apply_entities(db, adapter, entities)
                    committed = True
                    result["applied"].append({**plan, "pending_events": 0})
                    # Only a present, validated authoritative identity can authorize
                    # acknowledgement. Orphan events remain durable for investigation.
                    revisions = {key: revision for key, revision in pending.items() if key in authoritative_uids}
                    if revisions and replay_supported:
                        session.acknowledge(revisions)
                # Session exit commits the outbox acknowledgement. A failed
                # module commit must never be reported as a delivered event.
                if revisions and replay_supported:
                    result["applied"].append({"module": module, "action": "replay_pending", "events": len(revisions)})
                skipped_count = len(pending) - (len(revisions) if replay_supported else 0)
                if skipped_count:
                    result["skipped"].append({"module": module, "action": "replay_pending", "events": skipped_count,
                                              "reason": "missing_authoritative_entity" if replay_supported else "module_backup_unavailable"})
            except Exception as exc:
                failures.append({"module": module, "message": str(exc), "graph_committed": committed})
                result["skipped"].append({**plan, "reason": getattr(exc, "code", "repair_action_failed"),
                                          "graph_committed": committed})
        # Report current state, not pre-repair findings that were successfully fixed.
        final = Issues(limit)
        current = inspect_structure(canonical, final)
        if current["schema_valid"] and not final.errors:
            inspect_modules(canonical, current, final, adapters=adapters, available_modules=available)
        for failure in failures:
            final.add("REPAIR_ACTION_FAILED", "module_consistency", severity="error", **failure)
        result.update(final.report())
        result["inspected"] = current["inspected"]
        return _bounded_report(result, limit)
