"""Plan and convert historical Contacts relationships under workspace Recovery."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
import sqlite3
import tarfile

from cerebro import recovery_snapshots
from cerebro.core import modules
from cerebro.core.access import require_local_owner, require_write
from cerebro.core.profiles import ProfileError, _check_file, contacts_database, require_registration
from cerebro.module_sdk import ModuleError
from cerebro.modules import contacts, contacts_relations_schema as role_schema
from cerebro.modules.contacts_transfer import MAX_SIZE, decode_json, portable_path
from cerebro.mutation import _fingerprint, before_change, current_scope, recovery_internal
from cerebro.workspace_recovery import RecoveryError


def _read_mapping(root, path):
    # The source fingerprint covers the entire workspace, including non-database files.
    if path.absolute().is_relative_to(root):
        raise ProfileError("Keep the mapping outside the workspace so it cannot change the source fingerprint.",
                           "unsafe_mapping")
    try:
        with portable_path(path) as (parent, name):
            fd = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
            try:
                info = os.fstat(fd)
                _check_file(info)
                if info.st_size > MAX_SIZE:
                    raise ValueError
                # Read only the inspected regular file, even if the directory entry changes.
                reader = os.open(f"/proc/self/fd/{fd}", os.O_RDONLY | os.O_NOATIME)
                with os.fdopen(reader, "rb") as stream:
                    data = stream.read(info.st_size + 1)
                after = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if (not os.path.samestat(info, after) or info.st_ctime_ns != after.st_ctime_ns
                        or len(data) != info.st_size):
                    raise ValueError
            finally:
                os.close(fd)
    except (OSError, ValueError, ProfileError):
        raise ProfileError("Use a private, stable mapping file you own, at most 10 MiB, without links.",
                           "unsafe_mapping") from None
    try:
        return decode_json(data.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ProfileError("Expected UTF-8 JSON with unique keys and standard values.", "invalid_mapping") from None


def _relationships(db):
    catalog = role_schema.default_vocabulary()
    candidates = []
    unresolved = []
    pair_types = defaultdict(Counter)
    for row in db.execute("SELECT id, contact_id, target_id, type FROM relations ORDER BY id"):
        pair = (row["contact_id"], row["target_id"])
        item = {"id": row["id"], "endpoints": list(pair)}
        try:
            type_id, _ = catalog.resolve(row["type"])
        except ProfileError as exc:
            if exc.code == "invalid_relation_type":
                unresolved.append({**item, "reason": "invalid_label"})
            else:
                reason = "ambiguous_type" if exc.code == "ambiguous_relation" else "unknown_type"
                unresolved.append({**item, "legacy_label": row["type"], "reason": reason})
            continue
        # Schema 9 sorted the endpoints, even for labels that suggest a direction.
        if not catalog.types[type_id]["symmetric"]:
            unresolved.append({**item, "legacy_label": row["type"], "reason": "direction_required"})
            continue
        pair_types[pair][type_id] += 1
        candidates.append((pair, type_id, item))

    # Never choose a winner when aliases collapse or two roles conflict.
    safe = []
    for pair, type_id, item in candidates:
        counts = pair_types[pair]
        item["type_id"] = type_id
        if counts[type_id] > 1:
            unresolved.append({**item, "reason": "duplicate_type"})
            continue
        try:
            catalog.check_addition(type_id, counts.keys() - {type_id})
        except ProfileError:
            unresolved.append({**item, "reason": "conflicting_types"})
        else:
            safe.append(item)
    return safe, unresolved


def _mapped_preview(plan, proposal):
    keys = {"root", "profile_id", "source_fingerprint", "new_types", "relationships"}
    if (not isinstance(proposal, dict) or set(proposal) != keys
            or not all(isinstance(proposal[key], str) for key in ("root", "profile_id", "source_fingerprint"))
            or not isinstance(proposal["new_types"], list) or not isinstance(proposal["relationships"], list)):
        raise ProfileError("Expected root, profile_id, source_fingerprint, new_types and relationships.",
                           "invalid_mapping")
    if proposal["root"] != plan["root"] or proposal["profile_id"] != plan["profile_id"]:
        raise ProfileError("The mapping belongs to a different workspace.", "mapping_workspace_mismatch")
    if proposal["source_fingerprint"] != plan["fingerprint"]:
        raise ProfileError("The mapping does not match the current source preview.", "stale_mapping")

    definitions = proposal["new_types"]
    if any(not isinstance(item, dict) or set(item) != {"type_id", "name", "inverse"} for item in definitions):
        raise ProfileError("Each proposed type requires type_id, name and inverse.", "invalid_mapping")
    try:
        catalog = role_schema.default_vocabulary(definitions)
    except ProfileError:
        raise ProfileError("Invalid or conflicting relationship type, name, inverse or alias.", "invalid_mapping") from None

    mapped = _resolve_relationships(plan, proposal["relationships"], catalog)
    if {item["type_id"] for item in definitions} - {item["type_id"] for item in mapped}:
        raise ProfileError("Declare only new types used in the mapping.", "invalid_mapping")

    # Bind the effects to the original source digest, excluding the result digest itself.
    plan["source_fingerprint"] = plan.pop("fingerprint")
    plan.pop("owner_decision", None)
    plan.update(new_types=definitions, mapped=mapped, unresolved=[], unresolved_count=0,
                complete=True, local_owner_confirmation_required=True)
    plan["fingerprint"] = sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan


def _resolve_relationships(plan, relationships, catalog):
    remaining = {item["id"]: item["endpoints"] for item in plan["unresolved"]}
    edges = set()
    pair_types = defaultdict(set)
    for item in plan["safe"]:
        pair = tuple(item["endpoints"])
        edges.add((*pair, item["type_id"]))
        pair_types[pair].add(item["type_id"])

    mapped = []
    for item in relationships:
        if not isinstance(item, dict) or set(item) != {"id", "type_id", "source_id", "target_id"}:
            raise ProfileError("Each mapping requires id, type_id, source_id and target_id.", "invalid_mapping")
        try:
            for key in ("id", "source_id", "target_id"):
                contacts._identifier(item[key])
        except ProfileError:
            raise ProfileError("Relationship and contact IDs must be positive integers.", "invalid_mapping") from None
        source, target, kind = item["source_id"], item["target_id"], item["type_id"]
        endpoints = remaining.pop(item["id"], None)
        if endpoints != sorted((source, target)):
            raise ProfileError("Map each unresolved ID once with its original endpoints.", "invalid_mapping")
        if not isinstance(kind, str) or kind not in catalog.types:
            raise ProfileError("Choose an existing or explicitly proposed canonical type ID.", "invalid_mapping")
        # Only symmetric roles use canonical endpoint order. Directed roles retain the owner's order.
        edge = catalog.edge(source, target, kind)
        if edge in edges:
            raise ProfileError("The mapping would merge distinct relationships.", "invalid_mapping")
        current = pair_types[tuple(endpoints)]
        try:
            catalog.check_addition(kind, current)
        except ProfileError:
            raise ProfileError("The mapping contains incompatible relationship types.", "invalid_mapping") from None
        edges.add(edge)
        current.add(kind)
        mapped.append({**item, "source_id": edge[0], "target_id": edge[1]})

    if remaining:
        raise ProfileError("Provide a decision for every unresolved relationship.", "incomplete_mapping")
    return mapped


def _evidence(root):
    try:
        return _fingerprint(root)
    except RecoveryError as exc:
        raise ProfileError("Cannot verify the workspace contents.", "unsafe_path") from exc


def _plan(db, root, mapping, *, evidence=None):
    contacts.require_user_contacts(root)
    profile = require_registration(root)
    version = db.execute("SELECT schema_version FROM profile").fetchone()
    if not version or version[0] not in (9, 10) or contacts.SCHEMA_VERSION != 10:
        raise ProfileError("Only Contacts schema 9 to 10 is supported.", "unsupported_schema")
    if version[0] == contacts.SCHEMA_VERSION:
        contacts._current_profile(db, root)
        return {
            "root": str(root), "profile_id": profile["profile_id"], "module": "contacts",
            "source_schema": version[0], "target_schema": contacts.SCHEMA_VERSION, "changed": False,
        }
    contacts._validate_profile(db, root, contacts.SCHEMA_V9, 9)
    contacts._validate_entity_ids(db)
    if mapping is not None:
        proposal = _read_mapping(root, mapping)
    safe, unresolved = _relationships(db)
    plan = {
        "root": str(root), "profile_id": profile["profile_id"], "module": "contacts",
        "source_schema": 9, "target_schema": contacts.SCHEMA_VERSION,
        "safe_count": len(safe), "unresolved_count": len(unresolved), "complete": not unresolved,
        "safe": safe, "unresolved": unresolved,
    }
    if unresolved:
        plan["owner_decision"] = (
            "Choose a compatible type for each unresolved relationship and specify direction when required."
        )
    if evidence is None:
        evidence = _evidence(root)
    plan["fingerprint"] = sha256(json.dumps([evidence, plan], sort_keys=True).encode()).hexdigest()
    return _mapped_preview(plan, proposal) if mapping is not None else plan


def preview_migration(root, *, mapping=None):
    """Bind the plan to the registered workspace and its locked source snapshot."""
    require_local_owner()
    with contacts_database(root, readonly=True) as (db, canonical, _):
        db.execute("BEGIN")
        return _plan(db, canonical, mapping)


def _protect_source(scope):
    """Publish and verify this exact source even if an older baseline exists."""
    if not scope.automatic_backup or scope.initial is None:
        raise ProfileError("Migration requires automatic Recovery and a verifiable workspace.", "backup_required")
    if scope.catalog.pending() is not None:
        raise ProfileError("Re-establish pending Recovery protection before migration. Do not replay prior changes.",
                           "recovery_pending", details={"domain_changes_may_be_committed": True})
    try:
        with recovery_internal():
            backup = recovery_snapshots._snapshot_locked(
                scope.root, storage=scope.storage, catalog=scope.catalog, include_pending=False,
            )
            with modules._child(scope.catalog._fd, "generations") as history:
                verified = recovery_snapshots._bound_generation(history, scope.catalog, backup["generation_id"])
        if (backup["workspace_id"] != scope.identity or verified["manifest"]["workspace_path"] != str(scope.root)
                or verified["manifest"]["archive_sha256"] != backup["archive_sha256"]
                or verified["state"]["databases"]["contacts"]["schema_version"] != 9):
            raise ProfileError("Recovery did not verify the Contacts schema 9 source.", "backup_required")
    except ProfileError:
        raise
    except (OSError, RecoveryError, ModuleError, sqlite3.Error, tarfile.TarError,
            KeyError, TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise ProfileError("Cannot verify the source backup. Inspect Recovery before migration.",
                           "backup_required") from exc
    return backup


def _convert_relationships(db, root, plan):
    rows = [(item["id"], *item["endpoints"], item["type_id"]) for item in plan["safe"]]
    rows.extend((item["id"], item["source_id"], item["target_id"], item["type_id"]) for item in plan["mapped"])
    rows.sort()
    original = db.execute("SELECT id, contact_id, target_id FROM relations ORDER BY id").fetchall()
    if [tuple(row) for row in original] != [(key, *sorted((a, b))) for key, a, b, _ in rows]:
        raise ProfileError("The plan must retain every relationship ID and endpoint pair.", "stale_mapping")

    db.execute("DROP TRIGGER relations_inserted")
    db.execute("DROP TRIGGER relations_deleted")
    db.execute("DROP INDEX relations_target")
    db.execute("ALTER TABLE relations RENAME TO relations_v9")
    # Install the touch trigger only after import to preserve contact timestamps and outbox revisions.
    for key, statement in role_schema.SCHEMA.items():
        if key != "relations_inserted":
            db.execute(statement)
    role_schema.seed(db)
    db.executemany("INSERT INTO relation_types (type_id, name, inverse) VALUES (:type_id, :name, :inverse)",
                   plan["new_types"])
    # Retain the high-water mark even when the largest historic ID has been deleted.
    db.execute("INSERT INTO sqlite_sequence(name, seq) SELECT 'relations', seq FROM sqlite_sequence "
               "WHERE name = 'relations_v9'")
    db.executemany("INSERT INTO relations (id, contact_id, target_id, type) VALUES (?, ?, ?, ?)", rows)
    stored = db.execute("SELECT id, contact_id, target_id, type FROM relations ORDER BY id").fetchall()
    if [tuple(row) for row in stored] != rows:
        raise ProfileError("Converted relationships differ from the confirmed plan.", "database_error")
    db.execute("DROP TABLE relations_v9")
    db.execute(role_schema.SCHEMA["relations_inserted"])
    db.execute("UPDATE profile SET schema_version = 10 WHERE schema_version = 9")
    contacts._current_profile(db, root)


def _convert_locked(scope, mapping, reviewed):
    """Run only inside the CLI's confirmed, outermost mutation scope."""
    require_local_owner()
    require_write()
    if (scope is None or scope is not current_scope() or scope.identity != reviewed["profile_id"]
            or mapping is None or not reviewed["complete"]
            or preview_migration(scope.root, mapping=mapping) != reviewed):
        raise ProfileError("The migration target or plan changed. Review a new preview.", "stale_mapping")
    backup = _protect_source(scope)
    before_change()
    # Finish file inspection before taking the SQLite write lock. The UUID and
    # workspace locks remain held throughout capture, conversion and publication.
    evidence = _evidence(scope.root)
    if evidence != scope.initial:
        raise ProfileError("The workspace changed during protection. Review a new preview.", "stale_mapping")
    with contacts_database(scope.root) as (db, root, _), db:
        db.execute("BEGIN IMMEDIATE")
        plan = _plan(db, root, mapping, evidence=evidence)
        if plan != reviewed:
            raise ProfileError("The migration plan changed. Review a new preview.", "stale_mapping")
        _convert_relationships(db, root, plan)
    return backup
