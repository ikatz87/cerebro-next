# Entity Registry and Universal Module Protocol (0.4.1)

This historical document describes the 0.4.1 implementation. For the public
module integration contract, see [Graph Protocol v1](PROTOCOL_V1.md). For schema 3, optional
read-only local-ID resolution and typed connections, see
[Relationships](RELATIONSHIPS.md). Node identity and outbox semantics are unchanged.

## Ownership and identity

Every registered workspace owns one private `.cerebro/graph.sqlite3`. Modules own
all domain records in their own SQLite databases. Graph contains identity and
lifecycle metadata only, never contact fields, groups, local relations or copies
of learning data. There are no Graph edges in this version.

The stable external identity is `(module_key, entity_type, entity_uid)`. The
module supplies its existing immutable UID, never its numeric row ID. Graph
assigns a random 128-bit hexadecimal `node_uid` on first registration. Updates,
Trash, Restore, uninstall, reinstall and reconciliation retain that node identity.
UIDs belong to one workspace; neither numeric IDs nor UIDs imply a cross-workspace
link. Modules must never reuse an entity UID for an unrelated record.

The database retains Foundation column names for compatibility:

| Public protocol/JSON | SQLite column | Meaning |
| --- | --- | --- |
| node_uid | node_id | Immutable Graph identity, primary key |
| module_key | owner_module | Module registry foreign key |
| entity_type | entity_type | Module-local entity kind |
| entity_uid | entity_uid | Module-owned immutable external UID |
| status | status | active, soft_deleted, unavailable |
| created_at | created_at | Original source creation time, retained forever |
| updated_at | updated_at | Current source update time; Graph time when unavailable |
| deleted_at | deleted_at | Source soft-delete timestamp, nullable |

The identity triple has a UNIQUE constraint. `label_cache`, reserved in Foundation,
remains NULL and is unused. Schema 2 adds immutable-identity and no-delete triggers.
The Foundation migration SQL/checksum remains unchanged. Initialization and upgrades
validate exact known schemas, migration history, workspace/owner binding, DELETE
journal format and SQLite integrity. Read commands never migrate or initialize.
`graph sync` explicitly upgrades an existing Foundation Graph. Module installation
initializes or upgrades Graph. Unknown/damaged databases are rejected, never reset.

Contacts schema 8 adds `graph_outbox(entity_uid TEXT PRIMARY KEY, revision TEXT
NOT NULL)` and INSERT/UPDATE/DELETE triggers. The versioned migration validates
schema 7, creates a unique private verified `contacts-before-v8-<UUID>.sqlite3`
backup, adds the outbox and seeds every existing UID transactionally. Older
Contacts upgrades retain the existing pre-v7 backup procedure. Numeric IDs, UIDs,
timestamps, Trash, audit, groups and existing local relations are preserved.

## Lifecycle rules

- A source record without a tombstone registers/restores as `active`.
- A source record with `deleted_at` registers/changes to `soft_deleted`. Default
  active queries exclude it. Restore clears the tombstone and reuses the node.
- Uninstall changes every module node to `unavailable`, retaining identity and
  tombstones. No Graph data is purged. Missing entities in a complete successful
  source snapshot also become `unavailable`, never deleted.
- Reinstall/reconciliation derives active versus soft-deleted state from the
  preserved authoritative source, including a restored older module database.
  Merely changing module registry status does not reactivate nodes.
- If a module is disabled, incomplete or has an unsafe installation inventory, effective read status is
  `unavailable`, even if a crash left stored Graph status stale. Core registry reads
  use shared installation inventory by default; CLI holds the workspace lock
  across inventory and queries. Unknown catalog modules fail closed. A composition
  integrating another module may explicitly supply a verified availability set.
- `created_at` and all identity fields never change. `updated_at` follows the
  source timestamp when available; it is not an outbox sequence or globally
  monotonic clock. An unavailable transition uses the Graph UTC clock.

Normal queries return active entities. Inspection with `--status all` or node UID
can retrieve retained unavailable/soft-deleted identities without claiming that the
underlying domain record is accessible. Permanent deletion is outside this phase.

## Adapter contract and synchronization

`cerebro.core.graph.protocol` defines `Entity`, `EntitySession` and `ModuleAdapter`
using standard Python protocols. Graph Core imports no Contacts/Learning business
logic. `cerebro.modules.graph_adapters` is the composition layer. A module declares
its key, schema version and all entity types for which its snapshot is authoritative.
A session supplies:

1. `entities()`: a complete, consistent iterable of minimal `Entity` metadata,
   including soft-deleted records. Failure must raise, never masquerade as empty.
2. `pending()`: durable delivery keys mapped to opaque revision tokens.
3. `acknowledge(revisions)`: conditional acknowledgement of exactly these tokens.
   Its owning database transaction commits on successful session exit.

Source writes and delivery markers commit in the **same module transaction**.
Contacts uses SQL triggers to cover CRUD, imports, group/relationship changes and
UID generation regardless of the Python write path. The initial NULL UID during
insert is ignored; the existing UID-generation UPDATE queues the final identity.
Markers coalesce repeated changes per UID because synchronization reads current
source state, not a history of domain events. A fresh random revision prevents an
old acknowledgement from erasing a newer change. Failed source transactions roll
back both domain changes and markers.

