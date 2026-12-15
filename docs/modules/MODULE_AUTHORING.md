# Authoring a Cerebro module

Read `AGENTS.md`, [Graph Protocol v1](../graph/PROTOCOL_V1.md), then this guide.
The protocol document is authoritative. Protocol **1.0.0** is a **release
candidate**, pending independent acceptance. This guide describes the delivered
SDK, without requiring knowledge of Graph's SQLite schema.

The runnable implementation is `tests/protocol_v1/example_inventory.py`. Its
protocol and integration tests are `test_reference_module.py` and
`test_developer_kit.py` in the same directory.
Its catalog is explicitly registered by tests; it is not a production module and
does not appear in normal discovery. The examples below are source-checkout
examples. Protocol acceptance bundles that include the standalone example carry a standalone runner and the same fixture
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
workspace/profile binding. Production storage also needs explicit migrations. The reference includes a
transactional v1-to-v2 migration that preserves existing Graph relationships.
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
storage. Return `True` when installation can proceed normally. Return `False` when explicit migration or storage recovery must precede
activation. Engine then runs the module install callback before publishing
activation metadata and rejects enable/default initialization with
`migration_required` (Assets has a legacy exception). The installer must
validate existing storage before applying changes.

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

## 10. Compose the production surfaces

Work through these registration points in order. Notes is a compact production
example across all surfaces. The Inventory reference composes its own operations
only in tests.

1. **Package and register.** Put schema and pinned connections in `storage.py`,
   reads in `queries.py` where useful, domain mutations in `service.py`, the
   Graph adapter in `graph_adapter.py`, and Typer commands in `cli.py`. Use
   `cerebro/application/<module>.py` for typed application handlers. Add
   `ModuleRegistration` in `cerebro/modules/registration.py` with all fields
   described above, plus `preflight_install`, `readers` and `searchers` as
   applicable. Graph adapter composition in `cerebro/modules/graph_adapters.py`
   derives ownership and resolvers from that registry.
2. **Expose reads.** Map kinds to owner read functions through `readers`, and add
   matching `cli.retrieval` entries in `module.json`. Include `command`,
   `argument`, `type`, and Trash semantics where supported. `positive_integer`
   IDs are checked/coerced centrally; other IDs arrive as decoded strings.
   `deleted_flag` makes the reader receive `include_deleted`; a reader that
   always includes Trash can declare `includes_deleted`. Each record needs
   `id` and, where relevant, `deleted_at`. Source retrieval works for non-Graph
   records too. For global search map each searchable kind to
   `search(root, query, limit)` returning stable, bounded, ordered
   `{id, title, preview}` hits. Exclude Trash by default. Use
   `cerebro/modules/search.py` to adapt existing owner queries when suitable.
   Global search constructs canonical references; a search match carries no
   relationship semantics.
3. **Mount CLI and capabilities.** Define a Typer group using the JSON command
   conventions in `cerebro/core/cli_common.py`. Resolve the selected workspace
   through existing helpers, require installed/enabled storage, preserve JSON
   error codes, and use the existing confirmation flow for recoverable deletion.
   Mount the group in `cerebro/core/main_router.py` at the top level and under
   `modules` where the existing alias convention applies. Reserve the command
   name against legacy custom-skill loading. Add module help and a `skill`
   command using the same validated workspace selection. Fill in catalog
   `cli.entities`, `cli.retrieval`, `cli.preferred_parameters` and, where useful,
   `cli.prerequisites`. Names must match actual Typer commands because
   `cerebro/core/discovery.py` inspects them to render capabilities.
4. **Register application operations and Native Tools.** Define `Operation`
   entries with stable `cerebro_<module>_<verb>` names, the module key as group,
   explicit `Effect.READ` or `Effect.WRITE`, typed `Parameter` schemas, required
   fields, and handlers that accept the Engine-supplied root. Reuse the same
   domain operations as CLI. Validate business rules again in the owner service.
   Compose a `ToolGroup` and call the operation registrar from
   `cerebro/native_tools.py::_production_registry`. Inspect compatibility
   manifests and exact inventory expectations for the affected surface.
   BTS-DIRECTORY-002 freezes the existing 95-tool legacy bridge. Its new
   directory and Places operations compose in the MCP registry, with the
   legacy transport's endpoint ceiling enforced at invocation.
   Follow [Native Tool Standards](../NATIVE_TOOL_STANDARDS.md), including canonical
   references, published static enums and direction/endpoint constraints for
   dynamic relationship discovery. Review group-specific error classification
   in `cerebro/application/operations.py` for new domain errors and committed
   results. Keep expected validation failures distinct from uncertain writes.
