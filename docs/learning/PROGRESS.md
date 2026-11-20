# Learning progress

## Phase 5A — Learning Evidence Foundation

- Added additive schema v8 with typed evidence, optional session references and
  explicit many-to-many concept memberships in the workspace Learning database.
- Added the `learning evidence` CLI for creation, bounded listing and filtering,
  inspection, updates, link management, soft deletion and restoration.
- Retained evidence and links across endpoint soft deletion. Read results
  identify inactive session references and hide inactive concepts. Explicitly
  removed concept links stay removed until re-added.
- Evidence writes leave declared progress/history, concept revisions,
  verification, classification, sessions and Graph data unchanged.
- See the [database and CLI contract](DATABASE_DESIGN.md#implemented--learning-evidence)
  and [current delivery and acceptance record](../../REAL_TEST.txt).

## Phase 4 — Learning Sessions

**IMPLEMENTED.** Schema v7 adds completed activities with optional duration,
notes, description and declared actor provenance. The `learning sessions` CLI
creates, edits, lists, shows, soft-deletes and restores activities, and manages
their direct concept memberships. Sessions can exist without concepts.

Recording activity leaves declared progress, content revisions, verification,
classification and Graph data untouched. Sessions record what was done. Mastery
requires separate evidence and assessment.

See the [session data model and CLI](DATABASE_DESIGN.md#implemented--learning-sessions)
and [VM acceptance plan](../../REAL_TEST.txt).

## Phase 3A — Declared Progress and History

**IMPLEMENTED.** Schema v6 adds a current projection and append-only history.
Progress declarations are explicit, workspace-local and independent of concept
content verification, Graph synchronization and future learning evidence.
Any supported transition is allowed, including going back to learning or
explicitly resetting to `not_started`. Repeated statuses preserve the previous
event. Soft delete and restore preserve progress and event identity.

See the [database and CLI contract](DATABASE_DESIGN.md#implemented--declared-progress-and-history)
and [VM acceptance plan](../../REAL_TEST.txt). Independent Hermes acceptance is pending.


## 2026-11-20 — Phase 2B.2 Concept Classification

- Added a transactional, additive v4 → v5 migration for `concept_areas`, a
  workspace-local table with foreign keys and a composite UUID primary key.
  Existing Learning data and identities survive the upgrade.
- Added `concepts add-area`, `concepts remove-area`, `concepts areas` and
  `areas concepts` with structured JSON, explicit workspace selection and
  bounded, deterministic lists. Subtree classification queries are not yet
  supported.
- Memberships retain their original creation timestamps across removal and
  re-addition. Restore preserves explicit removals. Area deletion rejects
  effective direct memberships with `area_has_active_concepts`.
- Classification leaves the Graph outbox, node identities and relationships
  untouched. Explicit sync and reconcile still pass.
- An offline installation of the previous 2B.1 wheel created a schema v4
  database with active and retained records. The v5 wheel upgraded it once
  and preserved the prior data, migration ledger, verification and Graph
  identity. SQLite integrity and foreign-key checks passed. Fresh v5
  installation and classification were also checked in disposable workspaces.
- 468 targeted tests passed. The full suite reported 1,188 passed and 11
  failed. All 11 failures reproduced on the baseline commit across Contacts,
  historical Engine lifecycle, packaging and installer tests. Ruff, shell
  syntax, Git whitespace, and the bundled Graph Protocol example passed.
- VM shell installation and independent Hermes acceptance remain pending.
  See the [acceptance procedure](../../REAL_TEST.txt) and the
  [classification contract](DATABASE_DESIGN.md#implemented--concept-classification).

## 2026-11-20 — Phase 2B.1 Knowledge Areas foundation

- Added workspace-local Knowledge Areas in additive SQLite schema v4. Explicit
  installation upgrades v3 while preserving database identity, concept data,
  provenance, verification, create request keys and Graph references.
- Added `learning areas create/list/show/update/move/delete/restore` with full
  UUID4 identifiers, JSON output, bounded sibling pages and explicit workspace
  selection. Area writes do not change the Graph.
- Active normalized names are unique among siblings, including roots. Moves
  preserve subtrees and validate ancestry in the write transaction. Soft
  delete requires zero active children. Restore keeps the UUID and accepts an
  explicit replacement name or destination.
- A maximum depth of 512 and a budget of 50,000 records for deeper subtree
  moves and restores bound validation. Detected corruption and exhausted
  budgets reject the operation without repair.
- Independent Hermes black-box QA accepted Phase 2B.1, as reported by the owner.

## 2026-11-20 — Module lifecycle hardening

The owner reported independent functional QA acceptance of Learning 2A.2.
The follow-up reproduced an ambiguous migration result and an activation change
when installation rejected a future schema.

- Learning validates retained storage in a read-only preflight under the
  workspace lock. Unsupported schemas preserve the receipt, activation marker
  and Graph state. Explicit install can recover a hot SQLite rollback journal
  before checking compatibility and changing activation metadata.
- Install retains the legacy `installation` field and returns the migration
  result in `schema_upgrade`. Read operations report actual and supported
  schema versions for known version incompatibilities.
- Engine receipts identify the wheel and pinned runtime requirements. An
  equal-version bundle with different artifacts is rejected. See
  [REAL_TEST.txt](../../REAL_TEST.txt) for local evidence and VM checks for this
  hardening candidate.

## 2026-11-20 — Phase 2A.2 Concept Quality

**Status: IMPLEMENTED.** Independent Hermes VM acceptance is pending. The
implementation starts from the owner-accepted Phase 2A.1 at `b3eb19b`.

- Schema v3 adds nullable declared provenance, a content revision starting at
  1, append-only verification events and workspace-local create request keys.
  Migration preserves the v2 records, identifiers, tombstones and outbox.
- Name, description and namespace define the reviewed content. Verification
  requires an exact expected revision, records an unauthenticated verifier label
  and remains in history after an edit invalidates its current status.
- Keyed create retries match the original normalized input and return the
  current record for the original identity, including a tombstone. Pending
  delivery uses public Graph sync. Verification and provenance-only edits
  leave the Graph snapshot intact.
- Offline installation of both wheels enabled 32 CLI checks outside the checkout,
  including a v2 database created with the exact previous wheel, migrated
  tombstones, stable Graph identities and rejection by the previous binary.
  The bundled protocol example passed. The local shell installer rejected
  the sandbox's `/tmp` ancestor ownership.
- See the [architecture](ARCHITECTURE.md#implemented--concept-quality) for
  CLI and JSON contracts and [REAL_TEST.txt](../../REAL_TEST.txt) for test results,
  candidate details and the Hermes acceptance steps.

## 2026-11-19 — Phase 2A.1 QA closure

**Status: IMPLEMENTED.** The owner reported independent Hermes results of
8 PASS, 0 FAIL and 1 BLOCKED on `2f2dbed`. The headless case awaits Hermes retest
on the closure candidate.

- **BUG-001:** Human-readable output is the default for `modules list`.
  `modules list --json` already returns a `modules` array. Verified through the
  installed CLI and classified as tester guidance.
- **BUG-002:** Contacts keeps its `contacts` array and Learning keeps
  `data.items`. Both are existing command-specific contracts. The compatibility
  decision and actual response shapes are documented in
  [Learning architecture](ARCHITECTURE.md#command-specific-json-contracts).
- **BUG-003:** `concepts delete ID --yes` explicitly authorizes the existing
  soft-delete workflow without stdin. Interactive confirmation is still available.
  Restore retains the concept and Graph identities. It requires a free name,
  either the original name or one supplied through `restore ID --name NAME`.
- 210 focused regressions and 12 installed CLI checks passed. The separate
  Contacts legacy migration failure was reproduced on `2f2dbed`. The shell
  installer declined the sandbox's `/home` ownership. See the
  [current acceptance plan](../../REAL_TEST.txt) for the Hermes retest.

## 2026-11-19 — Phase 2A.1 Concept Foundation

**Status: IMPLEMENTED.** Ready for independent QA. See the current
[VM acceptance plan](../../REAL_TEST.txt) for the exact local candidate.

- Learning schema v2 adds `concepts` and `graph_outbox` through migration
  `learning_concepts`. The profile, database UUID, metadata, and v1 ledger entry
  are preserved. Upgrade with `cerebro modules install learning` in the registered
  workspace.
- The concept stores `id`, `entity_uid`, `name`, `name_key`, `namespace`,
  `description`, `created_at`, `updated_at`, `deleted_at`, and `version`.
  The new adapter declares `concept` through the public SDK and resolves
  `learning:concept:<id>`. Learning commits a concept change and its outbox
  revision together. Graph delivery follows that commit and acknowledges only
  captured revisions after the Graph commit.
- `cerebro learning [-d PATH] concepts` exposes `create`, `list`, `show`, `update`,
  `delete`, and `restore`. `create` and `update` accept `--namespace` and
  `--description`. `update` accepts `--name`. `list` returns 50 entries by default
  and at most 200, with `--offset`, `--namespace`, and `--include-deleted`.
  Delete requires explicit confirmation before moving the record to Trash.
- Active names are unique by namespace and a normalized key. A restore conflict
  returns `name_conflict` with the active ID. `restore ID --name NAME` resolves
  the conflict atomically and preserves the original concept and node identities.
- A failure after the local commit returns `graph_sync_pending`, `committed: true`,
  and the concept ID. Keep that ID and run `cerebro graph -d PATH sync` for recovery.
  The adapter also supports read-only reconciliation and backed-up Graph repair.
- Provenance and content confirmation are planned for 2A.2. Deep offsets and
  full Graph synchronization can become expensive as the workspace grows.

### Synthetic performance

Median of five single-concept creates in a separate measured Python process per
size, after populating and synchronizing private synthetic workspaces with 10%
soft-deleted concepts and no Graph relationships. Total time covers the service
call and excludes CLI startup. The commit column includes SQLite connection
close. Snapshot and integrity are included in Graph delivery. Peak RSS is the
whole measured process high-water mark.

| Existing concepts | Learning commit + close (ms) | Snapshot + validation (ms) | Graph integrity checks (ms) | Graph delivery (ms) | Total (ms) | Peak RSS (MiB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 8.151 | 1.263 | 3.325 | 30.253 | 40.223 | 23.69 |
| 10,000 | 8.077 | 13.008 | 37.606 | 142.824 | 152.233 | 37.15 |
| 50,000 | 10.642 | 69.715 | 290.889 | 798.853 | 811.518 | 81.29 |

Full Graph delivery dominates single-write latency and performs three integrity
checks per sample. Dense relationship graphs, lock contention, and cold-cache
latency remain unmeasured.

### Verification

- Focused Learning, protocol v1, and Graph CLI checks passed 139 tests.
- Broader Learning, Graph, Contacts, module lifecycle, and workspace regressions
  passed 839 tests. One inherited Contacts legacy migration assertion failed and
  was reproduced on baseline commit `8464912`.
- Ruff, diff whitespace, and shell syntax checks passed. The exact wheel passed
  15 installed CLI calls outside the checkout, including an upgrade from the
  previous installed wheel, and the bundled protocol example passed.
- The shell installer declined the disposable destination under sandbox ownership
  rules for `/home`. Independent QA and VM acceptance are pending.

## 2026-11-17 — Phase 1 foundation

**Status: IMPLEMENTED.** Learning is the active module. Contacts is complete by
user decision and reserved for future extensions; its business logic was unchanged.

- Integrated Learning with the existing catalog, installation/removal, exact
  workspace resolver and editable `.cerebro/learning/skills/skill.md`.
- Added independent SQLite storage, UUID4 database identity, schema v1, immutable
  numbered/checksummed migrations, atomic DDL/data rollback and verified backups
  for future risky migrations. Current tables: `learning_metadata`,
  `schema_migrations`. No domain or embedding tables were created.
- Added `cerebro learning --help`, `status`, `status --json`, `skill`, `-d` and
  the existing `modules learning` alias. Status validates without initialization,
  upgrade or repair. Unsupported WAL format is refused before SQLite can create
  sidecars; unknown schemas, copied identities and unsafe links fail closed.
- Documented architecture, all future entity boundaries, UUID/import rules,
  normalization, history, hierarchy and optional rebuildable semantic indexing in
  [Learning architecture](ARCHITECTURE.md). Phases 2–7 are PLANNED.
- Architecture consultation, documentation worker, independent QA and Security
  participated. Review findings were corrected and retested; no confirmed blocking
  code findings remain. No Hermes or VM review is claimed.

Verification:

- Full suite: **854 passed, 9 failed, 0 skipped** (163.85s). All nine failures
  are installation checks blocked by sandbox-mapped ancestor ownership. A synthetic
  newer-release fixture was updated from 0.3.0 to 0.4.0 for Engine 0.3.0.
- Learning/migration tests: **44 passed**, including an additional real-database
  service upgrade and old-binary rejection test added after the full-suite run.
- Final combined Learning/lifecycle/workspace regression: **164 passed** (11.20s).
- Independent QA: **163 passed** before that final additional test. Security:
  **43 passed** plus independent adversarial schema/WAL reproductions and retests.
- Ruff, whitespace/diff and shell syntax checks passed.
- Offline bundle: 28 package files and four scripts matched source, all wheel
  hashes verified. **22 installed CLI calls** outside checkout passed, including
  actual pip upgrade 0.2.1 → 0.3.0, two independent Learning workspaces, uninstall/
  reinstall, editable skill and preserved Contacts/registration data.
- Actual disposable shell installation attempted: exit 1, unsafe ancestor
  ownership at `/home` in this sandbox. Wheel checks are not Engine activation
  or VM installation acceptance. Production ownership checks were not relaxed.

Phase 1 delivery: Engine **0.3.0**, bundle
`dist/cerebro-0.3.0-learning-bundle-20261117-02`; previous candidate archived without
overwrite. `bash copy_to_vm.sh --print` selects the new candidate. Actual transfer,
installation and VM acceptance remain user-run; see [REAL_TEST.txt](../../REAL_TEST.txt)
for the current candidate.

Next: Phase 2 knowledge organization — domains/subdomains, concepts and M:N
membership, stable IDs, hierarchy moves/renames, CLI and migration from v1.
No concepts, assessments, lessons, quizzes, tutor, AI client, embeddings, vectors,
semantic search, server or cloud functionality is implemented in Phase 1.