`synchronize(root, adapter)` holds the existing reentrant workspace lock, validates
all entities before touching nodes, commits one idempotent Graph transaction, then
conditionally acknowledges the captured tokens in the source transaction. The
adapter also holds a SQLite source write transaction for its snapshot and ack.
There is no SQLite ATTACH, daemon or cross-database atomicity claim. Both databases
continue using DELETE journals. Cooperating CLI operations are serialized; hostile
same-UID processes remain outside the inherited filesystem boundary.

Failure outcomes:

| Interruption | Recovery |
| --- | --- |
| Before source commit | Domain write and marker both roll back |
| After source commit, before Graph commit | Marker remains; next sync replays source |
| During Graph transaction | Entire node batch rolls back; markers remain |
| After Graph commit, before source acknowledgement | Marker remains; idempotent replay reuses node UID |
| During acknowledgement commit | SQLite recovery retains or removes the delivered tokens; either result is safe |
| Outbox absent after an older backup | Full reconciliation repairs missing/stale nodes from authoritative data |

Successful normal Contacts writes automatically reconcile after their source commit.
A synchronization error reports `graph_sync_pending` and explicitly says the
Contacts write committed; use `graph sync`, rather than repeating the domain write.
No delivery token is removed on failure. Install/reinstall reconciles preserved
Contacts before returning success. Read-only Contacts operations do not initialize
Graph or drain queues. Direct SQL writes create durable markers but require explicit
sync. Reconciliation always reads a full snapshot, including when the queue is
empty; it repairs missing registrations and stale statuses without duplicate nodes.
The queue records outstanding delivery, not a second copy of domain data.

## CLI

```sh
cerebro graph -d /canonical/workspace status
cerebro graph -d /canonical/workspace check
cerebro graph -d /canonical/workspace nodes list
cerebro graph -d /canonical/workspace nodes list --module contacts --entity-type contact --status all
cerebro graph -d /canonical/workspace nodes get <node_uid>
cerebro graph -d /canonical/workspace sync
```

`status`, `check`, `nodes list` and `nodes get` are read-only. List defaults to
`--status active`; accepted filters are `active`, `soft_deleted`, `unavailable` and
`all`. Responses use `status`, `data`, `error`, `warnings`. Operational failures
exit 1, including pending synchronization and missing Graph/node. Missing modules
are skipped; unavailable registry entries are retained. `status/check` validate
Graph storage, while `sync` validates each participating source. Sync is atomic
per adapter's node batch, not across all installed modules.

## Integrating a future module

Use the shared installation authorization gate and module lifecycle. Supply a
stable immutable UID for each domain entity. Add a transactional outbox with
conditional revision acknowledgement, validate/migrate the module's own database,
and expose only identity and lifecycle through an adapter. Do not query another
module's schema. Register the adapter in the composition layer, call synchronization
after committed writes and after installation, and retain nodes on uninstall.
Multiple entity types can share one adapter; its complete snapshot must include
all declared kinds. The adapter owns the durable delivery key encoding when more
than one kind uses the same local UID.

Illustrative adapter (not a production Shopping implementation):

```python
from contextlib import contextmanager
from cerebro.core.graph.protocol import Entity
from cerebro.core.graph.registry import synchronize


class ItemSession:
    def __init__(self, db):
        self.db = db

    def entities(self):
        return [Entity("item", row["uid"], row["created_at"],
                       row["updated_at"], row["deleted_at"])
                for row in self.db.execute("SELECT * FROM items")]

    def pending(self):
        return dict(self.db.execute("SELECT delivery_key, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.db.executemany(
            "DELETE FROM graph_outbox WHERE delivery_key=? AND revision=?",
            revisions.items(),
        )


class ItemAdapter:
    module_key = "shopping"
    schema_version = 1
    entity_types = ("item",)

    @contextmanager
    def session(self, root):
        # open_validated_items_database is supplied by the owning module.
        with open_validated_items_database(root) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield ItemSession(db)


# Called by composition after a successful module write, under its lifecycle gate:
# synchronize(workspace_root, ItemAdapter())
```

Learning currently has only schema/identity infrastructure, not persistent domain
entities. It needs no fabricated adapter or UID migration. Future Learning domain
work must provide immutable UIDs, lifecycle timestamps/tombstones, transactional
markers, a complete adapter snapshot and post-commit/installation sync hooks.
Learning installs and functions without Contacts; Contacts works without Learning.

## Limits and next phase

Full snapshots and exact integrity/schema checks favor correctness and simplicity
over throughput. Each write currently scans the module; batching/incremental
optimization is deferred until measurements justify it. Listing is unpaginated.
Read-only node status represents the last successful source snapshot plus current
installation availability. Inventory does not open every module database to prove
its present readability; an independently corrupted or externally edited source
can remain active in this cached view until synchronization is attempted. Consumers
must resolve domain data through the owning module, which validates its storage.
A failed source read raises an error and never authorizes empty-snapshot cleanup.
The outbox is coalesced delivery state, not an audit log; transient states between
syncs are intentionally not materialized. Backup restore is explicit/offline; there
is no coordinated multi-database restore command, destructive cleanup or automatic
repair of damaged storage. Interrupted lifecycle reads fail closed, and explicit
sync/reinstall repairs stored availability. VM acceptance is user-run and separate
from local automated checks; consult `REAL_TEST.txt` for the exact candidate.

Graph 0.4.2 adds typed relationships referencing these retained node identities.
The original 0.4.1 phase implemented no edges. Weights, discovery, inference,
embeddings, advanced traversal, visualization, global storage and cross-workspace
links remain outside both phases.
