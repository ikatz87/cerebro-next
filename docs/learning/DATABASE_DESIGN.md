# Cerebro Learning database design

This document separates implemented storage from future domain design.
**IMPLEMENTED** identifies shipped schema or behavior. **PLANNED** means a
proposal requiring its own migration, service rules, tests and CLI contract.
Proposed table names are design vocabulary, not existing commands or runtime APIs.

## IMPLEMENTED — Initial schema

Each registered workspace owns exactly one Learning database at
`.cerebro/learning/learning.sqlite3`. There is no shared global database or profile
inventory. The database contains only these two application tables in schema v1:

| Table | Columns and purpose |
| --- | --- |
| `learning_metadata` | `singleton INTEGER PRIMARY KEY CHECK(singleton = 1)`, `database_id TEXT NOT NULL UNIQUE`, `profile_id TEXT NOT NULL`, `workspace_root TEXT NOT NULL`, `owner_uid INTEGER NOT NULL`, `created_at TEXT NOT NULL` |
| `schema_migrations` | `version INTEGER PRIMARY KEY CHECK(version > 0)`, `name TEXT NOT NULL UNIQUE`, `checksum TEXT NOT NULL`, `applied_at TEXT NOT NULL` |

`learning_metadata` contains exactly one row. `database_id` is a newly generated
UUID4 identifying this Learning database. `profile_id` is the existing Cerebro
registration UUID, not a new user identity. `workspace_root` and `owner_uid` bind
the database to its registered workspace and owner; they are validation attributes,
not domain entity identifiers. Timestamps are UTC text.

`schema_migrations` contains the ordered successful migration prefix. The first
migration creates the foundation. `PRAGMA user_version` mirrors the latest
successfully applied migration number. No domain records, seed concepts, AI
configuration, embeddings or future tables are created in Phase 1.

There are no meaningful entity foreign keys yet: both tables describe local
infrastructure. Foreign-key enforcement is nevertheless enabled on every
connection so subsequent schema migrations inherit the correct connection policy.
Do not add a relational dependency on another workspace or a global profile DB.

## IMPLEMENTED — Concepts and concept quality

Schema v2 adds the `concepts` table with an immutable UUID4 `id`, unique immutable
`entity_uid`, name/normalized name key, namespace, description, lifecycle
timestamps and record `version`. A partial unique index enforces one active
normalized name per namespace. `graph_outbox` references `concepts.entity_uid`
and coalesces pending delivery. Soft delete retains the row. Graph owns the
node UID and relationships.

Schema v3, migration `learning_concept_quality`, adds these objects:

| Object | Purpose |
| --- | --- |
| `concepts.source_kind`, `concepts.source_ref` | Nullable declared origin and inert optional reference |
| `concepts.content_revision` | Positive integer beginning at 1, independent of record `version` and outbox tokens |
| `concept_verifications` | Append-only events with an internal integer primary key, concept foreign key, revision, UTC timestamp, declared verifier and optional note |
| `concept_create_requests` | Canonical request UUID primary key, original SHA-256 payload fingerprint and unique concept foreign key |

An insert trigger requires an active concept with the event's exact current
revision. History is indexed by concept and event order. A separate index supports
the latest event for a specific revision. The request UUID index resolves retries
independently of mutable fields or an active name. Both tables retain their
foreign keys when the concept moves to Trash. A keyed create commits all rows
and the Graph marker in one transaction.

