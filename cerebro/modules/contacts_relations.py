"""Workspace-scoped Contacts roles, protected changes and explicit history."""

from contextlib import contextmanager
from datetime import UTC, datetime

from cerebro.core.profiles import ProfileError
from cerebro.modules import contacts as c
from cerebro.modules.contacts_relations_schema import (
    AMBIGUOUS, PARTNERSHIP_TYPES, TYPE_ID, Vocabulary, event_date as check_date, label, normalize,
)
from cerebro.mutation import protect


@contextmanager
def _write(root, *, records=False):
    with c._database(root, sync_graph=records, migrate=False) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def _state(db):
    return dict(db.execute("SELECT revision,rules_revision FROM relation_state").fetchone())


def vocabulary(root):
    with c._read_database(root) as db:
        return {**_state(db), "types": list(Vocabulary(db).types.values()),
                "ambiguous_inputs": dict(AMBIGUOUS),
                "exclusions": [dict(row) for row in db.execute("SELECT * FROM relation_exclusions ORDER BY 1,2")]}


def _definition(db, type_id):
    catalog = Vocabulary(db)
    if not isinstance(type_id, str) or type_id not in catalog.types:
        raise ProfileError("Select a registered relationship type ID.", "invalid_relation_type")
    return catalog.types[type_id]


def _edited(db, type_id, *, created=False):
    # Rebuild the namespace before commit. A collision rolls back the entire edit.
    if not created:
        db.execute("UPDATE relation_types SET revision=revision+1 WHERE type_id=?", (type_id,))
    db.execute("UPDATE relation_state SET revision=revision+1")
    return _definition(db, type_id)


@protect
def register_type(root, type_id, name, inverse=None):
    with _write(root) as db:
        if not isinstance(type_id, str) or not TYPE_ID.fullmatch(type_id) or type_id in Vocabulary(db).types:
            raise ProfileError("Use a new type ID matching [a-z][a-z0-9_]{0,63}.", "invalid_relation_type")
        db.execute("INSERT INTO relation_types (type_id,name,inverse) VALUES (?,?,?)",
                   (type_id, label(name), label(inverse) if inverse is not None else None))
        return _edited(db, type_id, created=True)


@protect
def rename_type(root, type_id, name, inverse=None):
    with _write(root) as db:
        current = _definition(db, type_id)
        if current["symmetric"] and inverse is not None:
            raise ProfileError("Renaming cannot change symmetry.", "invalid_relation_type")
        name = label(name)
        previous = None if current["symmetric"] else current["inverse"]
        inverse = previous if inverse is None else label(inverse)
        if (name, inverse) == (current["name"], previous):
            return current
        db.execute("UPDATE relation_types SET name=?,inverse=? WHERE type_id=?", (name, inverse, type_id))
        return _edited(db, type_id)


@protect
def add_alias(root, type_id, alias, inverse=False):
    with _write(root) as db:
        current = _definition(db, type_id)
        if type(inverse) is not bool or (inverse and current["symmetric"]):
            raise ProfileError("Select a valid alias direction.", "invalid_relation_type")
        alias = label(alias)
        key = normalize(alias)
        aliases = current["inverse_aliases" if inverse else "aliases"]
        if any(normalize(item) == key for item in aliases):
            return current
        if any(normalize(item) == key for item in current["aliases" if inverse else "inverse_aliases"]):
            raise ProfileError("Alias already identifies the opposite direction.", "invalid_relation_type")
        db.execute("INSERT INTO relation_aliases VALUES (?,?,?)", (type_id, alias, inverse))
        return _edited(db, type_id)


@protect
def retire_type(root, type_id):
    with _write(root) as db:
        current = _definition(db, type_id)
        if not current["active"]:
            return current
        db.execute("UPDATE relation_types SET active=0 WHERE type_id=?", (type_id,))
        return _edited(db, type_id)


