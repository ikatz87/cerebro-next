"""SQLite schema and transactional Graph delivery revisions."""

SCHEMA = {
    "shopping_metadata": """CREATE TABLE shopping_metadata (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        database_id TEXT NOT NULL, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL,
        owner_uid INTEGER NOT NULL
    )""",
    "lists": """CREATE TABLE lists (
        id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL CHECK (name <> ''),
        name_key TEXT NOT NULL, type TEXT NOT NULL CHECK (type IN ('shopping', 'wishlist')),
        category TEXT, description TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        deleted_at TEXT, lifecycle_at TEXT
    )""",
    "items": """CREATE TABLE items (
        id TEXT PRIMARY KEY NOT NULL, list_id TEXT NOT NULL REFERENCES lists(id),
        name TEXT NOT NULL CHECK (name <> ''), name_key TEXT NOT NULL,
        quantity INTEGER NOT NULL CHECK (quantity > 0),
        unit TEXT, unit_key TEXT NOT NULL, category TEXT, note TEXT, brand TEXT, brand_key TEXT NOT NULL,
        target_price INTEGER CHECK (target_price >= 0), purchase_price INTEGER CHECK (purchase_price >= 0),
        currency TEXT, url TEXT, purchased_at TEXT, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, deleted_at TEXT,
        CHECK ((currency IS NULL) = (target_price IS NULL AND purchase_price IS NULL)),
        CHECK (purchase_price IS NULL OR purchased_at IS NOT NULL),
        CHECK (deleted_at IS NULL OR purchased_at IS NULL)
    )""",
    "active_list_name": "CREATE UNIQUE INDEX active_list_name ON lists(name_key) WHERE deleted_at IS NULL",
    "pending_item_identity": "CREATE UNIQUE INDEX pending_item_identity ON items(list_id, name_key, brand_key, unit_key) "
                             "WHERE deleted_at IS NULL AND purchased_at IS NULL",
    "lists_page": "CREATE INDEX lists_page ON lists(deleted_at, updated_at DESC, id)",
    "items_by_list": "CREATE INDEX items_by_list ON items(list_id, deleted_at, updated_at DESC, id)",
    "items_page": "CREATE INDEX items_page ON items(deleted_at, updated_at DESC, id)",
    "purchase_order": "CREATE INDEX purchase_order ON items(purchased_at DESC, id) WHERE purchased_at IS NOT NULL",
    "graph_outbox": """CREATE TABLE graph_outbox (
        entity_type TEXT NOT NULL CHECK (entity_type IN ('list', 'item')), entity_uid TEXT NOT NULL,
        revision TEXT NOT NULL, PRIMARY KEY (entity_type, entity_uid)
    )""",
    "list_graph_lifecycle": """CREATE TRIGGER list_graph_lifecycle AFTER UPDATE OF deleted_at ON lists
        WHEN NEW.deleted_at IS NOT OLD.deleted_at
        BEGIN
            INSERT INTO graph_outbox
            SELECT 'item', id, lower(hex(randomblob(16))) FROM items
            WHERE list_id=NEW.id AND deleted_at IS NULL
            ON CONFLICT(entity_type, entity_uid) DO UPDATE SET revision=excluded.revision;
        END""",
}

for table, kind, immutable in (
    ("lists", "list", ("id", "created_at", "type")),
    ("items", "item", ("id", "created_at", "list_id")),
):
    comparisons = " OR ".join(f"NEW.{key} IS NOT OLD.{key}" for key in immutable)
    SCHEMA[f"{table}_immutable"] = (
        f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OF {', '.join(immutable)} ON {table} "
        f"WHEN {comparisons} BEGIN SELECT RAISE(ABORT, 'Immutable Shopping fields'); END"
    )
    SCHEMA[f"{table}_no_delete"] = (
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
        "BEGIN SELECT RAISE(ABORT, 'Use Shopping soft deletion'); END"
    )
    for operation in ("insert", "update"):
        trigger = f"{table}_graph_{operation}"
        SCHEMA[trigger] = (
            f"CREATE TRIGGER {trigger} AFTER {operation.upper()} ON {table} BEGIN "
            f"INSERT INTO graph_outbox VALUES ('{kind}', NEW.id, lower(hex(randomblob(16)))) "
            "ON CONFLICT(entity_type, entity_uid) DO UPDATE SET revision=excluded.revision; END"
        )
