# Universal Module Protocol v1

Protocol version: **1.0.0**. Engine release: **0.4.5**.
Status: **FROZEN**. Application release acceptance is tracked separately in
[REAL_TEST.txt](../../REAL_TEST.txt).

This is the authoritative public integration contract. Start module development
with [MODULE_AUTHORING.md](../modules/MODULE_AUTHORING.md). Earlier
[entity documentation](ENTITY_PROTOCOL.md) is historical context; SQLite schema
versions, table names and migration implementation are not public protocol APIs.

## 1. Purpose and ownership

A module owns its domain data, entity UIDs and lifecycle. Graph owns central
node references and relationships. Cerebro coordinates installation, availability
and synchronization. Each registered workspace has its own private Graph database.
No global Graph, cross-workspace relationship, domain schema access by Graph,
network service or daemon is required.

Integration is explicit trusted Python composition. A module implements an adapter
and registers its metadata and installation callbacks. Graph Core never branches
on module names. Metadata does not execute code, authorize installation or import
arbitrary entry points. Registration is a developer operation, not permission to
write a workspace.

## 2. Versions and capability negotiation

`cerebro.module_sdk.GRAPH_PROTOCOL_VERSION` is `"1.0.0"`, independent of both
`cerebro.__version__` and any module/Graph SQLite schema version.

`ModuleDeclaration` is immutable and contains:

| Field | Meaning |
| --- | --- |
| `module_key: str` | Stable identifier matching `[a-z][a-z0-9_]{0,63}` |
| `module_version: str` | Module semantic version, numeric `major.minor.patch` |
| `graph_protocol: str \| None` | Required protocol, or `None` for no entities |
| `entity_types: tuple[str, ...]` | Unique supported kinds using the module-key identifier grammar |
| `capabilities: tuple[str, ...]` | Unique capability identifiers |

Persistent-entity modules declare all four required capabilities:
`entity_registration`, `entity_resolution`, `lifecycle_sync`, `reconciliation`.
Unknown optional capabilities are retained without becoming requirements of the
host. They must not change the meaning of required methods.

| Declaration | Result on protocol 1.0.0 host |
| --- | --- |
| `1.0.0` | Supported |
| `1.0.N` | Supported patch-compatible contract |
| `1.1.0` or higher minor | Unsupported until the host explicitly supports that minor |
| Other major, including `0.x` | `incompatible_graph_protocol` |
| Entity types with `graph_protocol=None` | `missing_graph_protocol` |
| Malformed version/declaration | `invalid_module_declaration` |
| No entities, protocol `None`, empty capabilities | Valid nonparticipating module |

Prerelease/build suffixes and version ranges are not accepted. A future minor
number is not evidence of compatibility. On a future host supporting a later v1
minor, older v1 modules remain supported. Required capabilities cannot be added
in a v1 minor release. No-entity, unavailable, unsupported and healthy entity
modules are distinct states. A missing/unreadable source must raise an error;
it must never pretend to be a healthy empty module.

## 3. Public SDK and registration

Supported imports are the explicitly exported symbols in `cerebro.module_sdk`.
The stable adapter model reuses the existing protocols:

```python
from cerebro.module_sdk import (
    GRAPH_PROTOCOL_VERSION, REQUIRED_CAPABILITIES,
    Entity, EntitySession, ModuleAdapter, ResolvedEntity, EntityResolver,
    ReadOnlyModuleAdapter, RecoverableEntitySession,
    ModuleDeclaration, ModuleRegistration, ModuleError,
    register_module, registered_modules, validate_declaration,
    validate_registration, parse_reference, synchronize, Graph, workspace,
    DeliveryKeyAdapter, entity_delivery_keys,
)
```

`ModuleError` is the existing structured exception type; inspect `.code` and
the exception message. `validate_declaration` and `validate_registration` return
normally for valid values and raise `ModuleError` otherwise. `register_module`
validates before registering and rejects duplicate keys; `registered_modules`
returns a registry copy. Registration is process-local and does not install data.

