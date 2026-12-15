# Graph Relationships Engine (0.4.2)

Retained by 0.4.3; bounded context queries are documented in [Traversal](TRAVERSAL.md).

Modules own domain data. Graph owns workspace-local identities and connections.
Core integrates modules through explicit adapters. Neither a module nor Graph
relationship storage needs knowledge of another module's business schema.

## Identity and universal resolution

Three identifiers serve different purposes:

| Identity | Owner | Example | Use |
| --- | --- | --- | --- |
| local ID | module | Contacts integer `15`, future opaque string `item-a` | Human/agent reference within that module |
| entity UID | module | immutable Contacts 128-bit hex UID | Stable external entity identity, including after restore |
| node UID | Graph | random 128-bit hex UID | Stable relationship endpoint within one workspace |

`cerebro graph nodes get <node_uid>` still accepts the Graph UID. Numeric contact
IDs are not Graph node UIDs. The new read-only command is:

```sh
cerebro graph nodes resolve contacts:person:15
```

Contacts accepts `person` as an adapter alias for its existing canonical `contact`
type. `contacts:contact:15` resolves to exactly the same node. Existing Graph
`entity_type` values and stable UIDs are not renamed or duplicated. Successful
responses retain the Graph JSON envelope (`status`, `data`, `error`, `warnings`):

```json
{
  "status": "success",
  "data": {
    "node_uid": "<Graph UID>",
    "module_key": "contacts",
    "entity_type": "contact",
    "entity_uid": "<module UID>",
    "local_id": 15,
    "status": "active",
    "created_at": "<source timestamp>",
    "updated_at": "<source timestamp>",
    "deleted_at": null
  },
  "error": null,
  "warnings": []
}
```

### Reference syntax

A reference has exactly three colon-separated segments: `module:type:local_id`.
Module and type keys match `[a-z][a-z0-9_]{0,63}`. An encoded local ID contains
ASCII letters/digits or `._~@+-`; other characters must be UTF-8 percent-encoded.
Percent escapes must contain two hexadecimal digits. Decoding is strict UTF-8,
once only; `+` remains a literal plus, not a space. The decoded identifier is
nonempty, at most 512 characters and contains no ASCII control characters/DEL;
the complete reference is at most 6144 characters.

For example, a future adapter can resolve
`shopping:item:opaque%2Fkey%3A%CE%B1` to the opaque ID `opaque/key:α`.
This string is passed as data to the owning adapter, never interpreted as a file
path or SQL. Contacts separately requires a positive decimal SQLite integer
without leading zeros, up to 9223372036854775807. A name is never an ID lookup.

The resolver checks module availability, delegates a targeted local-ID lookup,
obtains the authoritative entity UID and uses the existing Graph identity index.
It does not scan all nodes, create registrations, migrate databases or drain an
outbox. A source record without a corresponding current Graph registration returns
`graph_sync_required` with an explicit `cerebro graph sync` suggestion. Unknown
entities return `graph_entity_not_found`; unavailable modules return
`graph_module_unavailable`; unsupported types return `graph_entity_type_unsupported`.
A module without an entity resolver returns `graph_resolution_unsupported`.
Malformed references return `invalid_entity_reference`. All failures exit 1.

Contacts resolver access uses the existing pinned workspace boundary, `mode=ro`,
`query_only=ON` and exact schema/profile/integrity validation. WAL headers are
rejected before SQLite can create sidecars. Resolution cannot silently upgrade
an older Contacts schema; authorized install/reinstall performs upgrades.

Learning still has only infrastructure metadata, not persistent topics/concepts.
`learning:topic:42` therefore fails clearly. This phase adds no Learning domain
model or production Shopping module. Cross-module integration is exercised by a
real disposable SQLite test adapter with opaque IDs.

## Relationship schema and migration

Graph schema **3** adds these objects without rebuilding nodes or module storage:

- `graph_relationship_types`: immutable `name` primary key, `symmetric` boolean,
  `builtin` boolean and `created_at`.
- `graph_relationships`: `relationship_uid` primary key, `source_node_uid` and
  `target_node_uid` foreign keys to Graph nodes, `relation_type` foreign key,
  `status`, `created_at`, `updated_at` and nullable `deleted_at`.
