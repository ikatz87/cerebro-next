"""Contacts-only vocabulary and relationship intervals for newly created storage."""

from datetime import date, datetime
import re
import unicodedata

from cerebro.core.profiles import ProfileError


# ID, display name, inverse (None for symmetric roles), forward and inverse aliases.
DEFAULTS = (
    ("friend", "Friend", None, ("good friend", "good friends", "friends", "prijatelj", "prijatelji",
                                "dobar prijatelj", "dobri prijatelji", "prijateljica"), ()),
    ("acquaintance", "Acquaintance", None, ("poznanik", "poznanica"), ()),
    ("romantic_partner", "Romantic partner", None, ("romantični partner", "ljubavni partner"), ()),
    ("spouse", "Spouse", None, ("supružnik", "bračni partner"), ()),
    ("former_romantic_partner", "Former romantic partner", None, ("bivši romantični partner",), ()),
    ("parent", "Parent", "Child", ("roditelj",), ("dete",)),
    ("sibling", "Brother / sister", None, ("brother", "sister", "brat", "sestra"), ()),
    ("grandparent", "Grandfather / grandmother", "Grandchild",
     ("grandfather", "grandmother", "deda", "baka"), ("unuk", "unuka")),
    ("relative", "Relative", None, ("rođak", "rođaka"), ()),
    ("guardian", "Guardian", "Ward", ("staratelj",), ("štićenik",)),
    ("colleague", "Colleague", None, ("kolega", "koleginica"), ()),
    ("business_partner", "Business partner", None, ("poslovni partner",), ()),
    ("supervisor", "Supervisor", "Subordinate", ("nadređeni",), ("podređeni",)),
    ("mentor", "Mentor", "Mentee / student", (), ("mentee", "mentorisana osoba")),
    ("teacher", "Teacher", "Student", ("nastavnik", "učitelj"), ()),
    ("service_provider", "Service provider", "Client", ("pružalac usluge",), ("klijent",)),
    ("neighbor", "Neighbor", None, ("neighbour", "komšija", "komšinica"), ()),
    ("roommate", "Roommate", None, ("cimer", "cimerka"), ()),
    ("schoolmate", "Schoolmate", None, ("školski drug", "školska drugarica"), ()),
    ("teammate", "Teammate", None, ("saigrač", "član tima"), ()),
)
AMBIGUOUS = {
    "partner": "romantic_partner or business_partner",
    "student": "inverse:mentor or inverse:teacher",
    "učenik": "inverse:mentor or inverse:teacher",
}
# Canonical order matches exclusion pairs. Specificity is independent of editable rules.
PARTNERSHIP_TYPES = ("romantic_partner", "spouse")
DEFAULT_EXCLUSIONS = (("friend", "romantic_partner"), ("friend", "spouse"))
TYPE_ID = re.compile(r"[a-z][a-z0-9_]{0,63}")
_TOUCH = ("UPDATE contacts SET updated_at = updated_at WHERE id IN (NEW.contact_id, NEW.target_id); "
          "UPDATE relation_state SET revision = revision + 1; ")