`ModuleRegistration` contains `declaration`, packaged `source: Path`, packaged
`catalog: Path`, `install(root)`, `seed_skill(root, skills_dir)` and `adapter`.
The catalog contains the existing inert `module.json`/`SKILL.md` resources;
`module_path="module.py"` and `associated_skill="SKILL.md"` remain fixed.
Callbacks are trusted application code, never loaded from workspace manifests.
The composition entry point is `cerebro.modules.registration.get_module_registrations()`;
builtins and explicitly registered extensions share the same installation path.
New module CLI commands still require explicit application composition.
`cerebro modules info MODULE` and `cerebro modules list` expose an additive
`integration` object with `module_key`, `module_version`, `graph_protocol`,
`entity_types`, `capabilities` and `compatibility` (`supported` for entity modules,
`not_applicable` for no-entity modules). Unsupported declarations fail validation
with explicit errors before installation; they are not represented as empty modules.

Adapters declare `module_key`, `schema_version: int >= 1` and `entity_types`.
`schema_version` describes the owning module database, not Graph Protocol.
Entity adapters implement `session`, `read_session`, `resolve_local` and
`resolve_uid`. They need no base class. For a no-entity module the adapter returns
an empty authoritative snapshot and empty pending revisions.

| Interface | Contract |
| --- | --- |
| `Entity(entity_type, entity_uid, created_at, updated_at, deleted_at=None)` | Immutable identity/lifecycle snapshot; nonempty timestamp strings; nullable tombstone |
| `ResolvedEntity(entity, local_id)` | Snapshot plus opaque string or numeric module-local ID |
| `adapter.session(root)` | Context manager holding a consistent source snapshot and transactional acknowledgement |
| `adapter.read_session(root)` | Read-only context manager; no migration, source writes or acknowledgements |
| `session.entities()` | Complete snapshot of every declared kind, including soft-deleted entities |
| `session.pending()` | Durable delivery-key to nonempty revision-token mapping |
| `session.acknowledge(revisions)` | Conditional removal of only the captured key/token pairs after Graph commit |
| `adapter.resolve_local(root, entity_type, local_id)` | Read-only authoritative lookup; decoded ID string; `ResolvedEntity` or `None` |
| `adapter.resolve_uid(root, entity_type, entity_uid)` | Read-only authoritative lookup by UID; `ResolvedEntity` or `None` |
| `session.backup(directory_fd)` | Optional recovery extension: unique private verified backup in the pinned directory, returning filename |
| `adapter.delivery_key(entity)` | Optional extension for a deterministic delivery key; default is entity UID |
| `synchronize(root, adapter)` | Full idempotent registration; returns `module_key`, `entities`, `acknowledged` |

Public `synchronize` requires an adapter matching the trusted registration
and an installed, available module. Installation uses the coordinated internal
delivery path before activation. `workspace(root)` locks and validates a registered
workspace and yields its canonical `Path`; it does not replace module-owned file
and schema validation. `entity_delivery_keys(adapter, entities)` returns nonempty
keys backed by authoritative entities. Explicit custom keys must be unique;
legacy UID keys may coalesce different kinds sharing a UID because synchronization
always applies the complete snapshot. Use `delivery_key` for distinct composite
deliveries when different entity kinds can share a UID; orphan pending keys are
retained for investigation instead of acknowledged.

`Graph(root)` is the workspace-scoped public operation facade. Its supported
methods are `resolve(reference)`, `relate(source, target, relation_type)`,
`relations(*, node=None, relation_type=None, include_inactive=False, limit=50,
offset=0)`, `context(node, *, depth=1, direction="both", relation_type=None,
limit=50, include_inactive=False)`, `sync(module_key)`, `reconcile()` and
`repair(*, apply=False)`. Methods return the same data records as the corresponding
CLI commands, without the JSON envelope. `sync(module_key)` is the exception: it
returns the single-module `synchronize` result, while CLI sync returns the
workspace summary. `resolve` takes a universal reference;
endpoint/node arguments on the other methods also accept Graph node UIDs.
The facade checks current workspace availability and authoritative endpoint
lifecycle. It exposes no SQLite tables or domain fields.

