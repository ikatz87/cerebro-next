# Authoring a Cerebro module

Read `AGENTS.md`, [Graph Protocol v1](../graph/PROTOCOL_V1.md), then this guide.
The protocol document is authoritative. Protocol **1.0.0** is a **release
candidate**, pending independent acceptance. This guide describes the delivered
SDK, without requiring knowledge of Graph's SQLite schema.

The complete runnable reference in the source checkout is
`tests/protocol_v1/example_inventory.py`.
Its catalog is explicitly registered by tests; it is not a production module and
does not appear in normal discovery. The examples below are source-checkout
examples. VM acceptance bundles carry a standalone runner and the same fixture
in `protocol-example/`; see the bundle's `TESTER_README.md`. The application wheel
does not install the fixture.

## 1. Structure and ownership

Create a responsibility-focused module package, for example
`cerebro/modules/my_module/`, with domain storage, service operations and an
adapter. Keep packaged inert catalog resources in
`cerebro/modules/catalog/my_module/`. Reuse existing module conventions for CLI
composition and instructions. Do not add a production domain while testing the
protocol itself. Modules may depend on the SDK; Graph Core must not depend on
module business code. A new adapter must not require a Graph Core edit.

## 2. Declare metadata

This is executable declaration code using the public SDK:

```python
from cerebro.module_sdk import (
    GRAPH_PROTOCOL_VERSION, REQUIRED_CAPABILITIES,
    ModuleDeclaration, validate_declaration,
)

declaration = ModuleDeclaration(
    module_key="my_module",
    module_version="1.0.0",
    graph_protocol=GRAPH_PROTOCOL_VERSION,
    entity_types=("item",),
    capabilities=REQUIRED_CAPABILITIES,
)
validate_declaration(declaration)
```

Choose permanent lowercase module/type keys. Do not rename them after data is
registered. A module with no persistent Graph entities uses `graph_protocol=None`,
`entity_types=()` and `capabilities=()`; it still supplies the empty adapter
required by registration. Do not invent entities for infrastructure-only modules.

The existing catalog manifest contains inert display/package metadata:

```json
{
  "module_path": "module.py",
  "associated_skill": "SKILL.md",
  "description": "Manage module-owned items.",
  "details": "Workspace-local items with recoverable soft deletion."
}
```

The versioned `ModuleDeclaration` lives in trusted Python composition. It is not
loaded as executable code from a workspace manifest. A `SKILL.md` resource must
also exist. Preserve the fixed manifest paths.

## 3. Model domain entities

Use a module-owned local primary key (integer or string) and a separate immutable
UID generated once with `uuid4().hex`. Persist original creation time, update
time and nullable soft-delete time. Updating or restoring an entity must not
regenerate its UID or creation time. A restored older database must retain its
identities. Never reuse a UID for another entity.

Graph receives only `Entity(entity_type, entity_uid, created_at, updated_at,
deleted_at)`. It does not store names, prices, notes, credentials or other domain
fields. The reference module's `snapshot(row)` function is the complete mapping.

## 4. Implement local SQLite storage

Use one private module database inside the assigned registered workspace.
The reference implements pinned directory/file descriptors, no-follow opens,
private ownership/mode checks, protected sidecar handling, schema validation and
workspace/profile binding. Production storage also needs explicit migrations
following existing module conventions.
Reject unsafe or foreign databases instead of resetting them.

`workspace(root)` is the public context for the shared lock and registered
canonical path. It does not make arbitrary `sqlite3.connect` paths safe.
Keep the owning storage boundary responsible for schema validation, file pinning,
source transactions and backups. Graph will not inspect your domain schema.

Create a durable outbox in the same database. The reference's insert/update
triggers enqueue a fresh revision with each source change. Commit the domain
record and its marker together. Use immutable-identity protection and prevent
ordinary SQL deletion. Store all entity kinds in a snapshot, including tombstones.

## 5. Implement the adapter and session

The reference's `Session` and `Adapter` are working implementations to adapt.
Do not inherit from a Graph storage class. The essential session methods are:

