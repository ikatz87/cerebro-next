# Graph Traversal & Context Engine (0.4.3)

Graph navigates registered workspace identities without importing module schemas.
Modules continue to own domain records. Graph schema remains **3**, Contacts **8**,
Learning **1**; no migration, identity change or new production module is needed.
See [relationships](RELATIONSHIPS.md) for types, retention and authoritative
lifecycle verification, and [entity protocol](ENTITY_PROTOCOL.md) for adapters.

## CLI

```sh
cerebro graph context --node contacts:contact:15 --depth 2 --limit 50
cerebro graph context --node contacts:person:15 --type KNOWS --direction both
cerebro graph -d /canonical/workspace context --node <node_uid> --direction in
cerebro graph context --node <node_uid> --depth 0
cerebro graph context --node <node_uid> --include-inactive --depth 2
```

`--node` accepts a stable workspace-local Graph UID or an existing universal
`module:type:local_id` reference. The existing strict resolver handles references,
including opaque percent-encoded IDs. Contacts `person` remains an alias for
`contact`. Learning has no domain entities to resolve. `nodes get <node_uid>` and
existing y/yes confirmations are unchanged.

Defaults: depth **1**, direction **both**, node limit **50**, active information.
Depth **0** returns only the root; depth **N** discovers nodes up to N hops away.
CLI depth is 0..5. `--type` selects one registered, case-sensitive relationship
type at every hop. Unknown and malformed types fail explicitly.

## Architecture and algorithm

- `traversal.traverse`: reusable bounded BFS, Graph storage only.
- `relationship_queries`: shared indexed SQL, read-only transaction, type lookup
  and relationship lifecycle serialization, also used by existing relationship APIs.
- `cli_context`: resolver, availability and authoritative lifecycle composition.
- `resolver.source_lifecycle`: existing per-operation cached module verifier.

The root starts at distance zero. A FIFO queue expands each admitted node once,
only at distances smaller than the requested depth. Each discovered identity is
returned once with its shortest hop distance. Distinct valid relationships retain
their own UIDs even between already visited endpoints. Cycles and self-links
terminate. Relationships are those examined from expanded nodes whose endpoints
are both admitted; this is an **explored subgraph**, not an induced subgraph of
all returned nodes. Edges exclusively between depth-boundary nodes are not queried.
Depth zero therefore returns no edges, including self-links.

For each expansion, outgoing adjacency is examined before incoming adjacency;
within each scan the order is type, stored status, insertion order (SQLite rowid).
Existing endpoint indexes support this order without sorting all edges. BFS
admission is deterministic for an unchanged database snapshot. Final nodes sort
by `(distance, node_uid)`; final relationships sort by `relationship_uid`.

Directed types traverse source → target for `out`, target → source for `in`, and
either way for `both`. The returned stored endpoints are never reversed. Symmetric
types traverse both ways for **every** direction option; their lexical endpoint
storage order does not imply direction. Each edge exposes both `symmetric` and
`directed` booleans.

## Lifecycle and read-only guarantees

Normal context includes only active nodes, active edges and available installed
modules. A module-neutral verifier detects authoritative source tombstones or
missing entities even if Graph synchronization is pending. Source validation
errors fail the whole operation; they never produce a partially successful JSON
response. A restored source cannot reactivate a stale inactive Graph node.

`--include-inactive` traverses retained inactive nodes and relationships as well.
Every node includes effective `status` and `stored_status`; every edge retains
its own stored `status`, tombstone, effective endpoint statuses and `usable`.
An active stored edge with an inactive endpoint is **not usable**. History is
inspection, not a claim that an old connection is currently valid. Pending source
tombstones may change effective status without updating cached node timestamps;
those timestamps and `deleted_at` remain Graph snapshot metadata.

An inactive root fails with `inactive_graph_node` unless history was requested.
Use a retained **Graph UID** for historical roots in unavailable modules. A local
reference still requires its owning resolver; stale registrations can return
`graph_sync_required`, and unavailable modules return `graph_module_unavailable`.
No context query registers, synchronizes, migrates, restores or writes data.

## Bounds and partial results