Entity kinds must match the declaration. Invalid/duplicate snapshots are rejected,
and unsupported kinds use `graph_entity_type_unsupported` during resolution.
The public contract does not include internal database connections, schema SQL,
private helpers or classes merely imported by SDK implementation files.

## 4. Identity and entity references

Local ID, entity UID and Graph node UID are separate. A local ID may be textual
or numeric. The immutable identity triple is `(module_key, entity_type,
entity_uid)`; the owning module supplies a nonblank UID of at most 512 characters.
Graph assigns a node UID on initial registration. Both UIDs and original
`created_at` survive updates, soft deletion, restore, uninstall/reinstall with
preserved data, and supported repair. Reusing a UID for an unrelated entity is
forbidden. A changed creation time for an existing identity is a conflict.

References preserve `module_key:entity_type:local_id`. Module and entity-type
tokens use the identifier grammar above. The local token accepts ASCII letters,
digits, `._~@+-` and `%HH` escapes. Percent-encode other punctuation and UTF-8
bytes, decode exactly once, and quote shell arguments. Decoded IDs must contain
1..512 characters and no ASCII control characters or DEL; the whole encoded
reference is limited to 6144 characters. `+` is a literal plus, not a space.

```text
contacts:contact:15
example_inventory:item:opaque%2Fkey%3A%CE%B1
```

`parse_reference` returns `(module_key, entity_type, decoded_local_id)` without
accessing storage. Invalid syntax/UTF-8 uses `invalid_entity_reference`. A node
UID is accepted directly only by commands documenting that form. Contacts keeps
its existing numeric-ID restriction and `person` alias; other modules need not.

## 5. Relationships

Modules use Graph references or node UIDs, never another module's database.
Graph supports cross-module and intra-module typed edges. Relationship UIDs are
stable. Directed edges retain endpoint order; symmetric edges normalize endpoint
order and are traversable in either direction. Repeated creation of an active
logical edge returns the same relationship. A soft-deleted edge requires explicit
restore. Type names match `[A-Z][A-Z0-9_]{0,63}`; symmetry is immutable.

Creation/restore verifies active authoritative endpoints. Normal queries exclude
unusable edges; explicit history includes retained inactive endpoints and sets
`usable=false`. Source soft deletion does not delete its edges. Restoring an
entity does not restore an edge explicitly deleted by the user. See
[Relationships](RELATIONSHIPS.md) and [Traversal](TRAVERSAL.md) for query semantics.

## 6. Lifecycle and installation

Domain creation commits before Graph registration. Update retains identity.
Ordinary **delete always means soft delete** and records `deleted_at`; restore
clears the tombstone. Trash is indefinite. Uninstall preserves domain data,
nodes, tombstones and edges, while effective node state becomes `unavailable`.
Reinstall synchronizes preserved authoritative records and reuses their identities.

The shared installation gate remains mandatory. In an unregistered workspace,
`cerebro modules install MODULE -d PATH` requires manual `Y`/`yes` or `--yes`/`-y`.
No input returns `confirmation_required` without registration or installation
writes. Selecting another directory is not authorization. Metadata compatibility
is checked before installation writes. A failed installation must not activate
partially installed data. Retry the same module and paths after resolving the
error; do not delete preserved source or Graph data. The installation inventory
and disabled marker control availability, including interrupted lifecycle actions.

## 7. Synchronization and recovery

The module owns each domain transaction. Domain changes and a durable outbox
revision commit together. Revisions may coalesce changes; they are not an audit
log. Synchronization takes the shared workspace lock, obtains a full validated
source snapshot, commits Graph, then conditionally acknowledges source revisions.
The source session commits acknowledgement on successful exit. There is no
cross-database atomic transaction and no second event system.

| Interruption | Required behavior |
| --- | --- |
| Before source commit | Domain change and outbox change roll back together |
| After source commit/before Graph commit | Pending revision survives; next sync replays current source state |
| During Graph transaction | Entire node batch rolls back |
| After Graph commit/before source acknowledgement commit | Retained pending token permits idempotent retry with the same node UID |
| Between module batches | Earlier batches may remain committed; report failure and retry |
| Source unavailable or invalid | Report inability to inspect; never infer an empty snapshot |