```python
from cerebro.module_sdk import Entity


class ItemSession:
    def __init__(self, db):
        self.db = db

    def entities(self):
        return [Entity("item", row["entity_uid"], row["created_at"],
                       row["updated_at"], row["deleted_at"])
                for row in self.db.execute("SELECT * FROM items")]

    def pending(self):
        return dict(self.db.execute("SELECT entity_uid, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.db.executemany(
            "DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?",
            revisions.items(),
        )
```

This snippet operates on the reference schema and a `sqlite3.Row` connection.
The module's storage context supplies the validated connection. The adapter's
`session(root)` opens a source write transaction, yields a session, and commits
on successful exit; exceptions roll back. `read_session(root)` uses a real
read-only connection and snapshot, without writes/migration/acknowledgement.
Source failures must raise, never return an empty collection.

Implement `resolve_local(root, entity_type, local_id)` and
`resolve_uid(root, entity_type, entity_uid)` as read-only parameterized queries.
Return `ResolvedEntity(snapshot, local_id)` or `None`. Validate the entity kind
and raise `ModuleError(..., "graph_entity_type_unsupported")` when unsupported.
Do not coerce all IDs into integers. Local reference input has already been
percent-decoded once; do not decode again.

For multiple kinds sharing UID strings, implement `delivery_key(entity)` with
an unambiguous stable encoding and use that same key in the outbox. The default
is `entity.entity_uid`. `entity_delivery_keys` validates explicit key uniqueness; pending
keys with no authoritative entity remain pending during synchronization/repair.

Implement `session.backup(directory_fd)` if repair should acknowledge pending
outbox events. The reference creates a unique private SQLite backup, checks
integrity, fsyncs it and returns the basename. Missing backup support prevents
maintenance from draining revisions; it does not justify skipping backup safety.

## 6. Register the module and entity kinds

Create a `ModuleRegistration` containing the declaration, absolute packaged source
and catalog paths, install callback, instruction-seeding callback and adapter.
Call `register_module(registration)` from trusted application composition before
discovery/installation. Duplicate registration is an error. Add production
registration to the existing explicit composition point; tests register their
fixture only for the test process. No Graph Core or other module edit is needed.

Entity types are registered by the declaration/adapter pair, not by creating a
new Graph table. Adapter `module_key` and `entity_types` must exactly match the
declaration. The module's schema version remains independent of protocol version.
Adding actual CLI commands is an explicit engine composition task; runtime
metadata is not a mechanism for injecting command handlers.

## 7. Installation and removal

Use the existing shared lifecycle, including its authorization gate:

```sh
cerebro modules install my_module -d /path/to/disposable-workspace --yes
```

The directory must exist. Without `--yes`, an unregistered workspace requires
manual Y/yes; absent input must return `confirmation_required` without writes.
Never call registration/profile internals to bypass that user-facing gate.
Already registered workspaces use the same installer without reauthorizing
registration. The trusted install callback owns only its module data/schema.
Instruction seeding preserves existing editable instructions.

Installation validates compatibility before writes, synchronizes source data
before final activation, and leaves failed partial installations unavailable.
Retry with the same paths after fixing the cause. Uninstall retains domain data
and marks Graph nodes unavailable. Reinstall must reconnect those same identities,
including soft-deleted entities. Test disabled markers and interrupted installs.

For modules with a schema compatibility check, `ModuleRegistration` accepts an
optional `preflight_install(root)` callback. Run strictly read-only validation
under the shared workspace lock and raise a structured error for incompatible
storage. Return `True` when installation can proceed normally. Return `False`
only when storage recovery prevents read-only validation. Engine will then run
the module install callback before publishing activation metadata. In this path,
the install callback must validate recovered storage before applying changes.

## 8. CRUD, synchronization, soft deletion and restore

Service operations must validate input and installation state, commit the source
record plus outbox, then call `synchronize(root, registered_adapter)` or
`Graph(root).sync(module_key)`. A Graph failure after source commit must report
`graph_sync_pending` and explicitly state that the domain operation committed.
Do not retry the create automatically or discard the pending token.