5. **Verify MCP composition.** `cerebro/integrations/mcp_registry.py` starts from
   Native composition and adds MCP-only tools/overrides. Shared operations
   appear through this registry automatically. Add an explicit MCP composition
   entry when the surface needs an MCP-specific contract. Verify discovery,
   typed schemas, effects and calls through the MCP SDK. Read
   [MCP stdio](../MCP_STDIO_NG911.md) and [managed installation](../INSTALLATION_A5.md).
   Use `cerebro_capabilities`, `tools/list`, `cerebro_search` and
   `cerebro_entity_get` to prove that an authorized standard client can discover
   and use the module without model or agent framework changes.
6. **Wire authorization.** Keep service-level availability checks for all
   public calls. CLI is local workspace administration and uses the installation
   gate and intent confirmations; MCP uses the persistent workspace binding,
   module grants and effect grants. The workspace is chosen by trusted
   startup/context. Tool arguments must never redirect it or grant access.
   Trust the Engine for effect checks and apply the invocation's module scope
   to nested records and both endpoints of Graph actions using shared
   authorization-aware APIs. A previously granted `all` is persisted as the
   then-available explicit module list. Installation and upgrades must never
   widen it. Only explicit owner authorization can grant the new module;
   write access additionally requires WRITE in the binding and transport.
7. **Ship instructions.** Update the module catalog `SKILL.md` and its seed
   callback, the Application Skill at `cerebro/skills/application.md` with
   the relevant discovery/navigation guidance, and the README module catalog.
   Explain canonical IDs, normal operations, authorization, deletion and recovery.
   Follow the established package-data rules in `pyproject.toml` for
   `module.json`, `SKILL.md`, and optional `skillInit.md`. Existing editable
   workspace instructions survive reinstall or upgrade.

## 11. Protect changes and make migrations recoverable

- Store the database in `<workspace>/.cerebro/<key>/<key>.sqlite3`. Use bound
  metadata for canonical path, profile ID and owner UID, private files and
  directories, and `PRAGMA user_version` independent of module/protocol
  release versions. Validate schema objects, journal mode, integrity and foreign
  keys. Use parameterized SQL, SQLite transactions with explicit boundaries,
  and the validated filesystem conventions in existing owner storage.
- Enter `cerebro.mutation.mutation_scope(root)` around the full logical
  mutation or use `@protect` on a service with root as its first argument.
  Wrap cross-store writes through Graph synchronization within this outer scope.
  Application WRITE operations already enter a scope and may nest the same
  workspace's protected services. Keep reads strictly read-only, without
  migration, intent creation, outbox acknowledgement or snapshot publication.
- Open persisted owner DBs through `cerebro.mutation_sqlite.connect`, using
  pinned descriptor-relative file URIs and explicit `mode=ro` or `mode=rw`.
  Keep the authorizer and managed cursors intact. The connector rejects sidecars
  on descriptor-relative opens before SQLite can recover them implicitly.
  Raw SQLite connections are appropriate for isolated scratch databases and
  controlled backup destinations only. Keep backup outputs private and validate
  them before acknowledgement.
- Before direct filesystem effects such as mkdir, create, replace or unlink,
  use the shared protected writers or invoke `before_path_change(directory_fd)`
  with the pinned parent **inside** the active scope. The helper only prepares
  changes under the active workspace. Use `before_change()` when explicitly
  preparing another supported change that belongs to that scope. A filesystem
  guard and a durable recovery intent do different jobs: validate the actual
  path, ownership, permissions and links as well. Do not use recovery bypass
  contexts from a domain operation.
- Before releasing a schema change, preserve a real previous-version fixture
  with domain rows, receipts and Graph state. Accept previous supported schemas
  in read-only preflight and recovery validation. Refuse malformed and unknown
  versions. Explicit `modules install` runs migration under the same
  authorization/lock, using ordered transactions that advance `user_version`
  only with the corresponding schema change. Validate the result before commit.
  Preserve IDs, UID, creation time, Trash, pending revisions and relationships;
  enqueue any changed authoritative Graph state transactionally. Verify retry
  and refusal without mutation for unsupported storage, and keep enable/read/
  default initialization from silently migrating. Keep the adapter's
  `schema_version` current and synchronize after migration.
- Supply `adapter.validate_recovery_database(db, canonical, profile)` and
  `adapter.recovery_session(db)` for new modules with independent SQLite
  storage. The first validates the staged read-only connection against the
  original canonical path and profile; it cannot migrate. The second exposes
  `entities()` and `pending()` using that connection for current Graph
  schemas. Use the recognized `graph_outbox` or `*_graph_outbox` table names.
  Treat historical snapshots as read-only recovery inputs that may require
  explicit install/migration after restoration. Do not reissue domain writes
  when protection or delivery is pending. Inspect state and use the supported
  reprotect/sync flow. See [protected mutations](../RECOVERY_MUTATIONS_REC3.md)
  and [recovery snapshots](../RECOVERY_SNAPSHOTS_REC2.md).

