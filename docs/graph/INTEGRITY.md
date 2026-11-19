# Graph Integrity & Recovery (0.4.4)

Modules own authoritative domain records. Graph owns workspace-local node
identities and relationships. Maintenance compares these two sources without
moving ownership into Graph. Graph schema remains **3**, Contacts **8**, Learning
**1**. Existing migrations, identities and public relationship interfaces remain
compatible. See [recovery](RECOVERY.md) for application and interruption behavior.

## Integrity layers

| Layer | What can be verified |
| --- | --- |
| Database | SQLite structural integrity, required tables, known schema/history and workspace identity |
| Graph | Node identities/lifecycle, logical duplicates, module references, relationship endpoints/types/lifecycle and duplicate active relationships |
| Module consistency | Available authoritative snapshots versus Graph registrations, source lifecycle/timestamps, availability metadata and durable pending deliveries |

An unavailable module is not SQLite corruption. Its identities and links are
retained, but domain consistency cannot be verified until a valid source becomes
available. An adapter failure must never be treated as an empty successful source
snapshot. Unknown schema or arbitrary corruption requires manual intervention;
maintenance does not reset databases or guess migrations.

```sh
cerebro graph -d /canonical/workspace check
cerebro graph -d /canonical/workspace reconcile
cerebro graph -d /canonical/workspace repair --dry-run
cerebro graph -d /canonical/workspace repair --apply
```

`check`, `reconcile` and dry-run never initialize, migrate, synchronize or
acknowledge events. `reconcile` reports differences; it does not imply that a
registration or correction has been applied. Repair defaults to dry-run. Only
explicit `--apply` authorizes persistent repair.

The existing JSON envelope remains `status`, `data`, `error`, `warnings`.
Diagnostics carry stable issue codes, severity and repairability rather than
requiring agents to parse prose. Structural/Graph failures and check execution
failures produce a nonzero exit status. A module warning alone does not make
the command fail. Inspect the diagnostic integrity result and issue list even
when the envelope reports successful execution.

Diagnostic `data` includes `integrity` (`ok`, `warning`, `error`), per-layer
`checks`, `issues_found`, bounded `issues`, `issues_truncated` and `inspected`
counts for nodes, relationships, module entities and pending events. A check
that could not run is `not_checked`, never implicitly `ok`. Each issue
has `code`, `severity`, `repairable` and applicable identity details. Codes such
as `MISSING_GRAPH_TABLE`, `DUPLICATE_LOGICAL_ENTITY`,
`BROKEN_RELATIONSHIP_REFERENCE` and `INVALID_NODE_LIFECYCLE` identify separate
failure classes without returning domain content.

## Reconciliation algorithm

1. Hold the existing workspace lock and validate Graph identity/schema.
2. Read module availability through the shared installation inventory.
3. Ask each available registered adapter for one validated complete read-only
   snapshot, including soft-deleted entities and durable pending revisions.
4. Compare `(module_key, entity_type, entity_uid)` with Graph registrations.
   Identify missing nodes, differing lifecycle metadata, conflicting original
   creation times, missing authoritative entities and stale module metadata.
5. Return deterministic bounded details and total inspection/issue counts.

The maintenance adapter extension is `read_session(root)`. The ordinary
`EntitySession` snapshot/outbox contract remains the integration mechanism;
maintenance does not introduce a competing event store. Adapters without safe
read-only access cannot establish source consistency. Graph Core imports no
Contacts-specific database schema. Learning currently contributes infrastructure
validation and an empty entity snapshot, not a new domain model.

A Graph node absent from a source snapshot is a diagnostic, not permission to
delete it. Possible causes include an interrupted migration, damaged/restored
source, out-of-band removal or an incomplete integration. Investigate the source
and its backups before choosing a recovery action. Missing identity and original
creation-time conflicts must not be silently overwritten.

## Operational cost and bounds

Explicit maintenance permits full scans; ordinary queries retain existing
behavior. SQL and identity-set checks detect structural/reference/duplicate
problems, while authoritative
comparison uses one source snapshot per module rather than per-node lookups.
Reports bound issue/action detail and expose truncation and total counts.
Module/action/backup arrays use `*_count` and `*_truncated`; trimming report
detail does not stop repair execution. Malformed SQLite binary values are
represented by type/length descriptors, without returning raw binary content. A
truncated report does not establish that omitted issues are absent.

Full source comparison requires memory proportional to the module snapshot and
Graph identities being compared. It is not a constant-memory or background
indexing system. Source validation and SQLite checks also contribute to runtime.
Synthetic observations are evidence for their test dataset only; current local
measurements and VM acceptance instructions belong in `REAL_TEST.txt`.

See [the entity protocol](ENTITY_PROTOCOL.md), [relationships](RELATIONSHIPS.md)
and [traversal](TRAVERSAL.md) for existing identity/query contracts. Permanent
deletion remains unavailable; [purge design](PURGE_DESIGN.md) is a proposal only.