- A UNIQUE constraint on `(source_node_uid, relation_type, target_node_uid)` across
  active and soft-deleted rows, plus source/type/status and target/type/status
  indexes. Both direct incoming and outgoing queries are supported.
- CHECK constraints couple relationship status and tombstone. Immutable-identity
  triggers protect UID, endpoints, type and original creation time. Retention
  triggers prevent physical relationship/type deletion. Type definitions cannot
  change after registration. A symmetric-endpoint trigger enforces canonical order.

Relationships receive random `uuid4().hex` UIDs and UTC timestamps following the
existing Graph conventions. There is no domain record cache on an edge.
`strength`, `confidence`, activation counts and reinforcement are not stored;
future metadata can be added through another versioned migration.

Graph schema **4** adds a nullable `description` column to
`graph_relationship_types`. The upgrade preserves existing type definitions,
relationships, node and relationship UIDs, timestamps, and Trash state. The
existing type immutability trigger also covers the new column.

Fresh initialization and upgrades use the shared transactional migration
machinery with SQLite integrity and foreign key checks. The new migration
is additive and does not require a destructive-migration backup. Run
`cerebro graph -d WORKSPACE sync` with Engine 0.4.15 to upgrade a workspace
explicitly. Installing or reinstalling a Graph-participating module can also
apply the upgrade.
Read-only commands and relationship writes require the current schema. An older
engine that supports only schema 3 cannot open an upgraded Graph database.

## Type registry and direction

Names match `[A-Z][A-Z0-9_]{0,63}` and are case-sensitive.

| Built-in type | Semantics |
| --- | --- |
| RELATED_TO | symmetric |
| KNOWS | symmetric |
| TEACHES | directed, source → target |
| MENTORS | directed, source → target |
| PART_OF | directed, source → target |
| DEPENDS_ON | directed, source → target |
| USES | directed, source → target |
| OWNS | directed, source → target |
| ASSIGNED_TO | directed, source → target |
| PURCHASED_FOR | directed, source → target |

For symmetric types, endpoints are stored in lexical node-UID order. Reverse
creation resolves to the same row; stored source/target order does not imply a
direction. For directed types, the reverse direction is a different relationship.
Different types between the same endpoints remain independent. Self-links are
allowed and obey the same uniqueness/lifecycle rules.

```sh
cerebro graph types list
cerebro graph types get OWNS
cerebro graph types create COLLABORATES_WITH --symmetric
cerebro graph types create RECOMMENDED --description "The source recommended the target as a mentor."
cerebro graph types get RECOMMENDED
cerebro graph relate create --from contacts:contact:15 --to contacts:contact:27 --type RECOMMENDED
cerebro graph relations list --type RECOMMENDED
cerebro graph context --node contacts:contact:15 --direction out --type RECOMMENDED
```

Replace `15` and `27` with existing contact IDs in the selected workspace. List
the available types before deciding whether to register a new one. For example,
`OWNS` already expresses ownership. A valid but unregistered name returns
`relationship_type_not_found`, with the command to register that name.

Custom types default to directed. An optional description explains what the
source does or means in relation to the target. Descriptions are trimmed and
must have 1 to 1000 characters when supplied. The `description` field in the
JSON response is `null` when absent. The workspace-local registry uses the
symbolic name as its key and records the original creation timestamp.

Re-registering a name with the same symmetry and omitting the description or
supplying the existing description returns the existing definition. Supplying
a different description or symmetry returns `relationship_type_conflict`.
Repeat `--symmetric` when registering an existing symmetric type. For example,
use `types create KNOWS --symmetric`. Registered types are immutable.

### Directory relationships

An explicitly confirmed directory initialization adds two directed definitions.
Their names and meanings are checked before any definition is inserted. A
conflicting existing definition requires an owner decision. The Graph SQLite
schema and Protocol 1.0.0 stay compatible.

| Type | Source | Target | Public writer |
| --- | --- | --- | --- |
| EMPLOYS | `companies:company:UUID` | `contacts:contact:ID` | `cerebro organizations employ` |
| HAS_BRANCH_AT | `companies:company:UUID` | `places:place:UUID` | `cerebro organizations branch-link` |