Post-commit delivery failures must explicitly report the committed domain write
and `graph_sync_pending`; callers recover with `graph sync`, rather than repeat
the domain create. Full snapshots also detect inconsistencies when an older
source backup has no pending outbox. Legacy `sync` may mark missing source
identities unavailable; it never deletes them. `reconcile` only reports differences.

`check`/`reconcile` distinguish missing registration, stale lifecycle/revision,
pending events, unavailable/unverifiable modules, identity conflict and actual
SQLite/schema corruption. Unavailability is not corruption. Safe repair can
register missing references, synchronize verified lifecycle/revisions and align
availability. It cannot recreate missing source data or authorize destructive
cleanup. Dry-run creates no backups or persistent writes. Apply creates a private
verified Graph backup before writes and requires a verified source backup before
outbox acknowledgement. Unsupported backup support leaves deliveries pending.
Interrupted repair reports partial results; replay preserves committed identities.
See [Recovery](RECOVERY.md) for the exact backup/partial-failure policy.

## 8. Workspace and filesystem boundary

Every operation selects the exact explicit directory or current working directory,
without searching ancestors. Graph storage is bound to the registered workspace,
owner and database identity. The module must restrict its storage to its assigned
workspace, preserve private file/directory permissions, reject symlinks and unsafe
files, and validate its own schema and workspace binding. Graph does not authorize
arbitrary paths supplied by a module. Test only disposable workspaces. The shared
lock coordinates cooperating CLI operations; it is not isolation from an
unrestricted process running under the same operating-system identity.

## 9. CLI and JSON conventions

Commands below follow `cerebro graph [-d PATH|--directory PATH] COMMAND`.
The directory option belongs before the Graph subcommand. Help is human-readable;
command results are JSON. Success exits 0. Operational/argument errors exit 1.
Cancelled recoverable deletion exits 0 with `status="cancelled"`, `data=null`.
Warnings in maintenance data can accompany exit 0; `integrity="error"` exits 1.

Normal Graph envelope:

```json
{"status":"success","data":{},"error":null,"warnings":[]}
```

Operation exceptions produce the same envelope with `status="error"`, `data=null`
and `error={"code":"...","message":"..."}`, on stderr. Maintenance errors
retain the diagnostic report in stdout `data` and use `graph_integrity_failed`.
Existing parser errors use the compatibility shape
`{"status":"error","error":"...","message":"...","code":"invalid_arguments"}`
on stderr. Parse the appropriate stream; diagnostics are never prefixed into JSON.
Interactive confirmation prompts use stderr. Fields may be added, so consumers
must tolerate unknown keys; existing field meanings and documented commands remain.

Common response records:

- **Node**: `node_uid`, `module_key`, `entity_type`, `entity_uid`, `status`,
  `created_at`, `updated_at`, `deleted_at`; resolve adds `local_id`. Node states
  are `active`, `soft_deleted`, `unavailable`; deleted timestamps are nullable.
- **Type**: `name`, `symmetric`, `directed`, `builtin`, `created_at`.
  Engine 0.4.15 adds the optional `description` field (string or null).
- **Relationship**: `relationship_uid`, `source_node_uid`, `target_node_uid`,
  `relation_type`, `status`, `created_at`, `updated_at`, `deleted_at`, `symmetric`,
  `source`, `target`, `usable`. Each endpoint has `node_uid`, `module_key`,
  `entity_type`, `entity_uid`, `status`. Relationship states are `active` or
  `soft_deleted`, independent of effective endpoint states.
- **Module registration**: `module_name`, `module_schema_version`, `status`,
  `registered_at`, `updated_at`; states are `installed` or `unavailable`.
