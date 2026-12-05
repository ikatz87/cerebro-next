"""Universal, read-only comparison against complete authoritative module snapshots."""

from pathlib import Path
import sqlite3

from cerebro.mutation import protect
from cerebro.core.modules import available_module_keys
from cerebro.core.profiles import ProfileError, _workspace_directory
from .integrity import Issues, inspect_structure
from .protocol import entity_delivery_keys, validate_entities


@protect
def inspect_modules(root, context, issues, *, adapters=None, available_modules=None):
    """Return validated repair inputs; diagnostics never acknowledge an outbox."""
    issues.groups["module_consistency"] = "ok"
    adapters = {} if adapters is None else adapters
    available = available_module_keys(root) if available_modules is None else set(available_modules)
    snapshots = {}
    owners = {node["owner_module"] for node in context["nodes"]}
    for module in sorted(set(context["modules"]) | owners | available):
        registration = context["modules"].get(module)
        nodes = [node for node in context["nodes"] if node["owner_module"] == module]
        if module not in available:
            issues.add("MODULE_UNAVAILABLE", "module_consistency", module=module)
            if ((registration and registration["status"] != "unavailable")
                    or any(node["status"] != "unavailable" for node in nodes)):
                issues.add("MODULE_AVAILABILITY_MISMATCH", "module_consistency", module=module,
                           repairable=True, suggested_action="mark_unavailable")
            continue
        adapter = adapters.get(module)
        if adapter is None or not callable(getattr(adapter, "read_session", None)):
            issues.add("MODULE_CONSISTENCY_UNVERIFIABLE", "module_consistency", module=module)
            continue
        try:
            if (adapter.module_key != module or type(adapter.schema_version) is not int
                    or adapter.schema_version < 1):
                raise ValueError("Adapter identity or schema version does not match its registration.")
            with adapter.read_session(root) as session:
                entities = sorted(validate_entities(adapter, session.entities()),
                                  key=lambda entity: (entity.entity_type, entity.entity_uid))
                entity_delivery_keys(adapter, entities)
                pending = dict(session.pending())
                if any(not isinstance(key, str) or not key or not isinstance(revision, str) or not revision
                       for key, revision in pending.items()):
                    raise ValueError("Adapter returned an invalid pending revision.")
        except (ValueError, TypeError, AttributeError) as exc:
            issues.add("INVALID_MODULE_SNAPSHOT", "module_consistency", severity="error", module=module, message=str(exc))
            continue
        except (ProfileError, sqlite3.Error, OSError) as exc:
            issues.add("MODULE_CONSISTENCY_UNVERIFIABLE", "module_consistency", module=module,
                       reason=getattr(exc, "code", "module_read_failed"), message=str(exc))
            continue
        except Exception as exc:
            issues.add("MODULE_CHECK_FAILED", "module_consistency", severity="error", module=module, message=str(exc))
            continue
        context["inspected"]["module_entities"] += len(entities)
        context["inspected"]["pending_events"] += len(pending)
        snapshots[module] = {"adapter": adapter, "entities": entities, "pending": pending}
        if registration is None:
            issues.add("MISSING_MODULE_REGISTRATION", "module_consistency", module=module,
                       repairable=True, suggested_action="register_module")
        elif registration["status"] != "installed":
            issues.add("MODULE_AVAILABILITY_MISMATCH", "module_consistency", module=module,
                       repairable=True, suggested_action="mark_installed")
        if registration and registration["module_schema_version"] != adapter.schema_version:
            issues.add("MODULE_SCHEMA_MISMATCH", "module_consistency", module=module,
                       repairable=True, suggested_action="update_module_registration")
        indexed = {(node["entity_type"], node["entity_uid"]): node for node in nodes}
        authoritative = {(entity.entity_type, entity.entity_uid): entity for entity in entities}
        for key, entity in authoritative.items():
            details = {"module": module, "entity_type": entity.entity_type, "entity_uid": entity.entity_uid}
            node = indexed.get(key)
            if node is None:
                issues.add("MISSING_GRAPH_NODE", "module_consistency", repairable=True,
                           suggested_action="register", **details)
                continue
            expected = "active" if entity.deleted_at is None else "soft_deleted"
            if node["created_at"] != entity.created_at:
                issues.add("ENTITY_IDENTITY_CONFLICT", "module_consistency", severity="error",
                           node_uid=node["node_id"], **details)
                continue
            if node["status"] != expected or node["deleted_at"] != entity.deleted_at:
                issues.add("LIFECYCLE_MISMATCH", "module_consistency", repairable=True,
                           suggested_action="restore_authoritative_lifecycle", node_uid=node["node_id"],
                           graph_status=node["status"], expected_status=expected, **details)
            elif node["updated_at"] != entity.updated_at:
                issues.add("STALE_GRAPH_REVISION", "module_consistency", repairable=True,
                           suggested_action="synchronize", node_uid=node["node_id"], **details)
        for key, node in indexed.items():
            if key not in authoritative:
                issues.add("MISSING_AUTHORITATIVE_ENTITY", "module_consistency", module=module,
                           entity_type=node["entity_type"], entity_uid=node["entity_uid"],
                           node_uid=node["node_id"], suggested_action="manual_investigation")
        if pending:
            issues.add("PENDING_SYNC_EVENTS", "module_consistency", module=module, count=len(pending),
                       repairable=True, suggested_action="replay_pending")
    return snapshots


@protect
def reconcile(root: Path, *, adapters=None, available_modules=None, limit=100):
    """Identify differences only; a complete report never implies applied changes."""
    with _workspace_directory(root) as (canonical, _):
        issues = Issues(limit)
        context = inspect_structure(canonical, issues)
        if context["schema_valid"] and not issues.errors:
            inspect_modules(canonical, context, issues, adapters=adapters, available_modules=available_modules)
        result = issues.report()
        result.update({"mode": "read_only", "inspected": context["inspected"]})
        return result
