# Cerebro Learning development roadmap

Only Phase 1 infrastructure is implemented. Later phases below are planned scope,
not available commands or database tables. Each phase needs explicit requirements,
numbered migrations, tests, updated editable skill guidance and a fresh verified
local delivery. Contacts remains a separate completed module with possible future
extensions; Learning does not depend on Contacts data.

## Phase 1 — Foundation

**IMPLEMENTED:** integration with the existing module catalog/install/uninstall,
workspace-local database identity, migration ledger and transactional initialization,
schema/integrity status, structured CLI output, editable local skill and the
architecture/database design documents.

The initial database contains only `learning_metadata` and `schema_migrations`.
No concepts, assessments, evidence, sessions, goals or vectors exist yet. Local
automated verification and user-run VM acceptance are distinct; consult the current
[VM acceptance instructions](../../REAL_TEST.txt) and the
[Phase 1 progress log](PROGRESS.md) for actual evidence and limitations.

## Phase 2 — Knowledge organization

**PLANNED:** domains/subdomains, concepts, many-to-many membership, descriptions,
rename/move operations and a minimal CLI for creating, listing and inspecting
knowledge structure. Stable UUIDs survive renames and hierarchy changes. Reject
hierarchy cycles and duplicate memberships; prove two-workspace isolation and
upgrade from schema v1. Define archive/delete semantics before exposing deletion.

Already anticipated: adjacency-list hierarchy, immutable IDs, normalized joins,
transactional service operations and explicit incremental migrations.

## Phase 3 — History and evidence

**PLANNED:** learning activities and sessions, reusable resources, practical
experience, assessments, evidence and retained provenance. Separate completed
activities, knowledge judgments and supporting proof. Add an explicit current
knowledge-state projection without overwriting assessment history.

Already anticipated: typed evidence/method registries, explicit association tables,
immutable observations with supersession and date-ordered history indexes.

## Phase 4 — Search and scaling

**PLANNED:** measured relational filtering, pagination, lexical/full-text search,
appropriate indexes and representative scale tests. Add optional semantic indexing
only when its model/backend and retrieval contract are explicitly selected.

Already anticipated: backend-independent stable source IDs, content revisions and
hashes, optional workspace-local derived vectors, model/dimension provenance,
stale-record detection and rebuildable index generations. None are implemented
in Phase 1. SQLite stays authoritative and ordinary commands remain offline.

## Phase 5 — Goals and progress

**PLANNED:** explicit concept/domain goals, target knowledge scales, deadlines and
progress derived from recorded assessments. Define aggregation and uncertainty
before reporting mastery percentages. Activities or purchase of a resource do not
automatically prove learning.

Already anticipated: goals separated from evidence/current state, typed target
relations and assessment scale/version compatibility.

## Phase 6 — Optional AI integration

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
implemented CLI/service/storage behavior, migration and rollback tests, foreign-key
integrity, independent workspace checks, relevant Cerebro/Contacts regression
checks and actual recorded delivery results. Preserve existing user data and
editable instructions across upgrades. Dates and scope follow verified behavior,
not an assumed calendar commitment.