SCHEMA = {
    "relation_types": "CREATE TABLE relation_types (type_id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, "
                      "inverse TEXT, active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)), "
                      "revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1))",
    "relation_aliases": "CREATE TABLE relation_aliases (type_id TEXT NOT NULL REFERENCES relation_types, "
                        "alias TEXT NOT NULL, inverse INTEGER NOT NULL CHECK (inverse IN (0,1)), "
                        "PRIMARY KEY (type_id,alias))",
    "relation_state": "CREATE TABLE relation_state (singleton INTEGER PRIMARY KEY CHECK (singleton=1), "
                      "revision INTEGER NOT NULL CHECK (revision >= 1), "
                      "rules_revision INTEGER NOT NULL CHECK (rules_revision BETWEEN 1 AND revision))",
    "relation_exclusions": "CREATE TABLE relation_exclusions (first_type TEXT NOT NULL REFERENCES relation_types, "
                           "second_type TEXT NOT NULL REFERENCES relation_types, CHECK (first_type < second_type), "
                           "PRIMARY KEY (first_type,second_type))",
    "relation_proposals": "CREATE TABLE relation_proposals (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                          "first_type TEXT NOT NULL REFERENCES relation_types, "
                          "second_type TEXT NOT NULL REFERENCES relation_types, "
                          "allow INTEGER NOT NULL CHECK (allow IN (0,1)), "
                          "activated INTEGER NOT NULL DEFAULT 0 CHECK (activated IN (0,1)), "
                          "CHECK (first_type < second_type))",
    "relations": "CREATE TABLE relations (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                 "contact_id INTEGER NOT NULL REFERENCES contacts(id), "
                 "target_id INTEGER NOT NULL REFERENCES contacts(id), type TEXT NOT NULL REFERENCES relation_types, "
                 "recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), event_date TEXT, "
                 "ended_at TEXT, end_event_date TEXT, replacement_id INTEGER REFERENCES relations(id), "
                 "CHECK (contact_id <> target_id), "
                 "CHECK (ended_at IS NOT NULL OR (end_event_date IS NULL AND replacement_id IS NULL)))",
    "relations_current": "CREATE UNIQUE INDEX relations_current ON relations (contact_id, target_id, type) "
                         "WHERE ended_at IS NULL",
    "relations_source": "CREATE INDEX relations_source ON relations (contact_id)",
    "relations_target": "CREATE INDEX relations_target ON relations (target_id)",
    "relations_inserted": f"CREATE TRIGGER relations_inserted AFTER INSERT ON relations BEGIN {_TOUCH}END",
    "relations_ended": "CREATE TRIGGER relations_ended AFTER UPDATE OF ended_at ON relations "
                       f"WHEN NEW.ended_at IS NOT OLD.ended_at BEGIN {_TOUCH}END",
    "relations_trash": "CREATE TRIGGER relations_trash AFTER UPDATE OF deleted_at ON contacts "
                       "WHEN NEW.deleted_at IS NOT OLD.deleted_at BEGIN "
                       "UPDATE relation_state SET revision = revision + 1; END",
    "relations_no_delete": "CREATE TRIGGER relations_no_delete BEFORE DELETE ON relations "
                           "BEGIN SELECT RAISE(ABORT, 'Relationship history is retained'); END",
}


def seed(db):
    db.execute("INSERT INTO relation_state VALUES (1,1,1)")
    for type_id, name, inverse, aliases, inverse_aliases in DEFAULTS:
        db.execute("INSERT INTO relation_types (type_id,name,inverse) VALUES (?,?,?)", (type_id, name, inverse))
        db.executemany("INSERT INTO relation_aliases VALUES (?,?,?)",
                       [(type_id, label, direction) for direction, labels in enumerate((aliases, inverse_aliases))
                        for label in labels])
    db.executemany("INSERT INTO relation_exclusions VALUES (?,?)", DEFAULT_EXCLUSIONS)


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", value).casefold()).split())


def label(value):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 100
            or any(unicodedata.category(ch).startswith("C") for ch in value)):
        raise ProfileError("Use 1–100 characters without control characters.", "invalid_relation_type")
    return value.strip()


def event_date(value):
    if value is not None:
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise ProfileError("Use a calendar date in YYYY-MM-DD format.", "invalid_relation") from exc
    return value


class _Vocabulary:
    """Resolve a complete namespace, including inactive identities."""

    def __init__(self, types, aliases, exclusions):
        self.types = {}
        self.tokens = {}
        for type_id, name, inverse, active, revision in types:
            if not isinstance(type_id, str) or not TYPE_ID.fullmatch(type_id):
                raise ProfileError("Use a lowercase ASCII relationship ID starting with a letter.", "invalid_relation_type")
            self.types[type_id] = {
                "type_id": type_id, "name": name, "inverse": name if inverse is None else inverse,
                "inverse_selector": type_id if inverse is None else f"inverse:{type_id}",
                "symmetric": inverse is None, "active": bool(active), "revision": revision,
                "aliases": [], "inverse_aliases": [],
            }
            self._bind(type_id, type_id, False)
            self._bind(name, type_id, False)
            if inverse is not None:
                # The built-in inverse remains displayable, never a context-free selector.
                if not (type_id == "teacher" and normalize(label(inverse)) == "student"):
                    self._bind(inverse, type_id, True)
        for type_id, alias, inverse in aliases:
            self._bind(alias, type_id, bool(inverse))
            self.types[type_id]["inverse_aliases" if inverse else "aliases"].append(alias)
        self.exclusions = {tuple(row) for row in exclusions}

    def _bind(self, value, type_id, inverse):
        key = normalize(label(value))
        if (value != value.strip() or key in AMBIGUOUS or key.startswith(("inverse:", "forward:", "symmetric:"))
                or (inverse and self.types[type_id]["symmetric"])
                or self.tokens.setdefault(key, (type_id, inverse)) != (type_id, inverse)):
            raise ProfileError("Relationship name is reserved or conflicts with another type or direction.",
                               "invalid_relation_type")

    def resolve(self, value):
        key = normalize(label(value))
        if key in AMBIGUOUS:
            raise ProfileError(f"Ambiguous relationship. Choose {AMBIGUOUS[key]}.", "ambiguous_relation")
        if key in self.tokens:
            return self.tokens[key]
        # Qualified portable IDs cannot accidentally match a different type's alias.
        direction, _, type_id = key.partition(":")
        if direction in ("inverse", "forward", "symmetric") and type_id in self.types:
            if self.types[type_id]["symmetric"] == (direction == "symmetric"):
                return type_id, direction == "inverse"
        raise ProfileError("Unknown relationship type or direction. Inspect contacts relations types.",
                           "invalid_relation")

    def edge(self, source, target, value):
        type_id, inverse = self.resolve(value)
        if inverse or (self.types[type_id]["symmetric"] and source > target):
            source, target = target, source
        return source, target, type_id

    def check_addition(self, type_id, current_types):
        if not self.types[type_id]["active"]:
            raise ProfileError("Retired relationship types cannot be added.", "invalid_relation")
        for other in current_types:
            pair = tuple(sorted((type_id, other)))
            if pair == PARTNERSHIP_TYPES:
                raise ProfileError("A pair cannot have both spouse and romantic_partner. "
                                   "Use explicit replacement to change the partnership type.", "invalid_relation")
            if pair in self.exclusions:
                raise ProfileError("Conflicting relationship. Inspect the pair and explicitly replace or end a role.",
                                   "invalid_relation")


