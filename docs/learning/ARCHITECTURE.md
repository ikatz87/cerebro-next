# Cerebro Learning architecture

Learning stores workspace-local concepts, their declared provenance and records
of content verification. SQLite and the Python standard library provide storage
and validation. Concept operations work offline without an AI model.

## IMPLEMENTED — Phase 1 boundaries

Learning uses Cerebro's existing static module catalog and lifecycle. It adds no
plugin registry, profile discovery mechanism or alternate installation procedure.

| Component | Responsibility |
| --- | --- |
| `cerebro/modules/learning/cli.py` | Typer commands, argument handling and terminal/JSON output |
| `service.py` | Public operations and module-level rules, independent of terminal rendering |
| `concepts.py` | Concept lifecycle, content revisions, verification and create retries |
| `graph_adapter.py` | Protocol v1 concept identity, lifecycle and delivery acknowledgements |
| `storage.py` | Workspace-bound SQLite access, metadata identity and schema/integrity validation |
| `migrations.py` | Ordered schema changes and the migration history contract |
| `models.py` | Data contracts shared by these components |
| `skill.py` | Seed/read editable local Markdown; never execute it |
| `cerebro/modules/catalog/learning/` | Bundled manifest and initial instructions |

Shared `cerebro/core/cli_common.py` supplies the existing JSON argument/error
handling and central workspace selection used by the router and Learning CLI.
This avoids a circular router import and duplicate command error contracts.

These are Python modules with focused functions, not an inheritance hierarchy or
dependency injection framework. CLI code contains no SQL. Storage knows nothing
about terminal layout or AI models. A future caller can use the service without
parsing a terminal table or creating a Typer context.

The command path is:

```text
packaged Cerebro router
  → Learning CLI
  → Learning service
  → Learning storage
  → workspace-local SQLite
```

The installation path is the existing `modules install` operation. It registers a
new workspace only through Cerebro's normal confirmation flow, initializes the
Learning database, and seeds the editable skill. Reinstallation preserves identity,
data and customized instructions, validating/upgrading an older supported database
rather than resetting it.

## IMPLEMENTED — Workspace and lifecycle contracts

The central workspace resolver selects exactly CWD or an explicit `-d` directory.
No ancestor, child, sibling, HOME or previously selected profile is searched.
An unregistered child of a registered workspace is still unregistered.

```text
selected-workspace/
  .cerebro/
    profile.json
    learning/
      learning.sqlite3
      skills/
        skill.md
    modules/
      learning/
        module.json
        module.py
```

The installed `module.py` is an inert lifecycle snapshot. The CLI executes packaged
code, never Python supplied by an editable workspace. Module removal disables the
module and preserves its database, registration and editable Markdown. It is not a
data purge.

Database identity binds the Learning database to the selected registration's
profile UUID, canonical workspace path and OS owner. Copying a database into another
workspace is not an import operation and is rejected. The private workspace
directory, file checks and cooperating workspace lock follow existing Cerebro
mechanisms. Directory binding prevents accidental data mixing; it is not a security
sandbox against a malicious process with the same filesystem access or Unix UID.

The legacy Contacts flat database migration remains specific to Contacts. A
Contacts database cannot make Learning appear initialized or installed.

## IMPLEMENTED — Commands and errors

```bash
cerebro modules list --json
cerebro modules install learning --yes
cerebro learning --help
cerebro learning status
cerebro learning status --json
cerebro learning -d /path/to/workspace status --json
cerebro learning skill
```

Installation initializes storage. Status verifies the selected installation,
schema version, migration ledger and SQLite integrity without writes. Inventory
`installed` describes activation. Learning status checks schema readiness and
returns `learning_upgrade_required` with `schema_version` and
`supported_schema_version` on a known older ledger. Run explicit module
installation again in that workspace to perform a supported schema upgrade.

Structured success and error output follows Cerebro conventions. Errors use
`status: "error"`, a stable `code`, human-readable `error`/`message`, stderr and a
nonzero exit status. Unsupported schemas and mismatched identities fail without
resetting user data. CLI argument errors must follow the same JSON error envelope.
The successful `status --json` contract is:

```json
{
  "status": "success",
  "module": "learning",
  "available": true,
  "initialized": true,
  "database_id": "7ec3f342-6136-417e-9ae4-cfe33f37d95b",
  "profile_id": "a7ddf795-1405-442d-8174-03e982745e6a",
  "database": "/path/to/workspace/.cerebro/learning/learning.sqlite3",
  "schema_version": 5,
  "supported_schema_version": 5,
  "migrations_valid": true,
  "integrity": "ok"
}
```

UUIDs and the database path above are illustrative. Failed checks produce an error
envelope and exit 1 rather than a misleading successful status with valid flags.
The installed skill and tests carry this same public contract.