- **Maintenance**: `integrity` (`ok|warning|error`), `checks` grouped by `sqlite`,
  `schema`, `nodes`, `relationships`, `module_consistency`, `issues_found`, `issues`,
  `issues_truncated`, `inspected` counts (`nodes`, `relationships`,
  `module_entities`, `pending_events`). Issues have `code`, `severity`,
  `repairable` and relevant identity/details. Counts remain exact when arrays truncate.

| Command | Required arguments and optional arguments | Successful `data` |
| --- | --- | --- |
| `status` | None | Workspace/Graph status: `workspace_id`, `modules`, `nodes`, `relationships`, `relationship_types`, `module`, `available`, `initialized`, `database_id`, `profile_id`, `database`, `schema_version`, `supported_schema_version`, `migrations_valid`, `integrity` |
| `check` | None | Maintenance report plus available status fields, `schema_version`, `supported_schema_version`, `modules_count`, `modules_truncated` |
| `reconcile` | None | Maintenance report plus `mode="read_only"` |
| `repair` | Optional `--dry-run` or `--apply`, mutually exclusive; default dry-run | Maintenance report plus `mode`, `actions`, `applied`, `skipped`, `backups`; each array has `*_count`, `*_truncated` |
| `sync` | None | `modules` array of delivery results (`module_key`, `entities`, `acknowledged`) and `graph` status |
| `nodes list` | Optional `--module KEY`, `--entity-type TYPE`, `--status active|soft_deleted|unavailable|all` (default active) | Node array |
| `nodes get NODE_UID` | Graph node UID | Node |
| `nodes resolve REFERENCE` | Encoded universal entity reference | Node plus local ID |
| `types list` | None | Type array |
| `types get NAME` | Registered name (added in Engine 0.4.15) | Type |
| `types create NAME` | Name; optional `--symmetric` (default directed) and `--description TEXT` (added in Engine 0.4.15) | Type; same definition is idempotent |
| `relate create` | `--from REFERENCE_OR_NODE_UID --to REFERENCE_OR_NODE_UID --type NAME` | Relationship |
| `relations list` | Optional `--node REFERENCE_OR_NODE_UID`, `--type NAME`, `--include-inactive`, `--limit 1..500` (50), `--offset INTEGER>=0` (0) | Relationship array |
| `relations get RELATIONSHIP_UID` | Relationship UID; optional `--include-inactive` | Relationship |
| `relations delete RELATIONSHIP_UID` | Relationship UID; type `yes` at the local terminal unless already deleted | Retained soft-deleted Relationship, or cancellation envelope |
| `relations restore RELATIONSHIP_UID` | Relationship UID; endpoints must be active | Original Relationship with active state |
| `context` | `--node REFERENCE_OR_NODE_UID`; optional `--depth 0..5` (1), `--direction out|in|both` (both), `--type NAME`, `--limit 1..500` (50), `--include-inactive` | Bounded BFS result described below |

Context has `root`, `depth_requested`, `direction`, `relation_type`,
`include_inactive`, `nodes`, `relationships`, `limits`, `candidates_examined`,
`truncated`, `truncation_reasons`. Nodes add `stored_status` and shortest BFS
`distance`; edges add `directed`. `limits` has `nodes`, `relationships`,
`candidates`, `max_depth`. The node limit includes root. Truncation reasons are
`node_limit`, `relationship_limit`, `candidate_limit`; truncation is explicit
successful bounded output, not evidence of a complete connected component.
Read commands never initialize, migrate, synchronize or acknowledge deliveries.

## 10. Stable errors

Error identifiers are case-sensitive. Messages explain the incident and may
improve without changing the code. Existing differences between resolution and
relationship validation codes are retained for compatibility.

