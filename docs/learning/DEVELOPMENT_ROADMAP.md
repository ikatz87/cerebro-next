# Cerebro Learning development roadmap

Phase 1 infrastructure, Phase 2A.1 Concept Foundation, Phase 2A.2 Concept
Quality, Phase 2B.1 Knowledge Areas, Phase 2B.2 Concept Classification and
Phase 3A Declared Progress, Phase 4 Learning Sessions, Phase 5A Learning Evidence
and Phase 6A Search and Unified Concept Context are implemented. Planned work is
marked below. Each phase needs explicit requirements, numbered migrations when
the schema changes, tests, updated editable skill guidance and a fresh verified
local delivery. Contacts remains a separate completed module with possible future
extensions; Learning does not depend on Contacts data.

## Phase 1 — Foundation

**IMPLEMENTED:** integration with the existing module catalog/install/uninstall,
workspace-local database identity, migration ledger and transactional initialization,
schema/integrity status, structured CLI output, editable local skill and the
architecture/database design documents.

The original schema v1 contained only `learning_metadata` and `schema_migrations`.
Phase 2A.1 adds concepts in schema v2. Local automated verification and user-run
VM acceptance are distinct. Consult the current
[VM acceptance instructions](../../REAL_TEST.txt) and the
[Phase 1 progress log](PROGRESS.md) for actual evidence and limitations.

## Phase 2A.1 — Concept Foundation

**IMPLEMENTED:** schema v2 adds `concepts` and `graph_outbox`, preserving schema v1
metadata and the migration ledger. `cerebro learning concepts` provides `create`,
`list`, `show`, `update`, `delete` and `restore`. Active names are unique within a
namespace. Restore retains identity and accepts an explicit replacement name if
necessary. Only `concept` participates in Graph. The public SDK delivers the
complete Learning snapshot after each changed concept write. See
[progress](PROGRESS.md) for checks, performance, recovery and limitations.

## Phase 2A.2 — Concept quality, provenance, verification and idempotency