## 12. Known extensibility limits to review

| Area | Current assumption and author action |
| --- | --- |
| Static registration | Production module composition, CLI mounts/reserved names, Native groups/operations and MCP additions are explicit. Legacy `core/modules.py::MODULE_SOURCES` influences catalog overrides and skill-path compatibility. Keep new explicit registrations on the standard workspace-local skill path. Check acceptance fixtures, distribution inventories and group-specific operation errors before extending a public surface. |
| Global search filtering | `cerebro/core/search.py` derives supported module/kind filters from registrations and intersects them with active inventory and invocation grants. There is no provider-module allowlist there. MCP's `application/retrieval.py` has fixed ceilings of 13 module filters and 30 kind filters per request. Verify omitted, explicit and denied filters when adding a module. |
| Default initialization | `cerebro/core/initialization.py::DEFAULT_MODULES` is an explicit approved set. Each version of `initialization.json` requires its ordered frozen list. Version 1 has eleven owners, version 2 adds Timeline, and version 3 adds Places. Leave a new module opt-in unless default initialization compatibility for existing receipts is explicitly designed and tested. `_require_current_storage` retains special handling for Contacts, Learning and Assets. |
| Recovery compatibility | `recovery_validation.py` has hardcoded legacy validators/sessions for existing modules (including Bills without Graph entities), special Contacts paths and version metadata, and a fixed new-module database path and DELETE-journal format. Historical schema mismatches are reported as requiring explicit upgrade and skip current-schema Graph comparison. The older `workspace_recovery.py` validation paths retain legacy module/schema assumptions; exercise the generation API for newly registered modules and test any separately promised legacy archive path. |
| Filesystem lifecycle | Registration rollback and managed paths use fixed receipt, database, sidecar and instruction layouts. Extra stores or custom locations are outside that standard lifecycle. Preserve existing paths during upgrades and test first-install failure and retry. |

If a limitation blocks an existing supported contract, reproduce it and report
the affected contract before changing shared Engine behavior.

## 13. Mandatory Module Definition of Done

A production module is complete only when every applicable item below is
implemented, documented and verified. Record why any item is inapplicable
(for example, a deliberate non-Graph domain). A missing required integration
blocks completion.

- [ ] Trusted module registration, gated installation, disable/enable,
  failed-install retry, and uninstall/reinstall with retained data.
- [ ] Independent SQLite ownership, explicit migrations from every supported
  previous schema, managed connections and protected filesystem writes.
- [ ] CLI commands, help, machine-readable outcomes, module skill and
  capabilities metadata that matches the actual command tree.
- [ ] Typed application operations, Native Tools registration, MCP composition
  and discovery, canonical references, and read/write authorization.
- [ ] Existing MCP grants unchanged after installation, including prior `all`;
  explicit owner grant enables a standard MCP client to discover and use the
  module. Prove read-only denial, write grant, revoked/disabled access, and
  isolation of workspace and nested reads.
- [ ] Entity retrieval, bounded global search and Graph Protocol integration
  where applicable, including stable identities and relationship preservation.
- [ ] Automatic backup and recovery protection, historical restoration and
  migration after restore; verify expected no-write behavior on denied paths.
- [ ] Application Skill, module-specific instructions, README module catalog,
  packaged source/resources and isolated offline distribution verification.
- [ ] Automated module acceptance tests with fixtures for current and previous
  schemas, using disposable workspaces and isolated recovery/binding state.

### Focused acceptance commands

From the source checkout, run the reusable kit and the suite written for the
module. The second command assumes the module uses the shown test-directory
convention and that `module` is set to its key. Substitute the actual added test
path as needed.

```sh
.venv/bin/python -m pytest -q tests/protocol_v1/
.venv/bin/python -m pytest -q "tests/modules/$module/"
.venv/bin/python -m ruff check
git diff --check
```

The module suite must cover CLI EOF/manual confirmation/explicit yes, migrations
and refusal, domain CRUD, Graph and outbox interruption, MCP grants and scopes,
and automatic/historical Recovery. Tests may invoke the real command/transport
handlers in-process; also smoke-test the installed launcher from outside the
checkout. Use [Next delivery](../testing/NEXT_DELIVERY.md) or the applicable
[private-runtime workflow](../testing/DIST1_RUNTIME_LIFECYCLE.md) for the exact
offline build, digest checks and disposable installation commands. Inspect the
wheel and sealed bundle for module resources, tester context and dependency
closure. Record the candidate digest and test on the applicable platforms.
For a Next candidate, use the returned `path` as `bundle` and `sha256` as
`bundle_sha256`. Run the disposable-prefix check under private, trusted
ancestors and set isolated `XDG_STATE_HOME` and `XDG_CONFIG_HOME`.

