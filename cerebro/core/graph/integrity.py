"""Read-only structural Graph diagnostics with bounded, stable issue records."""

from pathlib import Path
import math
import re
import sqlite3

from cerebro.core.profiles import ProfileError, _workspace_directory
from .migrations import BUILTIN_TYPES, SCHEMA_VERSION, validate_history
from .storage import SCHEMAS, _metadata, _validate_schema, database


def json_safe(value):
    """Keep corrupt SQLite storage classes machine-readable without binary data."""
    if isinstance(value, bytes):
        return {"invalid_sqlite_type": "blob", "length": len(value)}
    if isinstance(value, float) and not math.isfinite(value):
        return {"invalid_sqlite_type": "real", "finite": False}
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


def bound_details(result, names, limit):
    """Bound response arrays after inspection/execution, retaining exact totals."""
    for name in names:
        if name in result:
            values = result[name]
            result[f"{name}_count"] = len(values)
            result[f"{name}_truncated"] = len(values) > limit
            result[name] = values[:limit]
    return result


class Issues:
    """Count every finding while retaining only a bounded deterministic sample."""

    def __init__(self, limit=100):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Issue limit must be between 1 and 1000.")
        self.limit = limit
        self.items = []
        self.total = 0
        self.errors = 0
        self.groups = {}

    def add(self, code, group, *, severity="warning", repairable=False, **details):
        self.total += 1
        self.errors += severity == "error"
        current = self.groups.get(group, "ok")
        self.groups[group] = "error" if severity == "error" or current == "error" else "warning"
        if len(self.items) < self.limit:
            self.items.append(json_safe({"code": code, "severity": severity, "repairable": repairable, **details}))

    def report(self):
        return {"integrity": "error" if self.errors else "warning" if self.total else "ok",
                "checks": {key: self.groups.get(key, "ok") for key in
                           ("sqlite", "schema", "nodes", "relationships", "module_consistency")},
                "issues_found": self.total, "issues": self.items,
                "issues_truncated": self.total > len(self.items)}