Both endpoints must belong to this workspace, be active and be authorized.
The branch writer reserves a UID and a unique organization/Place pair before
publishing the edge. A pending edge is absent from active queries and appears
as unusable in authorized history. Resume the same pair after inspecting state.
The organization owns local branch channels, working hours and label. Graph
stores the endpoint identities. The Place owns the address and city.

Use `organizations link-lifecycle COMPANY_ID UID TYPE end --yes` or
`restore` with the same UID. A change of employer ends the chosen old link
and links the existing person to the new employer. Other employments and
native Contact relationships keep their identities. Other user-defined types
follow the existing generic discovery and explicit linking rules.

## Create, inspect and paginate

```sh
cerebro graph relate create \
  --from contacts:person:15 --to contacts:person:27 --type KNOWS

# Either endpoint may instead be a stable Graph node UID:
cerebro graph relate create \
  --from <node_uid> --to contacts:person:27 --type MENTORS

cerebro graph relations list
cerebro graph relations list --node contacts:person:15 --type MENTORS
cerebro graph relations list --node <node_uid> --limit 50 --offset 0
cerebro graph relations get <relationship_uid>
cerebro graph check
```

Both endpoints are resolved through authoritative adapters before creation,
including a direct node UID: its stable entity UID is looked up in the owning
module. An adapter returning a different UID/type is rejected with
`invalid_graph_entity`. Active Graph status alone cannot bypass a pending source
tombstone. Endpoint resolution and Graph writing share the workspace lock.
Neither the resolver nor a relationship command writes another module's database.

Repeated creation of the same active logical relationship returns the same row
and timestamps without an update. Creating an explicitly soft-deleted relationship
returns `relationship_deleted` and suggests restoration; it never silently restores
or replaces its UID. Unknown types/nodes fail rather than being invented.

Responses contain `relationship_uid`, endpoint UIDs, `relation_type`, stored
`status`, timestamps, `symmetric`, minimal nested `source`/`target` identity/status
metadata and `usable`. Full Contacts/Learning records are not returned.
Lists are deterministic by creation time and relationship UID. Default limit is
50; valid limits are 1..500 and offsets are nonnegative SQLite integers (at most 9223372036854775807). An empty page succeeds.
Filtering for a node covers both its incoming and outgoing relationships.

Normal CLI list/get checks authoritative endpoint lifecycle through a per-operation
cached adapter callback supplied to Graph Core. A committed source soft-delete
whose Graph delivery failed is therefore hidden immediately, before reconciliation.
Filtering happens before offset/limit, so hidden rows do not consume page slots.
A missing source entity becomes effectively unavailable. A source validation error
fails the query clearly, never presents an unreadable source as usable. Source
restoration cannot reactivate an inactive Graph registration until synchronization
catches up. Querying is read-only throughout. Low-level Graph storage APIs can
inspect the Graph snapshot alone; callers requiring current source guarantees must
supply the same `node_status` verifier used by CLI composition.

## Lifecycle, history and confirmations

Stored relationship status is `active` or `soft_deleted`. `usable` is true only
when the relationship is active and both effective endpoint statuses are active.

- Entity soft-delete preserves the relationship row/UID and hides it from normal
  queries. Entity restore plus synchronization makes the same row usable again.
- Module uninstall marks its nodes unavailable and preserves all relationships.
  Incomplete/disabled installation inventory also fails closed after interrupted
  lifecycle changes. Reinstall with preserved data restores original node and
  relationship identities, deriving source Trash state rather than assuming active.
- Explicit relationship deletion writes its tombstone, preserving endpoints and UID.
  Entity restoration never restores an explicitly deleted relationship.
- Relationship restore requires both authoritative entities and Graph registrations
  to be active. It clears only that relationship's tombstone, retains its UID and
  original creation time. Repeated delete/restore is idempotent.
- No permanent deletion, uninstall purge or automatic mass cleanup is implemented.

```sh
cerebro graph relations list --include-inactive
cerebro graph relations get <relationship_uid> --include-inactive
cerebro graph relations delete <relationship_uid>
cerebro graph relations restore <relationship_uid>
```