```sh
python3 -I scripts/next_candidate.py build --wheel-source "$PWD/.artifacts/next-wheels"
# Set bundle and bundle_sha256 from the build result.
(cd "$bundle" && sha256sum --check --strict SHA256SUMS)
python3 -m zipfile -l "$bundle"/wheels/cerebro_next-*.whl
python3 -I "$bundle/next_install.py" install --bundle "$bundle" \
  --sha256 "$bundle_sha256" --prefix "$prefix"
(cd "$outside_checkout" && "$prefix/bin/cerebro" --version)
```

Set `prefix` to a fresh absolute installation path and `outside_checkout` to
an existing disposable directory; use the corresponding managed launcher for
the remaining commands. For DIST-1 use its installer and digest procedure
linked above.

After that isolated installation, execute the following with the **installed**
`cerebro` on PATH in a disposable environment with private XDG paths. Set
`module`, `kind`, `reference` (from a created record) and `query` first as
appropriate. Replace the sample module-specific create/get commands with its
documented commands.

```sh
workspace="$(mktemp -d)"
cerebro modules install "$module" -d "$workspace" </dev/null
# Expect confirmation_required and an empty directory.
test -z "$(ls -A "$workspace")"
cerebro modules install "$module" -d "$workspace" --yes
cerebro -d "$workspace" "$module" --help
cerebro -d "$workspace" "$module" skill
cerebro -d "$workspace" capabilities --module "$module"
cerebro -d "$workspace" "$module" create --help
# Create a record using the module's documented inputs and set reference and query.
cerebro -d "$workspace" search --module "$module" --entity-type "$kind" --query "$query"
cerebro -d "$workspace" entity get "$reference"
cerebro graph -d "$workspace" nodes resolve "$reference"
# Create a second compatible record and set peer_reference.
cerebro graph -d "$workspace" relate create --from "$reference" --to "$peer_reference" --type RELATED_TO
cerebro graph -d "$workspace" relations list --node "$reference"
cerebro graph -d "$workspace" check
cerebro modules disable "$module" -d "$workspace"
cerebro modules enable "$module" -d "$workspace"
cerebro modules uninstall "$module" -d "$workspace" --dry-run
printf 'DELETE\n' | cerebro modules uninstall "$module" -d "$workspace"
cerebro modules install "$module" -d "$workspace"
cerebro -d "$workspace" entity get "$reference"
```

Repeat `modules install "$module" -d "$workspace"` with a workspace created by
each supported previous build, after switching to the new offline installation.
Verify prior records/references and the schema version. For persistent MCP, create the first binding in the disposable workspace
**before** the module is installed, while another module is available. Record
`binding` from the returned `data.id`. Verify the old binding after installation,
then update the grant as shown and repeat discovery/calls after each update.
Updates replace the full list, so repeat `--module` for each grant you intend
to retain. Start a fresh client session after each revision.

```sh
cerebro mcp binding create --directory "$workspace" --client-profile kit --module all --yes
# Install the new module, then verify that the old binding still excludes it.
cerebro mcp binding show "$binding"
cerebro mcp binding update "$binding" --directory "$workspace" --client-profile kit --module "$module" --yes
cerebro mcp config --binding "$binding"
# Use the generated stdio configuration for tools/list and tools/call as read-only.
cerebro mcp binding update "$binding" --directory "$workspace" --client-profile kit --module "$module" --allow-write --yes
cerebro mcp config --binding "$binding"
# Repeat SDK discovery and the authorized write through the generated configuration.
cerebro mcp binding revoke "$binding" --yes
# Verify subsequent use of the revoked binding is denied.
```

Run the module's MCP acceptance test across these grant scenarios and confirm
its installed-distribution equivalent. For
Recovery, run the following with the Python environment containing the installed
package, with `workspace_id` and `generation_id` from the disposable workspace
and its automatic history. Stop all workspace processes before restoring.

```sh
python -m cerebro.recovery_snapshots list --workspace-id "$workspace_id"
python -m cerebro.recovery_snapshots restore --workspace-id "$workspace_id" \
  --generation-id "$generation_id" --offline --replace --yes
cerebro modules install "$module" -d "$workspace"
cerebro -d "$workspace" entity get "$reference"
```

Verify the restored contents, identities, relationships and lifecycle correspond
to the selected generation. Keep independent release acceptance separate from
local compatibility results.