def _endpoints(db, contact_id, target_id=None, *, include_deleted=False):
    c._row(db, c._identifier(contact_id), include_deleted=include_deleted)
    if target_id is not None:
        c._identifier(target_id)
        if contact_id == target_id:
            raise ProfileError("A contact cannot relate to itself.", "invalid_relation")
        c._row(db, target_id, include_deleted=include_deleted)


def _edge(row):
    return row["contact_id"], row["target_id"], row["type"]


def _token(edge, contact_id, symmetric):
    source, target, kind = edge
    inverse = not symmetric and source != contact_id
    return {"target_id": target if contact_id == source else source,
            "type": f"inverse:{kind}" if inverse else kind}


def _rows(db, contact_id, target_id=None, *, history=False):
    sql = ("SELECT r.*, t.name, t.inverse FROM relations r JOIN relation_types t ON t.type_id=r.type "
           "WHERE (r.contact_id=? OR r.target_id=?)")
    args = [contact_id, contact_id]
    if target_id is not None:
        sql += " AND (r.contact_id=? OR r.target_id=?)"
        args.extend([target_id, target_id])
    if not history:
        sql += " AND r.ended_at IS NULL"
    return db.execute(sql + " ORDER BY r.id", args)


def _view(row, contact_id):
    symmetric = row["inverse"] is None
    inverse = not symmetric and contact_id != row["contact_id"]
    return {"id": row["id"], "contact_id": contact_id, "type_id": row["type"],
            **_token(_edge(row), contact_id, symmetric),
            "direction": "symmetric" if symmetric else "inverse" if inverse else "forward",
            "display_name": row["inverse"] if inverse else row["name"],
            "active": row["ended_at"] is None,
            **{field: row[field] for field in ("recorded_at", "event_date", "ended_at", "end_event_date")}}


def current(db, contact_id):
    """The compact, round-trippable relation format also used by bulk update."""
    return [_token(_edge(row), contact_id, row["inverse"] is None) for row in _rows(db, contact_id)]


def relationships(root, contact_id, target_id=None, history=False):
    if type(history) is not bool:
        raise ProfileError("History must be selected explicitly.", "invalid_relation")
    with c._read_database(root) as db:
        _endpoints(db, contact_id, target_id, include_deleted=True)
        return {"contact_id": contact_id, "relationships": [
            _view(row, contact_id) for row in _rows(db, contact_id, target_id, history=history)
        ]}


def canonical_relations(root, contact_id, items):
    with c._read_database(root) as db:
        _endpoints(db, contact_id)
        catalog = Vocabulary(db)
        result = []
        for item in items:
            edge = catalog.edge(contact_id, item["target_id"], item["type"])
            result.append(_token(edge, contact_id, catalog.types[edge[2]]["symmetric"]))
        return result


def search_types(db, value):
    kind, inverse = Vocabulary(db).resolve(value)
    if kind == "romantic_partner":
        return set(PARTNERSHIP_TYPES)
    return {f"inverse:{kind}" if inverse else kind}


def _now():
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _finish(db, row_id, at, event_date):
    db.execute("UPDATE relations SET ended_at=?,end_event_date=? WHERE id=? AND ended_at IS NULL",
               (at, event_date, row_id))


def _start(db, catalog, edge, at, event_date):
    source, target, kind = edge
    current_types = db.execute(
        "SELECT type FROM relations WHERE ended_at IS NULL AND "
        "((contact_id=? AND target_id=?) OR (contact_id=? AND target_id=?))", (source, target, target, source)
    )
    catalog.check_addition(kind, (row[0] for row in current_types))
    return db.execute(
        "INSERT INTO relations (contact_id,target_id,type,recorded_at,event_date) VALUES (?,?,?,?,?)",
        (*edge, at, event_date),
    ).lastrowid