Migration 3 adds columns and tables without rewriting existing concept data.
It narrows the concept update outbox trigger to changes relevant to Graph
delivery. Applied migration checksums, workspace binding, identities, tombstones
and any existing outbox entries are preserved. Existing concepts start at content
revision 1 with both source fields `NULL` and empty verification and request
history. Revision 1 establishes a baseline from the stored content. To apply
the upgrade, run `cerebro modules install learning` in the registered workspace.
The Learning installer compares the actual validated prior version with the
version returned by the committed migration. The CLI returns both values and
whether a migration applied in `schema_upgrade`. See
[schema maintenance](ARCHITECTURE.md#implemented--schema-maintenance) for CLI details.

## IMPLEMENTED — Knowledge Areas

Schema v4 appends the additive migration `learning_knowledge_areas`. It creates
`knowledge_areas` and its indexes and triggers in the existing Learning
database. It preserves database identity, prior migration checksums, concepts,
provenance, verification history, create request keys and Graph identities.
Apply it explicitly with `cerebro modules install learning -d PATH`. Reads of
schema v3 return `learning_upgrade_required` without migrating.

| Columns | Contract |
| --- | --- |
| `id`, `parent_id` | Immutable canonical UUID4 and nullable self-referencing foreign key. A root has a null parent. |
| `name`, `name_key`, `description` | Name of 1–200 characters and description of up to 4,000 characters. The normalized key collapses whitespace and applies NFC and case folding, using the concept naming convention. |
| `created_at`, `updated_at`, `deleted_at` | UTC timestamps. A null `deleted_at` means active. Creation time is immutable. |
| `record_version` | Positive integer beginning at 1. Changed records increment it, and a no-op keeps it. |

Partial unique indexes enforce active sibling and root names. The hierarchy
index supports ordered direct-child lookup, including retained areas. A
self-parent check and a hard-delete prevention trigger protect local records.
Area mutations run within the registered workspace lock and an immediate SQLite
transaction. Parent existence, active ancestry, cycles, sibling conflicts and
validation budgets are checked before saving. Area writes have no Graph outbox
or synchronization side effects.

Soft delete requires zero active direct children and zero effective direct concept
memberships. The retained row keeps its UUID
and parent reference, and descendants remain untouched. Restore keeps the same
record and may set a new name or active parent, or place the area at the root.
Existing data is never silently repaired. Operations report inconsistencies
encountered on the paths they inspect. A normal list reads a page of roots or one
parent's children, ordered by key and UUID. A page contains 1–200 records. Large
offsets still scan preceding siblings.

Roots have depth 0 and the maximum depth is 512. Ancestor traversal is bounded.
A move or restore to a greater depth also validates the subtree, including
retained descendants, within a budget of 50,000 records including its root. A
depth or traversal limit rejects the operation atomically.

## IMPLEMENTED — Concept classification

Migration 5, `learning_concept_areas`, adds `concept_areas` to the same Learning
database. The primary key is `(concept_id, area_id)` and the two non-null UUID
foreign keys reference `concepts.id` and `knowledge_areas.id` with delete
restriction. Partial indexes cover active memberships in both directions. A
trigger prevents physical deletion. Migration preserves all existing rows and
starts with an empty membership table. Run `cerebro modules install learning -d PATH`
in the registered workspace to apply v4 → v5 in a single migration transaction.
Classification commands on v4 return `learning_upgrade_required` without writing.

Each concept may belong to zero or more areas. Every pair keeps its original UTC
`created_at`. Removal stores a UTC `deleted_at`. Re-adding clears that tombstone
on the same row. A membership is effective only while the concept, area and pair
are all active. Restoring either endpoint makes an otherwise active pair visible
again. An explicitly removed pair stays removed until added again. Area deletion
checks active direct memberships in the same write transaction and returns
`area_has_active_concepts` if any exist. There is no cascading deletion.
Classification writes do not touch concepts, area records or Graph delivery.

Run these commands with `cerebro learning -d PATH`:

| Command | Behavior |
| --- | --- |
| `concepts add-area CONCEPT_UUID AREA_UUID` | Add or reactivate a pair of active endpoints. |
| `concepts remove-area CONCEPT_UUID AREA_UUID` | Tombstone a stored pair, including when an endpoint is in Trash. |
| `concepts areas CONCEPT_UUID [--limit N] [--offset N]` | List effective direct areas by normalized name and UUID. |
| `areas concepts AREA_UUID [--limit N] [--offset N]` | List effective direct concepts by namespace, normalized name and UUID. |

All commands emit JSON and run without prompts. Mutations report `concept_id`,
`area_id`, `changed`, `created_at` and `deleted_at` in `data`. Repeating an
active add or inactive remove returns `changed: false` and retains timestamps.
Removing a pair that never existed returns `changed: false` with null
timestamps and leaves no row. Lists return `items`, `limit`, `offset` and
`next_offset`. The default limit is 50 and the allowed range is 1–200.
Malformed UUIDs return `invalid_concept_id` or `invalid_area_id`. Missing records
return `concept_not_found` or `area_not_found`. Add and list operations reject
an inactive endpoint with `concept_deleted` or `area_deleted`.

Subtree classification queries are not yet supported. Membership is explicit,
with no inheritance or automatic classification. The retained pair is the
current stored state and does not provide an event-by-event history.

## IMPLEMENTED — Declared progress and history

Migration 6, `learning_declared_progress`, adds two initially empty tables to
schema v5 and preserves all prior data and migration checksums. Apply the
upgrade explicitly with `cerebro modules install learning -d PATH`. Progress
commands on v5 return `learning_upgrade_required`. One workspace is one
learning profile. Upgrading preserves the editable workspace skill. The updated
packaged skill is seeded when the local skill file is absent.

| Table | Contract |
| --- | --- |
| `concept_progress` | One row per concept, keyed by `concept_id`, with `status`, `last_event_id` and UTC `updated_at`. The composite foreign key ensures the referenced event belongs to the same concept. |
| `progress_events` | Stable UUID4 `id`, concept foreign key, positive `sequence`, `from_status`, `to_status`, UTC `recorded_at`, nullable `actor_kind`, `actor_ref` and `reason`. The unique `(concept_id, sequence)` index supports reverse iteration and bounded cursor queries. Triggers reject updates and deletes. |

A concept with zero events has no projection and reads as `not_started`
with null `last_event_id` and `updated_at`. Otherwise the projection matches the
highest-sequence event's UUID, destination status and timestamp. Progress
operations check that invariant with indexed lookups and return
`inconsistent_progress` if it fails. There is no automatic repair or global
history audit during progress operations.

Setting a new status locks the workspace, validates active concept ownership
and writes the event and projection in an immediate SQLite transaction.
Sequences start at 1 and increase by one on each committed change. Rollback
discards both writes. An unchanged declaration increments neither the sequence
nor the timestamp and keeps the original provenance.

Use `cerebro learning -d PATH` with these non-interactive JSON commands:

| Command | Behavior |
| --- | --- |
| `progress show CONCEPT_UUID` | Read `concept_id`, `status`, `updated_at` and `last_event_id` for an active or retained concept. |
| `progress set CONCEPT_UUID STATUS [--actor-kind KIND] [--actor-ref REF] [--reason TEXT]` | Declare a status for an active concept. Returns the current state plus `previous_status` and `changed`. |
| `progress history CONCEPT_UUID [--limit N] [--before-sequence N]` | Return events in descending sequence order for an active or retained concept. Default 50, range 1–200. Pass `next_before_sequence` as the next exclusive cursor. A null cursor marks the final page. |

`planned` expresses intent to study, `learning` active study, `practicing`
practice or application, `familiar` declared familiarity, and `proficient`
declared proficiency. Any transition is valid. Setting `not_started` resets a
changed status with a retained event and a present projection. An unsupported
label returns `invalid_progress_status`. Soft delete preserves state and history
and rejects writes with `concept_deleted`. Restore reuses the same concept and
event identities. Renames and classification changes leave progress intact.

Actor kind is `user`, `ai`, `imported` or null for an unspecified origin.
The optional opaque reference and reason support up to 1,024 and 4,000
characters respectively. Events explicitly report `authenticated: false`.
A declaration is distinct from review of content, recorded learning evidence
and independently verified knowledge. Progress does not change content
revisions, verification, area membership, the Graph outbox or Graph state.
There are no scores, inference, cross-workspace history or multiple learners
within one workspace.

## IMPLEMENTED — Learning Sessions

Schema v7 appends `learning_sessions`. On a registered schema v6 workspace,
`cerebro modules install learning -d PATH` applies pending migrations in
one transaction. The v7 step creates two empty tables, their indexes and
retention triggers, and preserves existing data and migration ledger entries.
A v6 read with the current CLI returns `learning_upgrade_required` without writes.

| Table | Contract |
| --- | --- |
| `learning_sessions` | Stable UUID4 `id`, required `title` and `activity_at`, nullable `duration_minutes`, `description`, `notes`, `actor_kind` and `actor_ref`, UTC `created_at` and `updated_at`, and nullable UTC `deleted_at`. |
| `session_concepts` | One row per `(session_id, concept_id)` composite primary key, with restrictive local foreign keys, UTC `created_at` and nullable UTC `deleted_at`. |

`activity_at` describes when the completed activity occurred, independently of
when it was recorded. Pass an extended ISO timestamp with `T` and `Z` or a
numeric offset such as `+01:00`. Seconds and up to six fractional digits are
accepted. Storage normalizes to UTC with six fractional digits so text order
matches chronological order. Duration is manually supplied as a positive whole
number of minutes within SQLite's signed integer range. Unknown duration is null.
Title is bounded to 200 characters. Description and notes allow up to 4,000
characters each. Actor kind, if declared, is `user`, `ai` or `imported`.
Actor reference is optional opaque text of up to 1,024 characters. Actor metadata
is unauthenticated. Keep credentials out of notes and references.

```bash
cerebro learning -d PATH sessions create "Practice MQTT" --at 2026-11-20T10:30:00+01:00 --duration-minutes 90
cerebro learning -d PATH sessions list --limit 20 --offset 0
cerebro learning -d PATH sessions list --concept CONCEPT_UUID
cerebro learning -d PATH sessions show SESSION_UUID
cerebro learning -d PATH sessions update SESSION_UUID --title "MQTT practice" --notes "QoS exercises"
cerebro learning -d PATH sessions update SESSION_UUID --duration-minutes '' --description '' --notes ''
cerebro learning -d PATH sessions add-concept SESSION_UUID CONCEPT_UUID
cerebro learning -d PATH sessions remove-concept SESSION_UUID CONCEPT_UUID
cerebro learning -d PATH sessions concepts SESSION_UUID --limit 20 --offset 0
cerebro learning -d PATH sessions delete SESSION_UUID --yes
cerebro learning -d PATH sessions restore SESSION_UUID
```

Create accepts optional `--description`, `--notes`, `--actor-kind` and
`--actor-ref`. Update accepts `--title`, `--at`, `--duration-minutes`,
`--description` and `--notes`. Pass empty text to clear duration, description or
notes. Omitted update options retain their values. Lists default to 50 and cap
at 200. Follow `data.next_offset` when it is present. Active session summaries
sort by activity time descending and UUID ascending on ties. Concept pages sort
by UUID. `show` includes full details, up to 50 current concept IDs and
`next_concept_offset` for continuation. Offset pagination reflects the current
data on each call. Inserts, edits and removals between page reads can shift results.

Session deletion requires `--yes` in non-interactive use. It keeps the row,
notes and all memberships. Restore clears the session tombstone and preserves its
UUID. `show` and `concepts` can inspect a retained session. Updating a session
or adding a membership requires an active session. Adding also requires an active
concept. Removal can explicitly unlink retained endpoints and keeps the original
membership row. Re-adding clears that row's tombstone and preserves its creation
time. Repeated add, remove, delete and restore report `changed: false` when the
requested state already holds. Membership rows preserve first link time and
current removal state. There is no event log of link cycles or session edits.

Soft-deleting a concept hides it from membership results. Restoring it exposes
previously active links again. Explicitly removed links stay removed across
session or concept restore. Session listing uses a partial newest-first index.
The membership key and indexes support lookup by either endpoint.

A session records a completed activity. It provides no verified mastery signal.
All session operations leave declared progress, progress history, concept content
and revision, verification, Knowledge Area classification and Graph data
unchanged. Sessions and memberships live only in Learning. Active timers,
automatic duration, evidence and assessment are outside Phase 4.

## IMPLEMENTED — Learning Evidence

Schema v8 appends the additive `learning_evidence` migration. A v7 read reports
`learning_upgrade_required` without writes. On a registered workspace run
`cerebro modules install learning -d PATH` to apply the migration in one
transaction. It adds empty tables, indexes and retention triggers. The v1–v7
ledger and existing data are preserved.

| Table | Contract |
| --- | --- |
| `learning_evidence` | Stable UUID4 `id`, non-empty `title`, controlled `evidence_type`, UTC `occurred_at`, optional `result`, `description`, `artifact_ref`, `session_id`, `actor_kind` and `actor_ref`, UTC `created_at` and `updated_at`, nullable UTC `deleted_at`. |
| `evidence_concepts` | Composite primary key `(evidence_id, concept_id)`, restrictive local foreign keys, first link time `created_at` and nullable `deleted_at`. |

Types are `practical_task`, `project`, `test_result`, `demonstration`,
`explanation` and `other`. They describe the kind of reported outcome.
The timestamp takes an ISO date and time with an explicit offset or `Z` and
stores UTC to microsecond precision, as with sessions. The limits are 200
characters for title, 1,000 for result, 4,000 for description, 2,048 for
artifact reference and 1,024 for actor reference. Artifact references are
opaque text, such as a path, repository reference, URL or document ID.
Cerebro never accesses the referenced resource. Actor kinds `user`, `ai` and
`imported` are declared and unauthenticated. Both actor fields may be omitted.

```bash
cerebro learning -d PATH evidence create "MQTT exercise" --type practical_task --at 2026-11-20T10:30+01:00
cerebro learning -d PATH evidence list --concept CONCEPT_UUID --session SESSION_UUID --limit 20 --offset 0
cerebro learning -d PATH evidence show EVIDENCE_UUID
cerebro learning -d PATH evidence update EVIDENCE_UUID --result "Published and received a message"
cerebro learning -d PATH evidence add-concept EVIDENCE_UUID CONCEPT_UUID
cerebro learning -d PATH evidence remove-concept EVIDENCE_UUID CONCEPT_UUID
cerebro learning -d PATH evidence concepts EVIDENCE_UUID --limit 20 --offset 0
cerebro learning -d PATH evidence delete EVIDENCE_UUID --yes
cerebro learning -d PATH evidence restore EVIDENCE_UUID
```

Create accepts `--result`, `--description`, `--artifact-ref`, `--session`,
`--actor-kind` and `--actor-ref`, and starts with zero concept links. Update
accepts `--title`, `--type`, `--at`, `--result`, `--description`,
`--artifact-ref` and `--session`. Pass empty text to clear result, description,
artifact or session. Omitted options preserve their values.

A new session association requires an active session in the same workspace.
Session and evidence concept links are independent. Session deletion preserves
the evidence association. `session_state` is `active`, `inactive` or null
when unassociated. Session filtering accepts either active or retained sessions.
Restoring evidence preserves its existing session reference and session state.

Add requires active evidence and concept records. Explicit removal is allowed
on retained endpoints. Re-add clears the link tombstone and keeps the first
association timestamp. Evidence deletion retains the record and its links.
Evidence and concept restoration preserve explicit membership state. Inactive
concepts are hidden from membership results. Repeated lifecycle and membership
operations report `changed: false` when the requested state already holds.

`show` reads one record, including in Trash. `concepts` reads linked active
concepts in UUID order, including for retained evidence. `list` reads active
evidence ordered by occurrence descending, then UUID ascending. Both lists
default to 50, allow up to 200 items and return `next_offset`. The indexes
support newest-first listing, session filtering and lookups from either side
of a membership. Concept filtering can sort the matching evidence rows.
Concurrent changes between page requests can shift offset boundaries.

Evidence is an auditable record of a reported result. It does not authenticate
the actor, artifact or mastery. Writes are local SQLite transactions and leave
declared progress/history, concept content/verification, Knowledge Area
classification, sessions and Graph unchanged. There is no edit history,
attachment storage, evidence scoring or verification, or hard deletion.

## IMPLEMENTED — Migration and integrity contract

Migrations are immutable ordered definitions with a consecutive positive number,
unique name, SQL statements and a SHA-256 checksum. Never edit an already shipped
migration to implement a new schema; append the next numbered migration.

Before changing an existing database:

1. Verify its workspace/profile/owner identity and supported schema metadata.
2. Reject a newer `user_version` or migration history unsupported by this binary.
3. Compare the applied ledger against the exact known prefix, including names and
   checksums. Missing, duplicate, reordered or altered history is invalid.
4. For a risky migration, produce and verify a private SQLite backup first. A
   failed backup must prevent the migration.
5. Apply pending SQL statements individually in order inside a transaction. Avoid
   `executescript`, whose implicit commit behavior can break rollback assumptions.
6. Record each successful migration and update `user_version` in the same
   transaction. Validate integrity before committing.

Initial metadata binding belongs to the initialization transaction. A failed
migration rolls back all pending DDL, data changes and ledger updates; it must not
leave a partially upgraded database. Repeated initialization of a valid database
preserves IDs and does not apply migration 1 again. Initialization is an explicit
module installation operation; status inspection does not migrate.

On first initialization, Learning builds the database in a private staging file
in its storage directory and publishes it atomically after SQLite commits and
closes. An interrupted first install can leave a private
`.learning-init-*.sqlite3` file or its rollback journal. These are ignored on
retry. A missing live database alongside its live-name journal, WAL or SHM
is an invalid storage state. Preserve the files for manual recovery.

Shipped schema definitions are retained by version in `storage.SCHEMAS`, so an
upgrade validates the old shape before applying the next migration and the new
shape before commit. Append the new shape when adding a migration; do not replace
the prior definition. Status accepts only the current supported version.

The shipped chain is v1 foundation, v2 Concepts, v3 provenance and verification,
v4 Knowledge Areas, v5 classification, v6 declared Progress, v7 Sessions and v8
Evidence. Search and Context use schema v8. The Learning database, Graph database
and profile are path-bound. Before an operational upgrade, preserve a quiescent
workspace backup including registration, module receipts, Skills and both
databases. Restore coordinated backups at the original canonical workspace path.
Snapshot individual SQLite databases with the SQLite backup API when needed.
See the [6B migration audit](RELEASE_READINESS.md#migration-and-data-integrity).

Installation preflight opens retained storage read-only under the workspace lock.
It validates history, schema and workspace identity before activation writes.
When SQLite reports that its rollback journal needs recovery, the explicit
installation path lets SQLite restore the committed state before validating
compatibility and changing activation metadata.

Learning supports DELETE journal format. A bounded header check rejects WAL format
before SQLite opens the file: a read-only WAL connection can otherwise create
sidecars. Unexpected application objects are rejected rather than ignored.

SQLite integrity and foreign-key checks supplement schema/ledger validation.
They do not prove correct business semantics by themselves. Unknown, corrupted or
mismatched databases fail explicitly; the implementation must not reset them to
an empty usable database.

### Future risky migration procedure

Migration authors classify table rebuilding, dropping columns, reinterpretation
of existing values and destructive data conversion as risky. Use SQLite's backup
API while the existing cooperating workspace lock is held; a raw file copy is
not a substitute for a consistent SQLite snapshot. Create the backup exclusively
with private permissions, validate it, and retain it without overwriting an older
backup. The implemented backup helper uses
`learning-before-v<VERSION>-<UUID4>.sqlite3` within the same workspace's private
Learning storage, opens it with exclusive creation and mode `0600`, verifies the
SQLite snapshot, and synchronizes the file and containing directory. It does not
use HOME or a global backup directory.

Phase 1 provides the backup prerequisite for risky migrations; migration 1 does
not need a backup of a prior user database. Automatic rollback of application
versions, database downgrades, retention policies and backup restore commands are
not implemented. A future recovery procedure must validate identity and integrity
before explicitly restoring a retained snapshot.

## Identity strategy — IMPLEMENTED foundation, PLANNED domain reuse

Generate durable entity IDs with `uuid.uuid4()` and serialize canonical lowercase
hyphenated strings. The Learning database identity already follows this strategy.
Concepts, sessions and evidence also use UUID4 identities. Future assessments,
activities, goals, resources, relations, reviews and practical experiences follow it as they are
introduced. UUIDs are generated independently of names, paths, hierarchy, row order
and timestamps. Renaming or moving an entity never changes its ID.

Pure join tables use composite primary keys of their foreign keys, without a
redundant UUID. A membership that later needs its own references, lifecycle or
history becomes an explicitly identified entity through a migration. UUIDs do not
replace workspace identity checks or authorization.

**PLANNED import/export rules:** exports carry format/schema versions, source
database identity and original entity IDs. Import preserves valid IDs by default,
validates all foreign keys and runs atomically. An existing ID with identical
content may be treated idempotently under a documented contract; divergent content
must produce an explicit conflict. A deliberate copy-as-new operation generates
new UUIDs and remaps every internal reference in one transaction. It must never
silently merge records solely because names match. Importing domain data does not
copy the source's workspace binding, migration ledger or database identity.

Migrations preserve durable IDs and existing relationships; converting a legacy
identifier requires an explicit one-to-one mapping reused by every reference.
No Learning import/export operation exists in Phase 1.

## PLANNED — Conceptual boundaries

| Entity | Meaning | Principal relations |
| --- | --- | --- |
| Knowledge Area | An existing area of knowledge, optionally within a parent area | Direct many-to-many membership with concepts |
| Concept | Something that can be learned; independent of a learner's score | Area memberships and future resources, relations and experiences |
| Knowledge state | Current selected/derived estimate for a concept | One current state per concept and assessment scale/context; provenance to assessment |
| Assessment | A dated estimate and how it was established | Concept, assessment method/scale, evidence links; append-only revisions |
| Evidence | A durable record supporting a claim of knowledge | Many assessments through explicit joins; optional source activity/resource |
| Activity | What the user did at a particular time | Many concepts; optional session; may produce evidence |
| Learning session | An implemented record of a completed learning activity | Direct memberships to multiple concepts |
| Goal | Desired outcome or level by an optional date | Explicit concept/domain target joins and measurable target levels |
| Resource | A source of knowledge, such as a book, URL or local reference | Many concepts through `concept_resources`; reusable across activities |
| Concept relation | A typed connection between distinct concepts | Source concept, target concept and relation type |
| Review | A check of retention, distinct from its scheduling policy | Concept, optional activity and resulting assessment |
| Project / experience | Practical application and context | Many concepts through explicit joins; related activities/evidence |

A concept is neither its assessment nor an activity. Evidence explains why an
assessment is credible; an activity alone does not establish mastery. Current
state is a projection/selection of assessment history, not the history itself.
One concept is reused across domains and practical contexts rather than copied
for each connection.

## PLANNED — Relational schema proposal

The following columns propose future schema extensions. Use
`id TEXT PRIMARY KEY NOT NULL` for durable UUID identities and explicit UTC
`created_at`/`updated_at` where records are mutable.

### Reusable content

- `resources(id, resource_type_id FK resource_types, title, locator, description,
  content_revision, created_at, updated_at)` and
  `concept_resources(concept_id FK concepts, resource_id FK resources,
  PRIMARY KEY(concept_id, resource_id))` avoid source duplication.
- If independently editable notes are introduced, use `notes(id, body,
  content_revision, created_at, updated_at)` with explicit owner joins such as
  `concept_notes(concept_id, note_id)`. Do not turn arbitrary note text into a
  concept or put an unvalidated generic `entity_type/entity_id` reference in a
  relational table.

### Assessments, evidence and current state

- `assessment_methods(id, code UNIQUE, name)` and
  `assessment_scales(id, code UNIQUE, name, version)` describe methods and scales.
  Add explicit scale levels/units as needed; scores from different scales must not
  be compared as if they were interchangeable.
- `assessments(id, concept_id FK concepts, method_id FK assessment_methods,
  scale_id FK assessment_scales, value, assessed_at, rationale,
  supersedes_id FK assessments NULL)` records an immutable dated judgment.
  A correction creates a new assessment referencing the old one.
- `knowledge_states(concept_id FK concepts, scale_id FK assessment_scales,
  assessment_id FK assessments, updated_at, PRIMARY KEY(concept_id, scale_id))`
  records the chosen current assessment. Enforce that the referenced assessment
  belongs to the same concept/scale, using a suitable composite foreign key/unique
  key rather than trusting a mismatched pair supplied by a caller.
- `assessment_evidence(assessment_id FK assessments, evidence_id FK learning_evidence,
  PRIMARY KEY(assessment_id, evidence_id))` would allow assessments to reuse
  recorded outcomes.
- Source links could use explicit join tables for future activities and resources.

Assessment methods and scales are deferred. Phase 5A uses a fixed vocabulary
for evidence and has no evidence edit history or supersession.

### Activities, reviews, goals and practical work

- `activities(id, activity_type_id FK activity_types, session_id FK
  learning_sessions NULL, started_at, ended_at NULL, summary)` records actions.
- `activity_concepts(activity_id FK activities, concept_id FK concepts,
  PRIMARY KEY(activity_id, concept_id))` avoids duplicating the action per concept.
- `reviews(id, concept_id FK concepts, activity_id FK activities NULL,
  assessment_id FK assessments NULL, reviewed_at, outcome)` records a retention
  check. A future schedule is a separate policy/projection, not a fake completed
  review; no spaced repetition algorithm is introduced here.
- `goals(id, name, description, due_at NULL, status, created_at, updated_at)` has
  typed target joins such as `goal_concepts(goal_id, concept_id, scale_id,
  target_level)` and a future join to `knowledge_areas`. Area goals need a
  defined aggregation policy before deriving progress.
- `experiences(id, title, description, started_at, ended_at NULL)` represents
  practical work, with `experience_concepts(experience_id, concept_id)` and explicit
  activity/evidence links. A future external Projects module reference is optional
  and cannot be an enforced cross-database SQLite FK. Keep a local experience
  record and validate any external reference deliberately through its public
  contract; do not open other profiles automatically.

Use a separate typed relation between existing entities when a new need arises.
Avoid a universal EAV table, a single events table substituting for every domain
entity, or a JSON document containing all relationships.

## PLANNED — Concept relations

`concept_relations(id, source_concept_id FK concepts, target_concept_id FK concepts,
relation_type_id FK relation_types, created_at)` expresses connections such as
prerequisite or related-to. A unique `(source, target, type)` prevents duplicates.
Reject invalid self-relations. Directed and symmetric relation semantics are
explicit properties of a type; canonicalize the pair for symmetric types to
prevent reverse duplicates. Enforce acyclicity only for types whose semantics
require it, such as strict prerequisites, not for every relation.

Deletion rules are feature-specific. Pure joins may cascade when both sides are
deliberately removable. Historical assessments/evidence should normally restrict
hard deletion of referenced entities; archive/supersede them instead. Do not add
blanket cascading deletion that destroys the user's knowledge history.

## PLANNED — Normalization and indexes

Keep atomic core attributes in typed columns, many-to-many connections in join
tables, types in small scoped tables and ordered observations in history tables.
Do not store comma-separated IDs or duplicate a concept to connect it elsewhere.
Nullable means genuinely unknown/not applicable, not an absent required relation.
Use foreign keys, `NOT NULL`, meaningful `CHECK` constraints and uniqueness at the
database layer, supplemented by transaction-level service rules for cycles and
multi-record invariants.

Primary/unique indexes already cover identity and duplicate checks. Add only
indexes matching real access paths when the corresponding feature is implemented:

| Query | Candidate index |
| --- | --- |
| Concepts in a Knowledge Area | Future membership index beginning with area ID, with a reverse access path by concept ID |
| Assessment timeline | `assessments(concept_id, assessed_at, id)` |
| Recent activities / session history | `activities(started_at, id)`, `activities(session_id, started_at, id)` |
| Evidence for an assessment | Join primary key; reverse index if evidence-to-assessments is queried |
| Relations incident to a concept | Source/type index and target/type index according to actual traversal |
| Review history | `reviews(concept_id, reviewed_at, id)` |
| Active goals by deadline | Status/deadline index only when used |

Use query plans and representative synthetic data before adding denormalized
projections or search indexes. Full-text search can be a derived SQLite FTS index
in a later migration; it is not implemented now.

## PLANNED — Embeddings and semantic search

SQLite remains the source of truth. A vector index is optional derived data,
rebuildable from source text and metadata. Deleting the index must not delete
concepts, notes, resources, evidence or assessment history. Phase 1 contains no
embedding generation, vector storage, model client, adapter interface or semantic
search command.

### Ownership and identifiers

Keep the optional backend within `.cerebro/learning/` in a separately named index
directory or separate backend database. Bind its manifest to both the workspace
profile UUID and `learning_metadata.database_id`. Never use a shared global
collection or discover indexes belonging to other profiles.

A future relational index registry can record:

- `embedding_models(id UUID, provider, model_name, model_revision,
  dimensions, preprocessing_version, distance_metric)` with a unique immutable
  model configuration. A local Ollama model is one possible provider, not a
  required dependency or hardcoded choice.
- `embedding_records(id UUID, model_id FK embedding_models, source_revision,
  content_hash, chunk_key, generated_at, index_generation_id, backend_key)` records
  provenance and backend placement. The vector itself remains outside core
  knowledge tables.
- Typed source links, for example `concept_embeddings(embedding_id FK
  embedding_records, concept_id FK concepts)` and `note_embeddings(embedding_id,
  note_id)`, enforce actual source existence. Each record has exactly one source
  link, validated transactionally; introduce an explicit relational content-source
  table if shared indexable content later warrants it. Do not rely on an arbitrary
  `source_type/source_id` pair without foreign-key enforcement.

Stable entity IDs associate vectors with source records; `chunk_key` identifies a
deterministic chunk within that source revision. One entity may have multiple
chunks and embeddings for different models. Do not derive source identity from a
file path or displayed name.

### Invalidation and rebuild

Indexable sources have an increasing content revision and a hash of canonicalized
index input. A vector is stale if source revision/hash, model revision, dimensions,
preprocessing/chunking version or required index generation no longer matches.
Semantic text edits invalidate affected records; a hierarchy move may only require
filter metadata refresh unless hierarchy text is part of the declared index input.
Deleted/archived sources must be excluded from results even before cleanup runs.

Reindex using a source snapshot: read text/revision, generate outside the SQLite
write transaction, then recheck revision before publishing. Discard a result if
its source changed meanwhile. Failures leave authoritative data intact. Publish a
new index generation only after validating its manifest and expected records;
retain or rebuild the prior generation according to an explicit future policy.
Backend writes and SQLite commits are not one atomic transaction: use idempotent
record keys, publication state and reconciliation to recover interrupted writes.
Never claim distributed atomicity between them.

Changing models creates a new configuration/generation and regenerates vectors;
it does not reinterpret old dimensions or overwrite knowledge identity. Replacing
a vector backend rebuilds derived data from SQLite through the same indexing
contract; the core domain schema does not depend on a backend's serialization,
collection IDs or query language.

### Retrieval and metadata filters

The future retrieval service resolves permitted source IDs and relational filters
in the selected workspace (domain, current knowledge scale/level, archived state,
resource type), queries the optional backend, then validates candidates against
SQLite before returning them. Backend metadata filters may optimize this step but
cannot be the only enforcement of current relational state. Scope to matching
model/dimensions/generation and exclude stale records by policy. Combine lexical
and semantic ranking only under a documented query contract.

No AI or embedding availability may prevent normal relational CRUD, history,
export or CLI status from working. The backend boundary is a future service
integration, not a Phase 1 framework to prebuild.