### Command-specific JSON contracts

`cerebro modules list` displays a human-readable inventory. Automation uses
`cerebro modules list --json`, which returns `{"status":"success","modules":[...]}`.
`cerebro contacts list` returns `{"status":"success","contacts":[...]}`.
Learning concept commands return `status`, `operation` and `data` on success.
For `concepts list` and `concepts verification-history`, `data` contains
`items`, `limit`, `offset` and `next_offset`.
Other concept commands return a concept record in `data`. `learning status --json`
continues to use the flat status fields above. Consumers should select an output
schema by command. These command-specific shapes are retained for compatibility.

`cerebro learning concepts delete ID` prompts for `y` or `yes` on stderr.
For headless execution use `cerebro learning concepts delete ID --yes`.
Both paths move the existing record to recoverable Trash and synchronize its
Graph lifecycle. A declined prompt returns `status: "cancelled"` on stdout with
exit 0. Missing confirmation returns `confirmation_required` with exit 1.
Repeating a successful delete returns the retained record. `restore ID` reuses
the local ID, `entity_uid` and Graph node UID. A conflicting active name yields
`name_conflict` with `conflicting_id`. `restore ID --name NAME` supplies a free
name for that same record. Restoring an already active record returns
`already_active`. A post-commit Graph delivery failure returns
`graph_sync_pending` with `committed: true` and the concept `id`.

`learning skill` reads the current UTF-8 Markdown on every call. Users can edit
`.cerebro/learning/skills/skill.md`; reinstalling must not replace customization.
Guidance cannot create commands that do not exist. Agents use public CLI operations
and must not alter the database directly.

## IMPLEMENTED — Schema maintenance

Only database identity and migration history exist in schema v1. The complete
contract is in [DATABASE_DESIGN.md](DATABASE_DESIGN.md). Every SQLite connection
enables foreign keys. Migration numbers, names and SQL checksums establish an exact
applied prefix; an unsupported newer schema is rejected before schema writes.
Related changes and initial identity binding are transactional.

