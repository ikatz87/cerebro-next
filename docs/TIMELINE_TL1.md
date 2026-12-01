# TL-1 Timeline and contextual operations: first implementation boundary

Status: **IMPLEMENTED, partial TL-1; independent acceptance pending**.
The creation/recovery boundary described below is historical TL-1 scope;
[TL-2](TIMELINE_TL2.md) now implements it on its separate task branch.
Baseline: `5546e567cf3ce0436abff35c3d759dceecf3395f`.
This is the explicitly approved Timeline freeze exception. Graph Protocol
**1.0.0 remains FROZEN**. Distribution development remains paused.

## Ownership and storage

Timeline 0.1.0 owns only Timelines, optional nested Branches, historical Events,
and their internal ownership in `.cerebro/timeline/timeline.sqlite3`.
The initial schema version is 1. Unsupported schemas are rejected, never reset.
Storage follows the existing Notes pattern: shared workspace lock, pinned
no-follow private paths, workspace/profile/owner binding, rollback journaling,
validated schema and installation integrity checks. Installation uses the shared
module authorization gate; installing Timeline enables no other domain module.

All three types use immutable UUIDv4 IDs, creation timestamps and canonical refs:
`timeline:timeline:UUID`, `timeline:branch:UUID`, `timeline:event:UUID`.
SQLite retains tombstones and prevents physical deletion and identity changes.
Every mutation commits its Graph outbox revision in the source transaction.
The public SDK adapter handles registration, resolution, reconciliation and
verified repair backups without changing Graph Core or the public protocol.

Timelines support active, paused, completed and cancelled statuses and optional
historical start/end dates. No start/end date is invented. Branches have no
lifecycle status. A Branch or Event cannot move to a different Timeline.
Branch moves reject cycles under the workspace lock. Hierarchies have no business
depth restriction; expensive traversal is bounded to 10,000 branches per Timeline.
Events attach directly to a Timeline or to one of its Branches. `occurred_at`
accepts historical `YYYY-MM-DD` dates or timezone-qualified ISO timestamps;
timestamps normalize to UTC, while dates retain date-only precision. Creation
and occurrence timestamps remain separate. Events are ordered by occurrence,
then ID; date-only records sort before timed records on the same date without
claiming a known time. Future events and invalid dates are rejected.

Deletion requires the current `updated_at` and refuses active children/events.
Delete or move contained records explicitly first. There is no cascade or purge.
Restore requires active owners/ancestors and preserves UUIDs and Graph nodes.
Retained Graph relationships become usable again when their endpoints are active;
explicitly deleted edges require separate Graph restoration. Renaming and moving
never change Graph identity. Deleting an edge never deletes either endpoint.

Other modules exclusively own their data. Timeline does not open their databases
or implement their CRUD. Explicit external edges remain in Graph. Internal
ownership is read from Timeline storage, never inferred from Graph edges.

## Public CLI

Use the installed Next workspace, or select a disposable workspace with
`cerebro-next timeline -d /absolute/workspace ...` in a source invocation.
Commands return the existing structured CLI success/error envelopes.

```sh
cerebro-next modules install timeline --yes
cerebro-next timeline create 'House renovation'
cerebro-next timeline create Bathroom --kind branch --timeline-id TIMELINE_UUID
cerebro-next timeline create Tiles --kind branch --timeline-id TIMELINE_UUID --parent-id BRANCH_UUID
cerebro-next timeline create 'Tiles purchased' --kind event --timeline-id TIMELINE_UUID --branch-id BRANCH_UUID --occurred-at 1998-05-03
cerebro-next timeline list
cerebro-next timeline search --kind all --query Tiles
cerebro-next timeline structure TIMELINE_UUID --output-budget 16384
cerebro-next timeline events TIMELINE_UUID --descendants --occurred-to 2001-12-31
cerebro-next timeline overview TIMELINE_UUID
cerebro-next timeline context BRANCH_UUID --descendants
cerebro-next timeline update BRANCH_UUID --changes '{"title":"Floor tiles","parent_id":null}'
cerebro-next timeline delete EVENT_UUID UPDATED_AT --yes
cerebro-next timeline restore EVENT_UUID
cerebro-next entity get timeline:event:EVENT_UUID
cerebro-next search --module timeline --query Tiles
```

