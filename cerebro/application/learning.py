"""Native Learning operations backed by workspace-local domain services."""

from cerebro.module_sdk import ModuleError
from cerebro.modules.learning import areas, classification, concepts, evidence, progress, queries, sessions
from cerebro.modules.learning.migrations import EVIDENCE_TYPES, PROGRESS_ACTORS, PROGRESS_STATUSES
from cerebro.modules.learning.validation import SQLITE_MAX_INTEGER

from .references import entity_references
from .operations import Effect, Operation, OperationRegistry, Parameter


def _text(description, maximum, *, required_text=False):
    return Parameter("string", description, min_length=1 if required_text else None, max_length=maximum)


def _uuid(label):
    return Parameter("string", f"Canonical {label} UUID from Learning.", min_length=36, max_length=36)


def _choice(description, choices):
    return Parameter("string", description, choices=choices)


def _integer(description, minimum, maximum=SQLITE_MAX_INTEGER):
    return Parameter("integer", description, minimum=minimum, maximum=maximum)


_CONCEPT_ID = {"concept_id": _uuid("concept")}
_AREA_ID = {"area_id": _uuid("Knowledge Area")}
_SESSION_ID = {"session_id": _uuid("session")}
_EVIDENCE_ID = {"evidence_id": _uuid("evidence")}
_PARENT = Parameter("string", "Canonical parent area UUID. Null means root.", nullable=True,
                    min_length=36, max_length=36)
_VERSION = _integer("Current record version. Required when moving to Trash.", 1)
_PAGE = {"limit": _integer("Page size. Defaults to 50.", 1, 200),
         "offset": _integer("Page offset. Defaults to 0.", 0)}
_LIFECYCLE = {
    "deleted": Parameter("boolean", "True moves the record to Trash. False restores it."),
    "confirmed": Parameter("boolean", "Set to true only after confirming this move to Trash."),
}
_INCLUDE_DELETED = Parameter("boolean", "Include retained records in Trash.")
_NAME = _text("Display name.", 200, required_text=True)
_DESCRIPTION = _text("Description. Send an empty string to clear it on update.", 4000)
_NAMESPACE = _text("Namespace, such as default. Use lowercase letters, digits, hyphens or underscores.",
                   64, required_text=True)
_CONCEPT_FIELDS = {
    "name": _NAME, "namespace": _NAMESPACE, "description": _DESCRIPTION,
    "source_kind": _choice("Declared origin.", PROGRESS_ACTORS),
    "source_ref": _text("Opaque source reference. Empty text clears it on update.", 1024),
}
_AREA_FIELDS = {"name": _NAME, "description": _DESCRIPTION}
_STATUS = _choice("Declared progress status.", PROGRESS_STATUSES)
_ACTOR = {
    "actor_kind": _choice("Declared actor kind.", PROGRESS_ACTORS),
    "actor_ref": _text("Opaque, unauthenticated actor reference.", 1024),
}
_SESSION_FIELDS = {
    "title": _text("Session title.", 200, required_text=True),
    "activity_at": _text("ISO activity timestamp with an explicit timezone.", 32, required_text=True),
    "duration_minutes": Parameter("integer", "Duration in minutes. Null clears it.",
                                  nullable=True, minimum=1, maximum=SQLITE_MAX_INTEGER),
    "description": _DESCRIPTION,
    "notes": _text("Session notes. Empty text clears them.", 4000),
}
_EVIDENCE_FIELDS = {
    "title": _text("Evidence title.", 200, required_text=True),
    "evidence_type": _choice("Type of evidence.", EVIDENCE_TYPES),
    "occurred_at": _text("ISO occurrence timestamp with an explicit timezone.", 32, required_text=True),
    "result": _text("Observed result. Empty text clears it.", 1000),
    "description": _DESCRIPTION,
    "artifact_ref": _text("Opaque artifact reference. Empty text clears it.", 2048),
}
_LINK_TYPES = {
    "area": classification.list_area_concepts,
    "session": sessions.list_session_concepts,
    "evidence": evidence.list_concepts,
}
_LINK = {
    "related_type": _choice("Type of the related record.", tuple(_LINK_TYPES)),
    "related_id": _uuid("area, session, or evidence"),
}


def _search_concepts(root, query="", *, area_id=None, **fields):
    return queries.search_concepts(root, query, area=area_id, **fields)


def _update_concept(root, concept_id, **fields):
    return concepts.change_concept(root, concept_id, operation="update", **fields)


def _check_trash_confirmation(deleted, confirmed):
    if deleted and not confirmed:
        raise ModuleError("Confirm moving this record to Trash.", "confirmation_required")


def _set_concept_deleted(root, concept_id, *, deleted, confirmed=False, expected_version=None, name=None):
    _check_trash_confirmation(deleted, confirmed)
    if deleted and (expected_version is None or name is not None):
        raise ModuleError("Supply the current version and omit name when moving to Trash.", "invalid_arguments")
    return concepts.change_concept(root, concept_id, operation="delete" if deleted else "restore",
                                   expected_version=expected_version, name=name)