`--limit` counts **nodes, including the root**, and accepts 1..500. Independent
caps are **5,000 returned relationships** and **20,000 adjacency candidates**.
The candidate budget counts examined rows, including duplicate encounters and
lifecycle-filtered rows, across both endpoint scans. SQL cursors stream bounded
results; a single lookahead detects an unfinished scan without source resolution.
BFS stops at edge/candidate exhaustion; node exhaustion skips undiscoverable
endpoints while still retaining encountered edges between admitted nodes.

`truncated` is true only if an eligible node/edge was omitted, or the candidate
budget prevented completing the scan. `truncation_reasons` contains `node_limit`,
`relationship_limit` and/or `candidate_limit`. Candidate exhaustion means the
query cannot prove completeness; remaining rows might all be duplicates/inactive.
Merely reaching exact node/edge capacity is not truncation. The requested depth
is an intentional radius, so deeper nodes alone do not imply truncation.

All returned edges have both endpoints in `nodes`. A newly admitted nonroot node
always has its discovery edge. A truncated result is an explicitly partial
explored subgraph; neither an omitted node count nor an exhaustive neighborhood
is claimed. Limits apply during execution, rather than after collecting a graph.

## JSON and errors

The existing envelope is preserved: `status`, `data`, `error`, `warnings`.
Successful `data` contains:

| Field | Meaning |
| --- | --- |
| root | Minimal Graph identity/lifecycle metadata and distance 0 |
| depth_requested, direction, relation_type, include_inactive | Applied query |
| nodes | Unique identity/lifecycle metadata and hop distances |
| relationships | Existing relationship metadata, endpoint identity/status, usability and direction |
| limits | Node, edge, candidate and depth bounds |
| candidates_examined | Work performed against adjacency rows |
| truncated, truncation_reasons | Explicit partial-result policy |

Domain records and names are not returned. JSON uses the existing serializer and
escaping. Operational and CLI validation failures exit 1 with the normal error
envelope. CLI argument parsing retains the shared flat `error`/`message`/`code`
format. API option errors include `invalid_graph_depth`, `invalid_graph_direction`,
`invalid_graph_limit`, `invalid_graph_filter`; existing resolver/type/storage error
codes are retained. Missing UIDs return `graph_node_not_found`. CLI range errors
use the shared `invalid_arguments` convention.

## API surface and future modules

Use `cerebro.core.graph.traversal.traverse(root, node_uid, ...)` for registered
identities. Supply a verified `available_modules` set when composing a new module
and a `node_status(node)` callback for current authoritative guarantees. Without
that callback, the low-level API deliberately reads Graph snapshot lifecycle plus
module availability. The callback returns active, soft_deleted or unavailable;
source failures must raise. CLI always supplies the existing cached verifier.

Internal callers can lower node/edge/candidate caps and configure `max_depth`
(default 5, hard maximum 10); CLI exposes no safety-cap override. Future modules
implement the existing entity/resolver protocol and register adapters in the
composition layer; no traversal change is needed. Graph never opens a module's
database itself. Optional small display enrichment can be added **after** traversal
through adapters; it is deferred, and full records are not cached in Graph.

## Performance and limitations

Adjacency uses the existing source/type/status and target/type/status indexes;
node and type lookups use primary/unique keys. No schema or index was added.
Memory is bounded by admitted nodes, returned edges and the candidate-bounded
lifecycle cache. SQLite native allocations are separate from Python heap metrics.

Inherited exact schema, workspace and full SQLite/FK integrity validation still
runs before traversal and scales with database size. A context command can also
resolve/validate its root separately. Authoritative adapters currently perform
individual validated UID lookups; this can dominate CLI time in large Contacts
sources. No bulk domain adapter, validation weakening or synchronization is added.
The execution cap bounds adjacency work, not the cost of inherited integrity
validation or an adapter call. Workspace locking and one Graph read transaction
provide cooperating-CLI consistency, not cross-database atomicity against external
writers. No pagination cursor, ranking or cross-workspace links are provided.

Run reproducible synthetic 1,000/10,000 and 10,000/100,000 node/edge checks with:

```sh
.venv/bin/python -m pytest -q -s tests/test_graph_traversal_performance.py
```

These measure Graph validation plus BFS and Python allocation peak, without
module source verification. Timings are observations, not production guarantees.
See REAL_TEST.txt for this candidate's actual measurements and regression results.