`update --changes` accepts only registered editable fields; JSON null clears
optional fields. `--expected-updated-at` provides optimistic concurrency checks.
Installation never creates sample domain data. Placeholders above are not IDs.

## Retrieval

Organization is hierarchical; discovery is flat; retrieval is contextual.
`search --kind all` includes full contextual paths, canonical references and
compact metadata, without requiring hierarchy traversal. Literal search is
Unicode case-insensitive and does not use embeddings.
Path assembly is limited to 65,536 UTF-8 bytes per result; larger paths return an
explicit traversal-limit error. `structure` and `get` remain available without
assembling a full path.

`structure` returns Timeline metadata and flat Branch records with parent refs.
It omits event descriptions and external records. `limit` is 1..500 and `offset`
is 0..1,000,000. Every page reports `total`, `offset`, `next_offset`, `truncated`
and `budget_bytes`. A hierarchy page with `truncated=true` is never complete.

Budgets apply to compact UTF-8 JSON **data**, excluding CLI/Native/MCP envelopes,
and range from 2,048 to 262,144 bytes (default 16,384). If one complete item cannot
fit, the response retains the offset and reports `required_item_bytes`; increase
the budget. Records are never cut mid-item. A resource-limit or metadata-budget
error is explicit, rather than returning an apparently complete partial tree.
Offset pagination is a current snapshot, not a cursor across concurrent edits.

`events` returns chronological compact event metadata with optional inclusive
occurrence filters and `--recent`. Descendants default to false. For a Timeline,
false includes directly attached events only; for a Branch it includes that
Branch's events only. An Event selects itself. Descriptions require `get`.

`context` adds recent history and explicit external Graph edges. Each edge retains
its origin `source_ref`, direct/descendant provenance, relationship UID/type and
actual direction; no supplier/contractor/task semantics are inferred. Connected
summaries occur once in `entities`, keyed by the edge's `entity_key`. Unavailable
modules and unresolved records are distinguished. Resolution delegates to
registered adapters and the existing authorized canonical entity readers. Full
external records are never returned by this operation. Task status/completion
and Calendar time/date fields are included when supplied by their owning readers.
There is no arbitrary Graph neighborhood expansion.

Context checks at most 100 origin entities and 100 edges per origin. Larger scopes
return `timeline_traversal_limit`; select a smaller Branch or use explicit Graph
pagination. This boundary has no paginated source-scan cursor. Its relationship
page and `history` page have separate continuation metadata.

`overview` combines status, selected branch structure, historical count, recent
events and connected summaries. Descendants default to true. Each section shares
the requested total budget and reports its own continuation metadata; follow up
with `structure`, `events`, or `context` to continue the corresponding section.
It summarizes explicitly connected Tasks/Calendar entities only; it does not
search unrelated domain records or infer relevance from names.

## Shared contextual operations

`cerebro.application.context` is an application-layer dispatcher, independent of
Timeline. Trusted composition binds existing Contacts get/search operations;
no arbitrary operation name or shell dispatch is exposed. Context references may
come from any active available Graph entity in the selected workspace, so future
Projects/Assets integrations need no Timeline dependency.

The current reference integration enables **LINK** and conservative
**FIND-OR-LINK discovery with explicit selection** only:

```sh
cerebro-next context types
cerebro-next context contacts timeline:branch:BRANCH_UUID --mode find_or_link --query Marko
cerebro-next context contacts timeline:branch:BRANCH_UUID --entity-ref contacts:contact:CONTACT_ID
```

`context types` publishes registered dynamic types, direction and endpoint rules.
Default `RELATED_TO` is explicitly symmetric; a requested directed type preserves
context -> Contact. Context and Contact must be active, synchronized and available
in the same workspace. Both READ and WRITE grants are mandatory; context grants
no extra permissions. Identical active relationships return the existing edge.
A deleted logical edge requires explicit Graph restore, not implicit recreation.