def _set_area_deleted(root, area_id, *, deleted, confirmed=False, expected_version=None, **restore_fields):
    _check_trash_confirmation(deleted, confirmed)
    if deleted:
        if expected_version is None or restore_fields:
            raise ModuleError("Supply only the current version when moving an area to Trash.", "invalid_arguments")
        return areas.delete_area(root, area_id, expected_version=expected_version)
    if expected_version is not None:
        raise ModuleError("Omit expected_version when restoring an area.", "invalid_arguments")
    return areas.restore_area(root, area_id, **restore_fields)


def _set_session_deleted(root, session_id, *, deleted, confirmed=False):
    _check_trash_confirmation(deleted, confirmed)
    return sessions.set_session_deleted(root, session_id, deleted=deleted)


def _set_evidence_deleted(root, evidence_id, *, deleted, confirmed=False):
    _check_trash_confirmation(deleted, confirmed)
    return evidence.set_deleted(root, evidence_id, deleted=deleted)


def _update_evidence(root, evidence_id, **fields):
    # The domain uses an empty string as its explicit detach marker.
    if "session_id" in fields and fields["session_id"] is None:
        fields["session_id"] = ""
    return evidence.update_evidence(root, evidence_id, **fields)


def _linked_concepts(root, related_type, related_id, **page):
    return _LINK_TYPES[related_type](root, related_id, **page)


def _set_membership(root, concept_id, related_type, related_id, *, add):
    if related_type == "area":
        change = classification.add_area if add else classification.remove_area
        return change(root, concept_id, related_id)
    change = sessions.change_membership if related_type == "session" else evidence.change_membership
    return change(root, related_id, concept_id, add=add)