Migration 1 initializes the workspace database. Migration 2 adds concepts and
the Graph outbox. Migration 3 adds concept quality records. Migration 4 adds
Learning-owned [Knowledge Areas](DATABASE_DESIGN.md#implemented--knowledge-areas). Risky migrations
require a verified private SQLite backup before schema changes.

Engine updates and workspace upgrades are separate operations. Use the target
runtime to run `cerebro modules install learning`. On success the response keeps
its legacy `installation` value and adds the result of that call's migration.
A fresh database reports `from: 0`. For an existing v3 database the relevant
fields are:

```json
{"status":"success","installation":"already_installed","schema_upgrade":{"from":3,"to":4,"applied":true}}
```

Repeating the command reports `{"from":4,"to":4,"applied":false}`.
`unsupported_learning_schema` includes the two schema version fields and
preserves activation, including any existing disabled marker. A read-only
preflight validates retained storage before installation publishes a marker.
After an interrupted SQLite write, read-only inspection may require rollback.
On explicit install, Learning first lets SQLite recover the prior committed
state and validates it before Engine writes activation metadata. An interruption
after schema commit can leave activation incomplete. Retry the install to finish
Graph synchronization without repeating the committed migration.

## IMPLEMENTED — Concept quality

```bash
cerebro learning concepts create MQTT --description 'Publish/subscribe protocol' \
  --source-kind ai --source-ref spec:MQTT --request-id "$REQUEST_UUID"
cerebro learning concepts show "$CONCEPT_UUID"
cerebro learning concepts verify "$CONCEPT_UUID" --expected-revision 1 \
  --verifier 'review-agent' --note 'Reviewed the protocol description'
cerebro learning concepts verification-history "$CONCEPT_UUID" --limit 20 --offset 0
```

Use the full concept UUID returned by create. Read the revision from `show` and
review that content before invoking `verify`. The command itself is the explicit
confirmation and runs without a prompt. Use `learning -d PATH concepts ...` to
select an exact workspace.

### Provenance and revision

Concept details include `source_kind`, `source_ref`, `content_revision` and
`current_verification`. List items include the provenance fields and revision.
`source_kind` declares the content origin as `user`, `ai` or `imported`.
`null` represents unknown origin, including all migrated concepts and new
concepts created without a declaration. Any caller can declare `user`. Treat it
as an attribution supplied by the caller. The optional `source_ref` is inert
text up to 1,024 characters, such as a credential-free URL or an external ID.
Cerebro never opens it. URLs must omit user info, queries and fragments. Keep
credentials out of opaque identifiers and URL paths as well. `update` accepts
both provenance flags. Pass `--source-ref ''` to clear a reference.

Revision 1 is the initial content or the migrated baseline. A change to the
stored name, description or namespace increments `content_revision` once per
operation. Namespace is part of the reviewed context and controls name scope.
Trailing or leading whitespace removed by input normalization, unchanged values,
provenance-only changes, verification, Graph delivery and lifecycle-only changes
leave the content revision intact. Restoring with a different name increments
it. The separate `version` field advances on changed concept writes, including
provenance edits. Verification is stored separately. Provenance-only edits retain
`updated_at`, the timestamp projected to Graph for content and lifecycle changes.

### Verification

`current_verification` is `null` until an event exists for the current revision.
Otherwise it is the latest event for that revision. A verification event in
`current_verification` or `verification-history` has this shape:

```json
{"concept_id":"c5fcd979-e186-4045-b96d-dc682db3cf8e","content_revision":1,"confirmed_at":"2026-11-20T10:00:00+00:00","declared_verifier":"review-agent","note":null,"authenticated":false}
```

Cerebro requires a nonempty declared verifier label. The system sets
`authenticated` to `false` on every event. CLI workspace access supplies no
trusted human identity, regardless of the value of the label. Verification
records explicit review of content and has no effect on proficiency. New
concepts start unverified, regardless of their declared origin.

An outdated `--expected-revision` returns `content_revision_conflict` with
`id`, `expected_revision` and `current_revision`. Checking the revision and
adding the event occur in the same write transaction. History remains available
after edits, soft deletion and restore. Soft-deleted concepts retain their
verification display and reject new events with `concept_deleted`. History is
newest first, with a default limit of 50, a range of 1–200, and `next_offset`
set to `null` on the last page. Repeating a successful verify invocation
appends another event.

### Create retries and Graph delivery

`--request-id` accepts a canonical lowercase hyphenated UUID. Persist it with
the original payload before attempting create. The workspace-scoped request
stores a fingerprint of the normalized display name, namespace, description,
source kind and source reference. Input trimming and default values apply before
hashing. Name case and internal spacing remain part of the display name even
when the separate uniqueness key treats two names as equivalent. A replay
returns the current record for the original concept, including later edits,
verification and any tombstone. A different normalized payload with the same
request ID returns `idempotency_conflict` before any write. Failed validation
and failed Learning transactions leave the request ID available.

Creation commits the concept, request record and existing Graph outbox together.
With a pending outbox entry for that concept, repeating its keyed create uses
the public Learning Graph sync. It may return `graph_sync_pending`, with
`committed: true` and the same `id`, while delivery still fails. The caller may
also use `cerebro graph -d PATH sync`. A retry with no pending entry performs no
delivery. Graph registers only concepts. Verification and provenance-only edits
never enqueue delivery. Relationships and all three concept identifiers survive
the lifecycle.

The existing transaction pattern could support retry keys for other mutations.
Updates and restore would need a defined expected state and replay response.
Verification would need an operation key to distinguish a retry from a deliberate
second event. Headless delete already handles repeated requests for a retained
concept. This phase implements request keys for create.

## PLANNED — Knowledge organization

Add domains and normalized membership through a future migration. Keep concept
identities stable across hierarchy changes.

Each feature must define its contract, integrity constraints and acceptance cases.
It must test migration from a real prior schema, rollback, invalid inputs and
independent workspaces. Future domain operations must not require an AI model.

Assessments, evidence, activities and current knowledge state have distinct
responsibilities. The schema proposal deliberately separates them; adding one
must not force unrelated records to become polymorphic JSON objects.

## PLANNED — Optional AI and search

AI will be an optional consumer/producer of explicit service operations. It must
not bypass validation or become a required storage dependency. Embeddings are
rebuildable derived indexes linked to stable source IDs and content revisions.
The SQLite database remains authoritative if a model or vector backend is absent.
The proposed backend boundary and rebuilding rules are documented separately in
[DATABASE_DESIGN.md](DATABASE_DESIGN.md#planned--embeddings-and-semantic-search).

No embedding adapter, vector interface, model client or semantic search operation
is implemented in Phase 1.

## Decision record

- Reuse the existing catalog, resolver and lifecycle to retain installation and
  profile behavior; generalize only concrete Contacts-only assumptions affecting
  a second module.
- Use separate small Python modules because the responsibilities differ, without
  introducing a generic framework.
- Use UUID4 identities for durable Learning entities; names and paths remain
  mutable presentation attributes.
- Begin with two infrastructure tables because domain requirements belong to
  later phases; document their boundaries before adding schema.
- Keep upgrades explicit and status observational, so an inspection command cannot
  silently migrate user data.
- Keep SQLite authoritative and derived search data disposable, allowing future
  search backend changes without rewriting knowledge records.