| Domain | Public identifiers and meaning |
| --- | --- |
| Declaration | `invalid_module_declaration`, `missing_graph_protocol`, `incompatible_graph_protocol` |
| Installation | `unknown_module`, `confirmation_required`, `workspace_not_registered`, `module_not_installed`, `module_install_failed`, `module_conflict`, `modified_module`, `invalid_module`, `unsafe_module`, `skills_path_mismatch`, `rollback_failed` |
| References | `invalid_entity_reference`, `graph_entity_type_unsupported`, `graph_entity_not_found`, `graph_module_unavailable`, `graph_resolution_unsupported`, `graph_sync_required`, `invalid_graph_entity` |
| Graph storage | `graph_not_initialized`, `graph_upgrade_required`, `graph_node_not_found`, `invalid_graph_status`, `invalid_graph_module`, `graph_profile_mismatch`, `graph_error` |
| Lifecycle/delivery | `graph_sync_pending`, `graph_entity_identity_conflict`, `graph_node_inactive` (reference resolution), `inactive_graph_node` (relationship/traversal checks), `module_unavailable` (relationship endpoint) |
| Relationships | `invalid_relationship_type`, `relationship_type_not_found`, `relationship_type_conflict`, `relationship_not_found`, `relationship_deleted`, `inactive_relationship`, `relationship_changed`, `invalid_pagination` |
| Traversal | `invalid_graph_depth`, `invalid_graph_direction`, `invalid_graph_limit`, `invalid_graph_filter` |
| Maintenance | `graph_integrity_failed`, `graph_backup_failed`, `repair_snapshot_changed`; structured issue codes distinguish causes |
| Arguments | `invalid_arguments` |

Maintenance issue codes include `MODULE_UNAVAILABLE`,
`MODULE_CONSISTENCY_UNVERIFIABLE`, `MODULE_AVAILABILITY_MISMATCH`,
`MISSING_MODULE_REGISTRATION`, `MISSING_GRAPH_NODE`, `STALE_GRAPH_REVISION`,
`LIFECYCLE_MISMATCH`, `PENDING_SYNC_EVENTS`, `MISSING_AUTHORITATIVE_ENTITY`,
`ENTITY_IDENTITY_CONFLICT`, `INVALID_MODULE_SNAPSHOT`, `SQLITE_INTEGRITY_FAILED`,
`REPAIR_BACKUP_FAILED`, `REPAIR_ACTION_FAILED` and
`REPAIR_REQUIRES_MANUAL_INTERVENTION`. An unavailable adapter is not an assertion
of corrupt domain storage. Filesystem and owning-module validation may return
their documented errors; protocol consumers must preserve unknown error codes
and never convert them into successful empty results.

## 11. Extension, deprecation and freeze policy

Within protocol major 1, required methods/capabilities, identity semantics,
ordinary soft deletion, reference syntax, existing command behavior and documented
JSON meanings remain compatible. Optional capabilities, additive JSON fields,
performance improvements and internal migrations may evolve independently.
Deprecation must be documented with a supported replacement and migration path;
it does not authorize removing v1 behavior from a host claiming v1 support.
Breaking changes require protocol v2 or an explicit supported compatibility layer.
Do not change existing Git tags. A release tag is separate from protocol freeze
and requires the project's release/approval procedure.

The reusable suite is `tests/protocol_v1/`; existing Graph, Contacts, Learning,
installation, workspace and migration tests remain regression evidence. The
reference module is test-only, explicitly enabled, and must integrate without
modifying Graph Core or appearing in normal discovery. Freeze requires the public
contract, reference module, lifecycle, recovery, compatibility, security, testing
and documentation gates, plus recorded independent acceptance. Local success alone
does not claim VM/Hermes review.

Explicitly unsupported: production example modules, public purge/hard delete,
automatic Trash cleanup, cross-workspace links, global storage, uncontrolled
plugin execution, embeddings/vector search, inference, automatic discovery or
strengthening, background services, coordinated multi-database restore and
unrestricted ownership of module domain data by Graph.

### Internal declarative record delivery

Declarative records use the same entity shape, authoritative reference
resolver, node registry and typed relationship constraints as built-in
modules. The internal record host composes the adapters and applies its
workspace-bound current grants to both endpoints. The protected publication
stores a verified source cut in REC-3 evidence. Source events at or below
that cut are excluded from pending delivery and retained for history and
receipt validation. A Graph image must be committed before its cut is
acknowledged. See [protected mutations](../RECOVERY_MUTATIONS_REC3.md) for
the commit, restart and historical restore boundaries.