`--include-inactive` explicitly includes preserved unavailable, inactive-endpoint
and deleted relationships. When a module is uninstalled, use the saved **node UID**
for historical `--node` filtering: resolving its module-local reference correctly
reports that the module is unavailable. Known unusable relationship UIDs without
the history flag return `inactive_relationship`.

Relationship deletion uses the existing recoverable-deletion confirmation:
`y`, `Y`, `yes` or `YES`. No input returns `confirmation_required` without a write;
other input cancels with exit 0. A stale preview is rejected. Already deleted
relationships return their retained row without another prompt/write. Restoration
requires no deletion confirmation, matching Contacts restore conventions.

Contacts confirmation is unchanged: **Contacts delete uses y/yes, not DELETE**.
Module uninstall continues using its existing **DELETE** confirmation. Likewise,
`nodes get` continues using Graph UIDs, not local numeric IDs. A prior external
report's contrary assumptions were not treated as defects; these actual contracts
are covered by independent local workflow tests.

## Workspace and module extension boundaries

All storage stays at `<selected-workspace>/.cerebro/graph.sqlite3`. No global Graph,
cross-workspace lookup, unrelated directory search, module-to-module dependency,
network service or background daemon is added. Graph FK checks and targeted node
lookups reject UIDs absent from the selected workspace. Existing canonical path,
owner/private permissions, registration identity and pinned directory checks apply.
Reference strings never select files. External values are bound SQL parameters.
The inherited boundary excludes hostile processes sharing the same OS identity;
cooperating CLI commands serialize through the existing workspace lock.

Future modules retain the [Entity Protocol](ENTITY_PROTOCOL.md). Resolution is an
optional additional standard interface; existing synchronization adapters remain
valid for registration. Relationship CLI participation additionally requires both
read-only resolution methods, so a direct node UID cannot bypass source checks.
A resolver supplies read-only methods returning `ResolvedEntity(Entity(...),
local_id)` or None. For example, inside an owning module with a TEXT primary key:

```python
from cerebro.core.graph.protocol import Entity, ResolvedEntity


class ShoppingResolver:
    def resolve_local(self, root, entity_type, local_id):
        # The module validates entity_type and its private database/identity.
        with open_validated_items_read_only(root) as db:
            row = db.execute(
                "SELECT local_id, uid, created_at, updated_at, deleted_at "
                "FROM items WHERE local_id=?", (local_id,),
            ).fetchone()
            if row is None:
                return None
            return ResolvedEntity(
                Entity("item", row["uid"], row["created_at"],
                       row["updated_at"], row["deleted_at"]), row["local_id"],
            )

    def resolve_uid(self, root, entity_type, entity_uid):
        # Same validation/serialization, targeted WHERE uid=? lookup.
        ...
```

`open_validated_items_read_only` is illustrative module-owned functionality.
Register this resolver in `cerebro.modules.graph_adapters.entity_resolvers()` and
integrate its installation/outbox adapter using the shared module lifecycle. Graph
Core and Contacts need no modifications. Include current module availability in
composition; do not fabricate installed state. Tests `graph_fixtures.py`,
`test_graph_resolution.py` and `test_graph_relationships_cli.py` demonstrate real
SQLite cross-module linking with opaque local IDs without production model changes.

## Limits and future work

No inference, discovery, embeddings, weights/reinforcement, temporal decay,
confidence scoring, visualization, global Graph or cross-workspace links are added.
Queries cover direct neighbors only; recursive context/traversal is deferred.
Source lifecycle verification caches each endpoint per query but still incurs
module schema/integrity checks. Full 0.4.1 reconciliation remains O(N) per write;
large workspaces may need measured batching/pagination optimizations later.
Offset pagination is not a cursor or a snapshot across separate CLI invocations.
Cross-file backups/restores are explicit, not an atomic multi-database operation.

The 0.4.1 Graph snapshot limitation is closed for normal **relationship CLI**
queries/create/restore by read-only source verification; ordinary `nodes list/get`
retain their documented cached-state semantics. No stable 0.4.1 identifier or
Contacts confirmation was changed. Exact regression failures, local candidate,
SHA-256 and user-run VM instructions are recorded in `REAL_TEST.txt`. Local agent
reviews and modeled installer tests do not constitute VM or Hermes acceptance.