**IMPLEMENTED:** schema v3 adds declared origin, independent content revisions,
append-only verification history, and workspace-local create request keys.
Verification requires the reviewed revision and records an unauthenticated
verifier label. Create retries retain the original identity and recover pending
Graph delivery. See [architecture](ARCHITECTURE.md#implemented--concept-quality)
for public contracts and [progress](PROGRESS.md) for verification and delivery.

## Phase 2B.1 — Knowledge Areas foundation

**IMPLEMENTED:** schema v4 adds workspace-local Knowledge Areas with one optional
parent, multiple roots and stable UUIDs. The `learning areas` CLI supports paged
root and child listings, creation, details, edits, moves, soft deletion and
restore. Sibling names are unique among active records. Area changes preserve
descendants and do not participate in Graph. See the
[database design](DATABASE_DESIGN.md#implemented--knowledge-areas).

## Phase 2B.2 — Concept classification

**IMPLEMENTED:** schema v5 adds many-to-many membership between concepts and
Knowledge Areas. Learning stores soft-deletable UUID pairs and provides four
direct classification commands. Classification has no Graph representation.
Subtree classification queries are not yet supported. See the
[database and CLI contract](DATABASE_DESIGN.md#implemented--concept-classification).

## Phase 3A — Declared Progress and History

**IMPLEMENTED:** schema v6 adds one current declaration per concept and
append-only status change events. The `learning progress` CLI reads the
current status, records a declaration or reset, and pages through its history.
One workspace represents one learning profile. Progress is declared and
independent of content verification, Graph and future learning evidence.
See the [database and CLI contract](DATABASE_DESIGN.md#implemented--declared-progress-and-history).

## Phase 4 — Learning Sessions

**IMPLEMENTED:** schema v7 records completed activities and their direct concept
memberships. Sessions and memberships support independent soft deletion and
restore or reactivation. The CLI provides bounded lists and optional concept
filtering. Session records leave concept progress and Graph data untouched.
See the [database and CLI contract](DATABASE_DESIGN.md#implemented--learning-sessions).

## Phase 5A — Learning Evidence Foundation

**IMPLEMENTED:** schema v8 records typed, dated outcomes with optional reported
result, description, opaque artifact reference and declared provenance. Evidence
has explicit many-to-many concept links and an optional session reference. The
CLI includes bounded listing, filtering, edits, soft deletion and restoration.
Evidence stays separate from declared progress, content verification and Graph.
See the [database and CLI contract](DATABASE_DESIGN.md#implemented--learning-evidence)
and the [progress log](PROGRESS.md#phase-5a--learning-evidence-foundation).

## Phase 6A — Search and Unified Concept Context

**IMPLEMENTED:** deterministic lexical search over active concept names and
descriptions, direct Knowledge Area and declared Progress filters, and a
bounded context combining an active concept with its directly linked areas,
sessions and evidence and its current declared status. Both commands read the
same workspace-local schema v8 through the existing read-only boundary.
See the [CLI contract and measurements](PROGRESS.md#phase-6a--search-and-unified-concept-context)
and [VM acceptance plan](../../REAL_TEST.txt).

## Phase 6B — Stabilization

The schema remains v8 and the Graph Protocol stays at v1.0.0. See the
[6B release-readiness audit](RELEASE_READINESS.md) and the
[independent acceptance plan](../../REAL_TEST.txt) for gates and status.

## Deferred — Assessments and extended history

**PLANNED:** reusable resources, practical experience, assessments, evidence
verification and retained edit history. Keep completed activities, reported
outcomes and knowledge judgments separate. Any future knowledge-state projection
must preserve assessment history.

## Deferred — Extended search and scaling

**PLANNED:** evaluate full-text indexing and subtree filtering when usage calls
for them. Optional semantic indexing requires a separately selected model,
backend and retrieval contract.

Already anticipated: backend-independent stable source IDs, content revisions and
hashes, optional workspace-local derived vectors, model/dimension provenance,
stale-record detection and rebuildable index generations. The optional semantic
features remain planned. SQLite stays authoritative and ordinary commands remain
offline.

## Deferred — Goals and assessment-derived progress

**PLANNED:** explicit concept/domain goals, target knowledge scales, deadlines and
progress derived from recorded assessments. Define aggregation and uncertainty
before reporting mastery percentages. Activities or purchase of a resource do not
automatically prove learning.

Already anticipated: goals separated from evidence/current state, typed target
relations and assessment scale/version compatibility.

## Deferred — Optional AI integration

**PLANNED:** an optional AI adapter using public service/CLI contracts for assisted
organization and user-approved suggestions. Select model behavior, privacy and
validation rules separately; no mandatory Ollama, cloud provider or agent runtime.
AI-generated judgments require explicit method/provenance and must not silently
become confirmed knowledge.

Already anticipated: terminal-independent service rules, stable JSON output,
editable skill, model-independent relational storage and optional derived indexes.
Tutor, lesson generation and automatic grading are separate future decisions.

## Phase 7 — Advanced features

**PLANNED:** features justified by real usage, potentially richer review workflows,
retention scheduling, advanced analytics, deliberate Projects integration and
portable import/export. Each requires its own acceptance contract; this roadmap
does not authorize implementing every idea.

Already anticipated: independent review records, preserved history, explicit
cross-module references, stable-ID export/remapping rules and extensible typed
relations. A graph engine, cloud sync, GUI, plugin framework and central user
registry are not part of the foundation.

## Acceptance rule for every phase

Do not mark a feature complete based on documentation or a proposed table. Require
implemented CLI/service/storage behavior, migration and rollback tests for schema changes, foreign-key
integrity, independent workspace checks, relevant Cerebro/Contacts regression
checks and actual recorded delivery results. Preserve existing user data and
editable instructions across upgrades. Dates and scope follow verified behavior,
not an assumed calendar commitment.