def register_learning(registry: OperationRegistry):
    """Publish bounded Learning queries and exact-identity mutations."""
    def add(name, description, effect, handler, parameters, required=(), *, min_properties=0):
        if name in {"concept_create", "concept_get", "concept_list", "concept_search",
                    "concept_update", "concept_set_deleted", "concept_verify", "linked_concepts"}:
            handler = entity_references(handler, "learning", "concept")
        elif name == "concept_context":
            handler = entity_references(handler, "learning", "concept", paths=(("concept",),))
        registry.register(Operation(f"cerebro_learning_{name}", description, "learning", effect,
                                    handler, parameters, required, min_properties))

    read, write = Effect.READ, Effect.WRITE

    add("area_create", "Create a Knowledge Area, optionally under an existing parent.", write, areas.create_area,
        {**_AREA_FIELDS, "parent_id": _PARENT}, ("name",))
    add("area_get", "Read one Knowledge Area by UUID, including retained records.", read, areas.show_area,
        _AREA_ID, ("area_id",))
    add("area_list", "List root Knowledge Areas or direct children of one parent.", read, areas.list_areas,
        {"parent_id": _PARENT, "include_deleted": _INCLUDE_DELETED, **_PAGE})
    add("area_update", "Update a Knowledge Area name or description.", write, areas.update_area,
        {**_AREA_ID, **_AREA_FIELDS}, ("area_id",), min_properties=2)
    add("area_move", "Move a Knowledge Area to a different parent. Null moves it to the root.", write, areas.move_area,
        {**_AREA_ID, "parent_id": _PARENT}, ("area_id", "parent_id"))
    add("area_set_deleted", "Move a confirmed Knowledge Area to Trash or restore it with its original UUID.", write,
        _set_area_deleted, {**_AREA_ID, **_LIFECYCLE, "expected_version": _VERSION,
                            "name": _text("Replacement name on restore only.", 200, required_text=True),
                            "parent_id": _PARENT},
        ("area_id", "deleted"))

    add("concept_create", "Create a concept and register its Graph identity.", write, concepts.create_concept,
        {**_CONCEPT_FIELDS, "request_id": _text("Optional request UUID. Reuse only with an identical create payload.", 36, required_text=True)}, ("name",))
    add("concept_get", "Read one concept and its current verification by UUID.", read, concepts.show_concept,
        _CONCEPT_ID, ("concept_id",))
    add("concept_list", "List concepts in stable order, optionally by namespace or including Trash.", read,
        concepts.list_concepts, {"namespace": _NAMESPACE, "include_deleted": _INCLUDE_DELETED, **_PAGE})
    add("concept_search", "Search active concepts by text, area, or declared status. Returns ranked matches.", read,
        _search_concepts, {"query": _text("Text in concept names or descriptions.", 4000), **_AREA_ID,
                           "status": _STATUS, **_PAGE})
    add("concept_context", "Summarize a concept with its progress and related areas, sessions and evidence.", read,
        queries.concept_context, {
            **_CONCEPT_ID,
            **{f"{kind}_limit": _integer(f"{kind.capitalize()} page size. Defaults to {default}.",
                                        1, queries.CONTEXT_MAX_LIMIT)
               for kind, default in (("areas", queries.AREAS_DEFAULT_LIMIT),
                                     ("sessions", queries.ACTIVITY_DEFAULT_LIMIT),
                                     ("evidence", queries.ACTIVITY_DEFAULT_LIMIT))},
            **{f"{kind}_offset": _integer(f"{kind.capitalize()} page offset. Defaults to 0.", 0)
               for kind in ("areas", "sessions", "evidence")},
        }, ("concept_id",))
    add("concept_update", "Update concept content or provenance while preserving its identity.", write,
        _update_concept, {**_CONCEPT_ID, **_CONCEPT_FIELDS}, ("concept_id",), min_properties=2)
    add("concept_set_deleted", "Move a confirmed concept to Trash or restore it with its original Graph identity.", write,
        _set_concept_deleted, {**_CONCEPT_ID, **_LIFECYCLE, "expected_version": _VERSION,
                               "name": _text("Replacement name on restore only.", 200, required_text=True)},
        ("concept_id", "deleted"))
    add("concept_verify", "Record declared verification of one exact concept content revision.", write,
        concepts.verify_concept, {**_CONCEPT_ID, "expected_revision": _integer("Reviewed content revision.", 1),
                                  "verifier": _text("Declared, unauthenticated verifier.", 200, required_text=True),
                                  "note": _text("Optional verification note.", 4000)},
        ("concept_id", "expected_revision", "verifier"))
    add("verification_history", "List a concept's declared verification events, newest first.", read,
        concepts.verification_history, {**_CONCEPT_ID, **_PAGE}, ("concept_id",))

    add("progress_get", "Read a concept's current declared progress.", read, progress.show_progress,
        _CONCEPT_ID, ("concept_id",))
    add("progress_set", "Set a concept's declared progress and record any change in history.", write,
        progress.set_progress, {**_CONCEPT_ID, "status": _STATUS, **_ACTOR,
                                "reason": _text("Reason for the declared change.", 4000)}, ("concept_id", "status"))
    add("progress_history", "List a concept's progress events, newest first.", read, progress.progress_history,
        {**_CONCEPT_ID, "limit": _PAGE["limit"], "before_sequence": _integer("Exclusive sequence cursor.", 1)},
        ("concept_id",))

    add("session_create", "Record a completed Learning session.", write, sessions.create_session,
        {**_SESSION_FIELDS, **_ACTOR}, ("title", "activity_at"))
    add("session_get", "Read a session and its first page of linked concept IDs.", read, sessions.show_session,
        _SESSION_ID, ("session_id",))
    add("session_list", "List active sessions, optionally linked to one concept, newest first.", read,
        sessions.list_sessions, {**_CONCEPT_ID, **_PAGE})
    add("session_update", "Update a Learning session by UUID.", write, sessions.update_session,
        {**_SESSION_ID, **_SESSION_FIELDS}, ("session_id",), min_properties=2)
    add("session_set_deleted", "Move a confirmed session to Trash or restore it with its existing links.", write,
        _set_session_deleted, {**_SESSION_ID, **_LIFECYCLE}, ("session_id", "deleted"))

    add("evidence_create", "Record learning evidence, optionally linked to an existing session.", write,
        evidence.create_evidence, {**_EVIDENCE_FIELDS, **_SESSION_ID, **_ACTOR},
        ("title", "evidence_type", "occurred_at"))
    add("evidence_get", "Read one evidence record by UUID.", read, evidence.show_evidence,
        _EVIDENCE_ID, ("evidence_id",))
    add("evidence_list", "List active evidence, optionally filtered by concept or session.", read,
        evidence.list_evidence, {**_CONCEPT_ID, **_SESSION_ID, **_PAGE})
    add("evidence_update", "Update evidence or change its session link by UUID.", write,
        _update_evidence, {**_EVIDENCE_ID, **_EVIDENCE_FIELDS,
                           "session_id": Parameter("string", "Canonical session UUID. Null removes the link.",
                                                   nullable=True, min_length=36, max_length=36)}, ("evidence_id",),
        min_properties=2)
    add("evidence_set_deleted", "Move confirmed evidence to Trash or restore it with its existing links.", write,
        _set_evidence_deleted, {**_EVIDENCE_ID, **_LIFECYCLE}, ("evidence_id", "deleted"))

    add("linked_concepts", "List active concepts directly linked to one area, session or evidence record.", read,
        _linked_concepts, {**_LINK, **_PAGE}, ("related_type", "related_id"))
    add("set_membership", "Add or remove a concept link to an existing area, session or evidence record.", write,
        _set_membership, {**_CONCEPT_ID, **_LINK, "add": Parameter("boolean", "True adds the link. False removes it.")},
        ("concept_id", "related_type", "related_id", "add"))
