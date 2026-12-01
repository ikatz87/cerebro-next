# TL-2 contextual Contacts creation and durable recovery

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Task branch: `feature/tl2-durable-context`; integration into develop requires owner
approval. VM, Hermes and ARM64 hardware acceptance remains deferred to consolidated
pre-Alpha acceptance. A6 has not started. Timeline remains excluded from the
accepted default production module set. Graph Protocol 1.0.0, the Timeline domain
model/schema/identities and Hermes Native Tools assets remain unchanged.

## Public contextual operations

The existing `cerebro_context_contacts` MCP/application operation and
`context contacts` CLI gain two additive modes. Existing LINK and FIND-OR-LINK
capabilities and defaults remain compatible. Both READ and WRITE authorization
are required, including on replay. Modules and context must be available in the
selected workspace; persistent binding policy still controls each MCP operation.
The existing A3 policy classifies contextual Contacts as Graph-wide: a persistent
binding must explicitly cover all currently active modules. A narrower binding
cannot discover/execute it, even with Contacts and Timeline grants. `--module all`
records the current concrete module list; it does not authorize future modules.
No grant is expanded implicitly.

| Mode | Required arguments | Behavior |
| --- | --- | --- |
| `link` | `context_ref`, selected `entity_ref` | Link existing entities; omit query and creation fields. |
| `find_or_link` | `context_ref`, `query` | Return candidates. Select via `link`, supplying entity_ref and omitting query. Existing explicitly selected find_or_link calls remain supported. |
| `create` | `context_ref`, `request_id`, `name` | Explicitly create using Contacts rules, then link. No query/entity_ref. |
| `find_or_create` | `context_ref`, `request_id`, `name` | Search using query, or name when query is omitted. Create only with zero candidates. Any candidate requires explicit selection via LINK. |

Creation accepts the existing Contacts creation fields. CLI offers common
`--name`, `--surname`, `--phone`, `--email` options and `--fields-json` for other
Contact fields. JSON cannot replace context, mode or request controls.

```sh
cerebro-next context contacts timeline:branch:BRANCH_UUID --mode create --request-id client-create-001 --name Marko --surname Petrovic
cerebro-next context contacts timeline:branch:BRANCH_UUID --mode find_or_create --request-id client-find-002 --name Ana --fields-json '{"city":"Niš"}'
cerebro-next context contacts timeline:branch:BRANCH_UUID --mode find_or_link --query Marko
cerebro-next context contacts timeline:branch:BRANCH_UUID --mode link --entity-ref contacts:contact:CONTACT_ID
```

Request IDs are caller-generated ASCII letters/digits plus `_.:-`, start with a
letter/digit and contain 1..128 characters. Retain the ID and exact arguments.
IDs are bound within a Contacts workspace, including discovery-only
FIND-OR-CREATE calls. Changed context, relation type, mode, query or normalized
Contact arguments with the same ID return `request_conflict` without creation.
Selection is a separate idempotent LINK operation, without request_id or creation
fields. An explicit new CREATE with a new ID retains Contacts' existing duplicate
policy; equal names are permitted and never treated as proof of identity.

## Source transaction and Graph recovery

Contacts schema 9 adds a small request ledger. Known schemas migrate with the
existing protected backup/validation path; v8 migration preserves Contacts rows,
entity UIDs and Graph relationships. Timeline schema remains 1. An older
application that cannot read Contacts schema 9 must fail closed; application
rollback does not downgrade databases. Back up before first use on personal data.

The shared request helper takes a domain-owned SQLite connection. Trusted
context composition supplies prepare/create/sync callbacks for Contacts only;
no additional modules, daemon, scheduler or transaction service are introduced.
The application dispatcher does not open domain storage directly.

1. Under the existing workspace lock, validate authorization, modules, active
   context, registered relationship type and creation arguments.
2. The domain callback commits an intent fingerprint before discovery or creation.
   The fingerprint covers normalized fields and contextual operation arguments.
   A protected workspace/profile/owner-bound Contacts database stores the ledger;
   no independent unprotected sidecar journal is needed.
3. In a single Contacts transaction, create the Contact and store its complete
   operation result, including stable local ID, alongside the existing Graph
   outbox. Rollback undoes both entity and result; the reserved intent remains.
4. Synchronize Contacts and perform the existing idempotent Graph LINK in its
   separate transaction. Repeated successful calls return the same relationship.
5. On an explicit identical retry, read the source result **before discovery**.
   Never create again when that result exists. Reauthorize, synchronize and link
   using its original identity. A deleted Contact or edge is not recreated or
   restored automatically.

There is **no cross-database atomicity**. A Contact can exist without its requested
relationship after interruption. The domain ledger, source outbox and Graph's
unique logical relationship make explicit replay recoverable across these commits.

`outcome=linked` means both stages completed. `outcome=incomplete` with
`domain_outcome=committed` returns the committed entity_ref when known, plus the
request ID and recovery guidance. `outcome=uncertain` with `domain_outcome=unknown`
means the caller did not receive a safe source result; it must inspect state and
explicitly retry the identical request. Incomplete results have status `incomplete`; uncertain results have status
`commit_unknown`. Both use error envelopes with structured recovery data, so MCP
marks them as errors. Neither is a successful business operation. Ordinary
rejections retain their existing error envelope. No internal loop automatically repeats an uncertain write.
Unexpected exception details are not exposed. No compensation deletes domain data.
Contacts create also exposes its safe committed identity on pending Graph sync.

## Usability and preserved limitations

Contacts query is case-insensitive substring/fuzzy candidate discovery; literal
field filters on the existing Contacts search operation remain available. A fuzzy
candidate is not an exact match or a reliable identity. Guidance now specifies
LINK with selected entity_ref and no query; zero results suggest refinement or
explicit creation. Confirmed CLI argument dispatch and request-error mapping
issues are corrected. No model-specific routing workaround is added.

Timeline compact retrieval already preserves source_ref, direct/descendant
provenance, direction, relationship type/UID and deduplicated external summaries;
regression checks preserve those fields. No retrieval redesign is required.
Existing source/edge scan bounds, pagination limitations and explicit selection
remain as recorded in [TL-1](TIMELINE_TL1.md). Other domains have no contextual
creation contract. Independent model routing/reasoning and actual Hermes behavior
have not been evaluated in TL-2; no such acceptance is claimed.

Local evidence and installed-candidate procedure:
[TL-2 implementation report](testing/TL2_IMPLEMENTATION_REPORT.md).