def inspect_structure(root: Path, issues: Issues):
    """Inspect damaged data without invoking normal fail-fast read validation."""
    context = {"modules": {}, "nodes": [], "schema_valid": False, "schema_version": None, "status": {},
               "inspected": {"nodes": 0, "relationships": 0, "module_entities": 0, "pending_events": 0}}
    for group in ("sqlite", "schema", "nodes", "relationships", "module_consistency"):
        issues.groups[group] = "not_checked"
    try:
        with database(root) as (db, canonical, registration, *_):
            db.execute("BEGIN")
            context["schema_version"] = db.execute("PRAGMA user_version").fetchone()[0]
            issues.groups["sqlite"] = "ok"
            for row in db.execute("PRAGMA integrity_check"):
                if row[0] != "ok":
                    issues.add("SQLITE_INTEGRITY_FAILED", "sqlite", severity="error", message=row[0])
            try:
                issues.groups["schema"] = "ok"
                version = validate_history(db)
                if version != SCHEMA_VERSION:
                    raise ProfileError("Graph schema requires an explicit upgrade.", "graph_upgrade_required")
                _validate_schema(db)
                metadata = _metadata(db, canonical, registration)
                context["schema_valid"] = True
                context["status"] = {"workspace_id": registration["profile_id"], "module": "graph",
                                     "available": True, "initialized": True,
                                     "database_id": metadata["database_id"], "profile_id": registration["profile_id"],
                                     "database": str(canonical / ".cerebro" / "graph.sqlite3"), "migrations_valid": True}
            except ProfileError as exc:
                issues.add(exc.code.upper(), "schema", severity="error", message=str(exc))
                if exc.code == "graph_profile_mismatch":
                    return context
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            required = {name for name, sql in SCHEMAS[SCHEMA_VERSION].items() if sql.startswith("CREATE TABLE")}
            for name in sorted(required - tables):
                issues.add("MISSING_GRAPH_TABLE", "schema", severity="error", table=name)
            # Even a damaged schema must prove workspace binding before any
            # retained module/entity identities can be disclosed.
            if not context["schema_valid"]:
                metadata_columns = {row[1] for row in db.execute("PRAGMA table_info(graph_meta)")}
                if not {"singleton", "profile_id", "workspace_root", "owner_uid", "database_id", "created_at"} <= metadata_columns:
                    return context
                try:
                    _metadata(db, canonical, registration)
                except ProfileError as exc:
                    issues.add(exc.code.upper(), "schema", severity="error", message=str(exc))
                    return context
            # Unknown/missing column definitions must never be interpreted as current data.
            shapes = {"graph_modules": {"module_name", "module_schema_version", "status", "registered_at", "updated_at"},
                      "graph_nodes": {"node_id", "owner_module", "entity_type", "entity_uid", "status", "created_at", "updated_at", "deleted_at"},
                      "graph_relationships": {"relationship_uid", "source_node_uid", "target_node_uid", "relation_type", "status", "created_at", "updated_at", "deleted_at"},
                      "graph_relationship_types": {"name", "symmetric", "builtin", "created_at"}}
            usable = {table for table, columns in shapes.items() if table in tables and columns <=
                      {row[1] for row in db.execute(f"PRAGMA table_info({table})")}}
            if "graph_modules" in usable:
                context["modules"] = {row["module_name"]: dict(row) for row in db.execute(
                    "SELECT * FROM graph_modules ORDER BY module_name")}
                for module in context["modules"].values():
                    if (not isinstance(module["module_name"], str)
                            or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", module["module_name"])
                            or module["status"] not in ("installed", "unavailable")
                            or type(module["module_schema_version"]) is not int or module["module_schema_version"] < 1):
                        issues.add("INVALID_MODULE_REGISTRATION", "nodes", severity="error", module=module["module_name"])
            if "graph_nodes" in usable:
                if issues.groups["nodes"] == "not_checked":
                    issues.groups["nodes"] = "ok"
                context["nodes"] = [dict(row) for row in db.execute(
                    "SELECT * FROM graph_nodes ORDER BY owner_module, entity_type, entity_uid, node_id")]
                context["inspected"]["nodes"] = len(context["nodes"])
                for row in db.execute("SELECT node_id, count(*) FROM graph_nodes GROUP BY node_id "
                                      "HAVING count(*)>1 ORDER BY node_id"):
                    issues.add("DUPLICATE_NODE_IDENTITY", "nodes", severity="error", node_uid=row[0], count=row[1])
                seen = set()
                for node in context["nodes"]:
                    identity = (node["owner_module"], node["entity_type"], node["entity_uid"])
                    details = {"module": node["owner_module"], "node_uid": node["node_id"],
                               "entity_type": node["entity_type"], "entity_uid": node["entity_uid"]}
                    if identity in seen:
                        issues.add("DUPLICATE_LOGICAL_ENTITY", "nodes", severity="error", **details)
                    seen.add(identity)
                    if node["owner_module"] not in context["modules"]:
                        issues.add("MISSING_MODULE_REGISTRATION", "nodes", severity="error", **details)
                    if (any(not isinstance(node[key], str) or not node[key].strip() for key in
                            ("node_id", "owner_module", "entity_type", "entity_uid", "created_at", "updated_at"))
                            or len(str(node["entity_uid"])) > 512):
                        issues.add("INVALID_NODE_REFERENCE", "nodes", severity="error", **details)
                    if (node["status"] not in ("active", "soft_deleted", "unavailable")
                            or node["status"] == "active" and node["deleted_at"] is not None
                            or node["status"] == "soft_deleted" and not node["deleted_at"]
                            or node["deleted_at"] is not None and
                            (not isinstance(node["deleted_at"], str) or not node["deleted_at"].strip())):
                        issues.add("INVALID_NODE_LIFECYCLE", "nodes", severity="error", **details)
            if "graph_relationships" in usable:
                if {"graph_nodes", "graph_relationship_types"} <= usable:
                    issues.groups["relationships"] = "ok"
                context["inspected"]["relationships"] = db.execute("SELECT count(*) FROM graph_relationships").fetchone()[0]
                for row in db.execute("SELECT relationship_uid, count(*) FROM graph_relationships GROUP BY relationship_uid "
                                      "HAVING count(*)>1 ORDER BY relationship_uid"):
                    issues.add("DUPLICATE_RELATIONSHIP_IDENTITY", "relationships", severity="error",
                               relationship_uid=row[0], count=row[1])
                for row in db.execute("SELECT relationship_uid FROM graph_relationships WHERE "
                                      "status IS NULL OR status NOT IN ('active','soft_deleted') OR "
                                      "(status='active' AND deleted_at IS NOT NULL) OR "
                                      "(status='soft_deleted' AND (deleted_at IS NULL OR deleted_at='')) OR "
                                      "relationship_uid IS NULL OR relationship_uid='' OR "
                                      "typeof(relationship_uid)!='text' OR typeof(source_node_uid)!='text' OR "
                                      "typeof(target_node_uid)!='text' OR typeof(relation_type)!='text' OR "
                                      "typeof(created_at)!='text' OR trim(created_at)='' OR "
                                      "typeof(updated_at)!='text' OR trim(updated_at)='' OR "
                                      "(deleted_at IS NOT NULL AND (typeof(deleted_at)!='text' OR trim(deleted_at)='')) "
                                      "ORDER BY relationship_uid"):
                    issues.add("INVALID_RELATIONSHIP_LIFECYCLE", "relationships", severity="error", relationship_uid=row[0])
                if {"graph_nodes", "graph_relationship_types"} <= usable:
                    for row in db.execute("SELECT r.relationship_uid, s.node_id, t.node_id, rt.name, rt.symmetric, "
                                          "r.source_node_uid, r.target_node_uid FROM graph_relationships r "
                                          "LEFT JOIN graph_nodes s ON s.node_id=r.source_node_uid "
                                          "LEFT JOIN graph_nodes t ON t.node_id=r.target_node_uid "
                                          "LEFT JOIN graph_relationship_types rt ON rt.name=r.relation_type "
                                          "WHERE s.node_id IS NULL OR t.node_id IS NULL OR rt.name IS NULL OR "
                                          "(rt.symmetric=1 AND r.source_node_uid>r.target_node_uid) ORDER BY r.relationship_uid"):
                        if row[1] is None or row[2] is None:
                            issues.add("BROKEN_RELATIONSHIP_REFERENCE", "relationships", severity="error", relationship_uid=row[0])
                        if row[3] is None:
                            issues.add("INVALID_RELATIONSHIP_TYPE_REFERENCE", "relationships", severity="error", relationship_uid=row[0])
                        if row[4] == 1 and isinstance(row[5], str) and isinstance(row[6], str) and row[5] > row[6]:
                            issues.add("NONCANONICAL_SYMMETRIC_RELATIONSHIP", "relationships", severity="error", relationship_uid=row[0])
                    for row in db.execute("SELECT CASE WHEN t.symmetric=1 AND r.source_node_uid>r.target_node_uid "
                                          "THEN r.target_node_uid ELSE r.source_node_uid END AS a, r.relation_type, "
                                          "CASE WHEN t.symmetric=1 AND r.source_node_uid>r.target_node_uid "
                                          "THEN r.source_node_uid ELSE r.target_node_uid END AS b, count(*) "
                                          "FROM graph_relationships r LEFT JOIN graph_relationship_types t ON t.name=r.relation_type "
                                          "WHERE r.status='active' GROUP BY a, r.relation_type, b HAVING count(*)>1 ORDER BY a, r.relation_type, b"):
                        issues.add("DUPLICATE_ACTIVE_RELATIONSHIP", "relationships", severity="error",
                                   source_node_uid=row[0], relation_type=row[1], target_node_uid=row[2], count=row[3])
            if "graph_relationship_types" in usable:
                types = {row["name"]: dict(row) for row in db.execute("SELECT * FROM graph_relationship_types ORDER BY name")}
                context["status"]["relationship_types"] = len(types)
                for name, symmetric in BUILTIN_TYPES:
                    value = types.get(name)
                    if value is None or value["symmetric"] != int(symmetric) or value["builtin"] != 1:
                        issues.add("INVALID_BUILTIN_RELATIONSHIP_TYPE", "relationships", severity="error", relation_type=name)
                for row in types.values():
                    if (not isinstance(row["name"], str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", row["name"])
                            or row["symmetric"] not in (0, 1) or row["builtin"] not in (0, 1)):
                        issues.add("INVALID_RELATIONSHIP_TYPE", "relationships", severity="error", relation_type=row["name"])
    except (ProfileError, sqlite3.Error, OSError) as exc:
        if isinstance(exc, ProfileError) and exc.code == "graph_not_initialized":
            raise
        issues.add(getattr(exc, "code", "graph_check_failed").upper(), "sqlite", severity="error", message=str(exc))
    return context


def check_graph(root: Path, *, adapters=None, available_modules=None, limit=100):
    """Verify SQLite, Graph semantics and available authoritative module snapshots."""
    from .reconcile import inspect_modules
    with _workspace_directory(root) as (canonical, _):
        issues = Issues(limit)
        context = inspect_structure(canonical, issues)
        if context["schema_valid"] and not issues.errors:
            inspect_modules(canonical, context, issues, adapters=adapters, available_modules=available_modules)
        result = issues.report()
        if context["schema_valid"]:
            result.update(context["status"])
            result.update({"nodes": context["inspected"]["nodes"], "relationships": context["inspected"]["relationships"],
                           "modules": list(context["modules"].values())})
        result.update({"inspected": context["inspected"], "schema_version": context["schema_version"],
                       "supported_schema_version": SCHEMA_VERSION})
        return json_safe(bound_details(result, ("modules",), limit))
