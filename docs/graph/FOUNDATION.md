# Graph Foundation (0.4.0)

Historical Foundation reference. Engine 0.4.1 added entity adapters, Contacts
outbox/reconciliation and node inspection; Engine 0.4.2 adds resolution and typed
relationships. See [Entity Protocol](ENTITY_PROTOCOL.md) and
[Relationships](RELATIONSHIPS.md) for current behavior and upgrade details.

The November 18 v0.4 proposal is implemented only through its Foundation stage.
Graph is Core infrastructure, never a catalog module. Each registered workspace
has one private `.cerebro/graph.sqlite3`. `workspace_id` is the existing registration
`profile_id`; Graph metadata also binds the database to canonical root and OS owner.
Copied databases, symlinks, hardlinks, public permissions, unknown schemas and
migration histories are rejected. No automatic reset or cross-workspace discovery.
The inherited local boundary excludes hostile races by processes with the same UID.

## Repository findings and migration plan

Before this change, Contacts used schema 6, with normalized local relationships,
registered groups, Trash and immutable audit. Learning Phase 1 used schema 1,
containing only identity metadata and its migration ledger, with no domain entities.
Both modules use DELETE journals and the shared installation authorization gate.
No existing user databases were inspected or changed during development.

1. Retain existing registration and numeric contact IDs.
2. Validate a known Contacts schema before creating a unique private SQLite backup
   beside the source database (`contacts-before-v7-<UUID>.sqlite3`). Verify integrity.
3. Apply Contacts schema 7 transactionally: backfill a 128-bit hexadecimal
   `entity_uid`, add uniqueness and immutable-update enforcement, and generate a
   new random identity for each inserted contact. Preserve existing timestamps.
   UID is internal; existing contact JSON/import/export fields stay compatible.
4. Install/reinstall calls `ensure_graph(root, module_name, module_schema_version)`
   after module storage and skill initialization. It initializes or validates the
   single Graph, then idempotently upserts that module registration. Existing
   workspaces acquire Graph through explicit module reinstall. Ordinary reads do
   not initialize Graph. Learning needs no UID migration until domain entities exist.
5. Uninstall marks Graph registry availability and retains the database; reinstall
   restores registration. No purge or transfer of local relationship ownership.

## Shipped schema and CLI

The initial append-only checksum migration creates `graph_meta`, `graph_modules`,
`graph_nodes`, `graph_nodes_status`, and `schema_migrations`. `PRAGMA user_version`
and the ledger hold Graph schema version 1. Metadata creation time is immutable;
module registry timestamps record availability/schema changes. There are no edges
or relation types yet. Nodes reserve unique `(owner_module, entity_type, entity_uid)`
identity but remain empty until adapters and reconciliation ship in 0.4.1.

```sh
cerebro modules install learning --yes
cerebro graph status
cerebro graph check
cerebro graph -d /canonical/workspace check
```

Both diagnostics return JSON with `status`, `data`, `error`, `warnings` and open
SQLite with `mode=ro` and `query_only=ON`. Both validate exact schema, identity,
ledger and SQLite integrity/FKs. Errors exit 1. Missing Graph returns
`graph_not_initialized`; damaged storage is never replaced with an empty database.
Successful output warns that adapters and synchronization are not implemented.
Module commands keep their existing error/JSON format. Installation failures do not
report success; retry installation using the same workspace to finish registration.

No daemon, network, new dependency or SQLite ATTACH is used. Foreign keys are
enabled on every Graph connection. DELETE journal format follows current modules;
WAL databases are rejected before SQLite opens them, including on read-only paths.
There is no claim of atomicity across module and Graph commits. Future transactional
outboxes must close that consistency gap; ordinary module CRUD remains independent.
SQLite documents the cross-file WAL limitation in [ATTACH](https://www.sqlite.org/lang_attach.html)
and [WAL](https://www.sqlite.org/wal.html); FK enabling is documented in
[Foreign Key Support](https://www.sqlite.org/foreignkeys.html).

## Deferred stages and verification

0.4.1 adds providers, node reconciliation, outbox/replay and `sync`; 0.4.2 adds types and
relations with endpoint lifecycle filtering; 0.4.3 adds bounded traversal and
context. Recovery, concurrency and coordinated backup/restore hardening remain future work. Ranking, events,
embeddings and memory intelligence remain 0.5+. This stage does not claim all 18
acceptance criteria from the full proposal: crash replay, edges, traversal and
coordinated backup/restore depend on those later stages.

```sh
.venv/bin/python -m pytest -q tests/test_graph_foundation.py
.venv/bin/python -m pytest -q tests/test_contacts*.py tests/test_learning*.py \
  tests/test_module*.py tests/test_workspace*.py tests/test_registration.py tests/test_paths.py
.venv/bin/python -m ruff check
```

Restore migration backups only as an explicit offline recovery operation, keeping
all current databases and registration safe. There is no automated restore command
or cross-file recovery guarantee in Foundation. VM acceptance is separate from
local tests; exact current candidate and limitations are recorded in REAL_TEST.txt.