def check_new_contact(db, items):
    """Reject invalid links before persisting a separate request reservation."""
    catalog = Vocabulary(db)
    pairs = {}
    for item in items:
        kind, _ = catalog.resolve(item["type"])
        current_types = pairs.setdefault(item["target_id"], set())
        catalog.check_addition(kind, current_types)
        current_types.add(kind)


def set_relations(db, contact_id, items, *, catalog=None, replace=True):
    """Called inside the contact/import transaction after endpoint validation."""
    catalog = catalog or Vocabulary(db)
    wanted = dict.fromkeys(catalog.edge(contact_id, item["target_id"], item["type"]) for item in items)
    active = {_edge(row): row["id"] for row in _rows(db, contact_id)}
    at = _now()
    if replace:
        for edge in active.keys() - wanted.keys():
            _finish(db, active[edge], at, None)
    for edge in wanted:
        if edge not in active:
            _start(db, catalog, edge, at, None)


def end_pair(db, contact_id, target_id):
    _endpoints(db, contact_id, target_id, include_deleted=True)
    rows = list(_rows(db, contact_id, target_id))
    at = _now()
    for row in rows:
        _finish(db, row["id"], at, None)
    return len(rows)


def _result(db, contact_id, row_id, changed):
    row = db.execute("SELECT r.*, t.name, t.inverse FROM relations r JOIN relation_types t ON t.type_id=r.type "
                     "WHERE r.id=?", (row_id,)).fetchone()
    return {**_view(row, contact_id), "changed": changed}


@protect
def add_relation(root, contact_id, target_id, relation_type, event_date=None):
    with _write(root, records=True) as db:
        c._identifier(target_id)
        _endpoints(db, contact_id, target_id)
        check_date(event_date)
        catalog = Vocabulary(db)
        edge = catalog.edge(contact_id, target_id, relation_type)
        for row in _rows(db, contact_id, target_id):
            if _edge(row) == edge:
                return _result(db, contact_id, row["id"], False)
        return _result(db, contact_id, _start(db, catalog, edge, _now(), event_date), True)


def _transition(root, contact_id, target_id, old_type, new_type, expected_id, event_date):
    with _write(root, records=True) as db:
        c._identifier(target_id)
        _endpoints(db, contact_id, target_id, include_deleted=new_type is None)
        c._identifier(expected_id, "Expected relationship ID")
        check_date(event_date)
        catalog = Vocabulary(db)
        old = catalog.edge(contact_id, target_id, old_type)
        new = catalog.edge(contact_id, target_id, new_type) if new_type is not None else None
        active = {_edge(row): row["id"] for row in _rows(db, contact_id, target_id)}
        if active.get(old) != expected_id:
            # An exact retry must refer to the same previous interval and its
            # still-current successor. A recreated role has a different ID.
            prior = db.execute("SELECT * FROM relations WHERE id=?", (expected_id,)).fetchone()
            if (old not in active and prior and _edge(prior) == old and prior["ended_at"] is not None
                    and (event_date is None or event_date == prior["end_event_date"])
                    and ((new is None and prior["replacement_id"] is None)
                         or (new in active and prior["replacement_id"] == active[new]))):
                return _result(db, contact_id, active.get(new, expected_id), False)
            raise ProfileError("Relationship changed. Inspect the current pair again.", "relation_conflict")
        if old == new:
            return _result(db, contact_id, expected_id, False)
        at = _now()
        _finish(db, expected_id, at, event_date)
        if new is None:
            return _result(db, contact_id, expected_id, True)
        successor = active.get(new) or _start(db, catalog, new, at, event_date)
        db.execute("UPDATE relations SET replacement_id=? WHERE id=?", (successor, expected_id))
        return _result(db, contact_id, successor, True)


@protect
def replace_relation(root, contact_id, target_id, old_type, new_type, expected_id, event_date=None):
    if new_type is None:
        raise ProfileError("Choose the replacement type.", "invalid_relation")
    return _transition(root, contact_id, target_id, old_type, new_type, expected_id, event_date)