class Vocabulary(_Vocabulary):
    """Read the vocabulary from one transaction."""

    def __init__(self, db):
        # Exhaust each query before validation can retain a live cursor in an exception traceback.
        super().__init__(
            db.execute("SELECT type_id,name,inverse,active,revision FROM relation_types ORDER BY type_id").fetchall(),
            db.execute("SELECT type_id,alias,inverse FROM relation_aliases ORDER BY alias").fetchall(),
            db.execute("SELECT first_type,second_type FROM relation_exclusions").fetchall(),
        )


def default_vocabulary(new_types=()):
    """Validate the seed vocabulary and proposed definitions entirely in memory."""
    types = [(key, name, inverse, True, 1) for key, name, inverse, *_ in DEFAULTS]
    seen = {key for key, *_ in DEFAULTS}
    for definition in new_types:
        key = definition["type_id"]
        if not isinstance(key, str) or key in seen:
            raise ProfileError("Expected a distinct new relationship type ID.", "invalid_relation_type")
        seen.add(key)
        types.append((key, definition["name"], definition["inverse"], True, 1))
    aliases = ((key, alias, direction) for key, _, _, forward, reverse in DEFAULTS
               for direction, labels in enumerate((forward, reverse)) for alias in labels)
    return _Vocabulary(types, aliases, DEFAULT_EXCLUSIONS)


def validate(db):
    """Check semantic invariants on both live and Recovery snapshots, without repair."""
    try:
        catalog = Vocabulary(db)
        if not db.execute("SELECT 1 FROM relation_state WHERE singleton=1").fetchone():
            raise ValueError
        for type_id, _, inverse, *_ in DEFAULTS:
            if catalog.types[type_id]["symmetric"] != (inverse is None):
                raise ValueError
        for row in db.execute("SELECT * FROM relations"):
            if catalog.types[row["type"]]["symmetric"] and row["contact_id"] > row["target_id"]:
                raise ValueError
            for field in ("event_date", "end_event_date"):
                event_date(row[field])
            for field in ("recorded_at", "ended_at"):
                value = row[field]
                if value is not None and (not value.endswith("Z") or datetime.fromisoformat(value).tzinfo is None):
                    raise ValueError
        if db.execute(
            "SELECT 1 FROM relations a JOIN relations b ON b.id=a.replacement_id WHERE a.id=b.id OR "
            "NOT ((a.contact_id=b.contact_id AND a.target_id=b.target_id) OR "
            "(a.contact_id=b.target_id AND a.target_id=b.contact_id)) LIMIT 1"
        ).fetchone() or db.execute(
            "WITH incompatible(first_type,second_type) AS ("
            "SELECT first_type,second_type FROM relation_exclusions UNION ALL SELECT ?,?) "
            "SELECT 1 FROM relations a JOIN incompatible x ON x.first_type=a.type "
            "JOIN relations b ON b.type=x.second_type AND ((a.contact_id=b.contact_id AND a.target_id=b.target_id) "
            "OR (a.contact_id=b.target_id AND a.target_id=b.contact_id)) "
            "WHERE a.ended_at IS NULL AND b.ended_at IS NULL LIMIT 1", PARTNERSHIP_TYPES
        ).fetchone():
            raise ValueError
    except (ProfileError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ProfileError("Contacts relationship data failed validation.", "database_error") from exc