Search delegates to registered Contacts discovery, returning at most 20 compact
candidates. Zero candidates returns `not_found`; multiple candidates return
`ambiguous`; one name candidate still returns `clarification_required`. No search
result is selected heuristically. Supplying the explicitly selected canonical
Contact reference authorizes identity selection and linking in the same call.
Insufficient query/reference information requests clarification without mutation.
Candidate previews identify clipped fields and possible candidate truncation.

No domain mutation occurs in these modes. On link failure, complete success is
never reported. If Graph's commit outcome is unknown, retry the identical LINK
request after verifying workspace state; Graph's durable unique edge makes this
retry idempotent. Nothing deletes or modifies the Contact as compensation.

## Native Tools, JSON Bridge and MCP

The production registry adds nine Timeline operations: `cerebro_timeline_create`,
`get`, `update`, `lifecycle`, `search`, `structure`, `events`, `context`, `overview`
(each with the same prefix). It also adds `cerebro_context_contacts` and
`cerebro_context_types`. All finite choices appear in JSON Schema enums.

```python
from cerebro.native_tools import Effect, NativeToolEngine

engine = NativeToolEngine("/absolute/workspace", allowed_effects=(Effect.READ, Effect.WRITE))
result = engine.execute("cerebro_context_contacts", {
    "context_ref": "timeline:branch:BRANCH_UUID",
    "entity_ref": "contacts:contact:CONTACT_ID",
    "mode": "link",
    "relation_type": "RELATED_TO",
})
```

The two contextual tools belong to the participating `contacts` group; the
reusable dispatcher remains outside the domain modules. This preserves existing
module/tool-group composition without introducing a synthetic installable module.
Select the `timeline` and `contacts` groups through the existing JSON Bridge
discovery/execute protocol. Existing tool-definition revisions remain in force.
MCP uses the same registry and operation authorization:

```sh
cerebro-next mcp serve --module timeline --module contacts --allow-write
```

Without `--allow-write`, MCP exposes read tools and rejects direct write calls.
Module installation remains a separate explicit CLI operation. Existing
non-contextual operations retain their schemas and domain semantics.

## Failure recovery and remaining TL-1 work

Timeline source writes that commit before a synchronization failure return
`committed_pending_sync` with their canonical identity. Run `cerebro-next graph sync`,
then retrieve that reference. Never recreate the entity to recover synchronization.
The source outbox is durable and revision acknowledgements are conditional.

**Contextual CREATE and FIND-OR-CREATE are not implemented or advertised.**
Contacts' existing `create_contact` has no caller request ID and its post-commit
`graph_sync_pending` exception carries no safely returned committed ID. An outer
coordinator journal alone cannot close the crash window between the Contact
commit and recording its result. Ordinary separate SQLite transactions do not
provide cross-database atomicity. Name matching is not a recovery mechanism.

The smallest reliable next boundary is:

1. Extend the existing Contacts create operation with an optional request ID and
   a unique request fingerprint/result stored **in the Contact source transaction**.
   Replay returns the original identity; conflicting arguments are rejected.
   Include the committed identity on pending-sync outcomes, preserving explicit
   create semantics and the existing non-contextual duplicate policy.
2. Add a protected workspace-bound application intent journal before delegation,
   recording context, type, mode, request fingerprint and domain request ID.
   Reauthorize recovery; replay the registered creation operation to recover the
   same identity, then retry the idempotent Graph link. Expose incomplete results
   and explicit recovery without deleting successful domain mutations.
3. Add domain-owned reliable identity discovery/confirmation for automatic reuse;
   never equate a name match with identity. Test interruption at every commit
   boundary and concurrent request replays across all three public interfaces.

No scheduler, daemon, external transaction service or Graph Protocol change is
required for that proposal. It is documented work, not delivered capability.
Automatic reliable field-based FIND-OR-LINK selection, contextual creation/replay,
broader context scan pagination, and independent functional acceptance remain
open. No contextual creation support is claimed for any other module.