@protect
def end_relation(root, contact_id, target_id, relation_type, expected_id, event_date=None):
    return _transition(root, contact_id, target_id, relation_type, None, expected_id, event_date)


def _proposal(db, proposal_id):
    c._identifier(proposal_id, "Proposal ID")
    row = db.execute("SELECT * FROM relation_proposals WHERE id=?", (proposal_id,)).fetchone()
    if row is None:
        raise ProfileError("Unknown exclusion proposal.", "invalid_relation")
    return {"proposal_id": proposal_id, "first_type": row["first_type"], "second_type": row["second_type"],
            "allow": bool(row["allow"]), "activated": bool(row["activated"]), **_state(db)}


def _editable_pair(first_type, second_type):
    pair = tuple(sorted((first_type, second_type)))
    if pair == PARTNERSHIP_TYPES:
        raise ProfileError("Spouse and romantic partner are alternative forms of the same partnership. "
                           "This rule cannot be edited.", "invalid_relation")
    return pair


@protect
def propose_exclusion(root, first_type, second_type, allow=False):
    with _write(root) as db:
        catalog = Vocabulary(db)
        pair = _editable_pair(catalog.resolve(first_type)[0], catalog.resolve(second_type)[0])
        if pair[0] == pair[1] or type(allow) is not bool:
            raise ProfileError("Choose two distinct types and a boolean allow flag.", "invalid_relation")
        present = db.execute("SELECT 1 FROM relation_exclusions WHERE first_type=? AND second_type=?", pair).fetchone()
        if bool(present) != allow:
            raise ProfileError("The requested rule is already in effect.", "invalid_relation")
        cursor = db.execute("INSERT INTO relation_proposals (first_type,second_type,allow) VALUES (?,?,?)",
                            (*pair, allow))
        return _proposal(db, cursor.lastrowid)


def _conflicts(db, proposal):
    if proposal["allow"]:
        return []
    rows = db.execute(
        "SELECT a.contact_id, a.target_id, a.id AS first_id, b.id AS second_id FROM relations a "
        "JOIN relations b ON (a.contact_id=b.contact_id AND a.target_id=b.target_id) "
        "OR (a.contact_id=b.target_id AND a.target_id=b.contact_id) "
        "WHERE a.ended_at IS NULL AND b.ended_at IS NULL AND a.type=? AND b.type=? ORDER BY a.id,b.id",
        (proposal["first_type"], proposal["second_type"]),
    )
    return [dict(row) for row in rows]


def preview_exclusion(root, proposal_id):
    with c._read_database(root) as db:
        proposal = _proposal(db, proposal_id)
        return {**proposal, "conflicts": _conflicts(db, proposal)}


@protect
def activate_exclusion(root, proposal_id, revision):
    with _write(root) as db:
        proposal = _proposal(db, proposal_id)
        if type(revision) is not int or revision != proposal["revision"] or proposal["activated"]:
            raise ProfileError("Stale exclusion proposal. Preview the current state again.", "exclusion_conflict")
        if _conflicts(db, proposal):
            raise ProfileError("Resolve conflicts explicitly, then preview again.", "exclusion_conflict")
        pair = _editable_pair(proposal["first_type"], proposal["second_type"])
        if proposal["allow"]:
            change = db.execute("DELETE FROM relation_exclusions WHERE first_type=? AND second_type=?", pair)
        else:
            change = db.execute("INSERT OR IGNORE INTO relation_exclusions VALUES (?,?)", pair)
        if not change.rowcount:
            raise ProfileError("That rule changed. Review the active exclusions.", "exclusion_conflict")
        db.execute("UPDATE relation_proposals SET activated=1 WHERE id=?", (proposal_id,))
        db.execute("UPDATE relation_state SET revision=revision+1, rules_revision=rules_revision+1")
        return _proposal(db, proposal_id)