Soft delete sets `deleted_at` and updates the revision; restore clears it.
Both reuse the local ID, entity UID and creation time. Follow existing recoverable
deletion confirmation policy in CLI commands. Domain restore reactivates the
original Graph node. It does not recreate relationships or restore explicitly
deleted edges. Hard delete/purge and automatic Trash cleanup are unsupported.

The public Graph facade supplies relationships and context without table access:

```python
from cerebro.module_sdk import Graph


def connect_items(root, left_reference, right_reference):
    graph = Graph(root)
    edge = graph.relate(left_reference, right_reference, "RELATED_TO")
    return edge, graph.context(left_reference, depth=1)
```

Both entities must be installed, synchronized and active; `RELATED_TO` is an
existing built-in symmetric type. Use CLI `graph types create` for a new immutable
type definition. Query with `graph.relations(node=reference)`; explicit history
uses `include_inactive=True`.

## 9. Run the complete example from a source checkout

The following script creates only disposable data. It enables the fixture in
this Python process, uses the actual shared CLI installation gate and public
SDK, then demonstrates opaque references, edges and lifecycle. Run with
`.venv/bin/python` from the repository root:

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from typer.testing import CliRunner
from cerebro.core.main_router import app
from cerebro.module_sdk import Graph, register_module
from tests.protocol_v1 import example_inventory as example

with TemporaryDirectory(prefix="cerebro-authoring-") as temporary:
    base = Path(temporary)
    root = base / "workspace"
    root.mkdir(mode=0o700)
    register_module(example.registration(base / "catalog"))
    result = CliRunner().invoke(
        app, ["modules", "install", example.KEY, "-d", str(root), "--yes"]
    )
    assert result.exit_code == 0, result.output
    example.create(root, "opaque/key:α")
    example.create(root, "peer")
    reference = f"{example.KEY}:item:{quote('opaque/key:α', safe='')}"
    graph = Graph(root)
    original = graph.resolve(reference)
    edge = graph.relate(reference, f"{example.KEY}:item:peer", "RELATED_TO")
    assert len(graph.context(reference)["nodes"]) == 2
    example.update(root, "opaque/key:α", deleted=True)
    assert graph.resolve(reference)["node_uid"] == original["node_uid"]
    example.update(root, "opaque/key:α", deleted=False)
    assert graph.relations(node=reference)[0]["relationship_uid"] == edge["relationship_uid"]
    assert graph.reconcile()["integrity"] == "ok"
```

## 10. Compatibility tests and packaging

Run the reusable protocol suite and affected regressions:

```sh
.venv/bin/python -m pytest -q tests/protocol_v1/
.venv/bin/python -m pytest -q tests/test_graph*.py tests/test_learning*.py tests/test_module*.py tests/test_workspace*.py
.venv/bin/python -m ruff check
```

Add module-specific tests for stable identities across create/update/delete/
restore/uninstall/reinstall, preserved relationships, two workspaces with identical
local IDs, unknown types, encoded IDs, pending retries and no-input authorization.
Exercise real CLI installation, resolution, relationships and bounded context.
Inject interruptions before/after Graph commit. Compare persistent bytes around
`reconcile` and repair dry-run. Verify private backups before repair acknowledgement,
idempotent application and refusal of identity conflicts/destructive changes.
The existing full regression suite remains required before a protocol release;
record baseline failures separately from regressions.

Package source/resources using the established setuptools package-data convention.
Verify the installed CLI outside the checkout using an offline disposable
installation, not only in-process imports. Follow [WORKFLOW.md](../../WORKFLOW.md)
for a fresh VM candidate and [REAL_TEST.txt](../../REAL_TEST.txt) for its exact
acceptance plan. No production module is automatically discovered from a wheel
or workspace directory. Review and explicitly register trusted code first.

Passing local tests establishes compatibility evidence. It does not claim
independent VM acceptance or authorize changing protocol status to FROZEN.
