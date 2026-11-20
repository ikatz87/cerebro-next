# Learning Phase 6B release readiness

**Recommendation: NOT READY for official release.** A local candidate is prepared
for independent VM acceptance. A successful shell lifecycle on a normal Linux
account and independent Hermes acceptance are required before release. If the
release must upgrade previous Engine 0.4.5 builds in place, it also needs an
approved higher numeric Engine version. There are no known unresolved critical
Learning data-integrity defects in the tested paths.

The accepted source baseline is `f86c2ef76cd9b504517f677099932bdc311da267`.
Phase 6B uses Engine 0.4.5, Learning schema 8, and Graph Protocol v1.0.0.

| Category | Result | Evidence and limits |
| --- | --- | --- |
| Functional correctness | PASS | Public CLI workflow from registration to Search and Context, Graph and Trash restoration. |
| Data integrity | PASS | Focused domain tests, SQLite checks and preserved records across real historical wheels. |
| Migration safety | PASS | Consecutive and direct upgrades, hot-journal recovery, older binary rejection, retryable first initialization. |
| Graph compatibility | PASS | Protocol v1 tests, stable Concept nodes, rollback and replay tests. |
| Security | PASS WITH LIMITATIONS | Unsafe aliases, managed links and files are rejected. Trusted workspace ancestors and an ordinary Linux UID are required. |
| Workspace isolation | PASS WITH LIMITATIONS | Exact registered paths and IDs, no fallback. Workspaces are path-bound. Processes under the same Linux UID share that UID's filesystem access. |
| Installation and upgrades | PASS WITH LIMITATIONS | Hash-checked wheels, modeled lifecycle and real installed launcher pass. Three ordinary-shell integration cases require a different host. |
| Performance | PASS WITH LIMITATIONS | Bounded retrieval is practical at the measured scale. Synchronous Concept delivery scans the workspace and costs materially more than a read at 50,000 Concepts. |
| Documentation | PASS | Current behavior, recovery, bundle SHA-256 and test procedure are recorded. |
| Independent QA readiness | PASS WITH LIMITATIONS | Focused independent development QA completed. Hermes acceptance is pending. |

## Changes and regression audit

- Stage fresh Learning initialization until SQLite has committed and closed the
  schema. A failed or interrupted first install in a registered workspace
  previously left a zero-byte live database, so the next preflight rejected it.
  Reject a missing live database with retained live-name sidecars. A real orphaned
  hot journal can otherwise replay unrelated old pages into a newly published
  database.
- Reject explicitly selected symlink aliases and paths containing `..`. Previously
  canonicalization could route a request through a mutable alias into a different
  registered workspace. Managed storage link and ownership checks still apply.
- Skip the Graph upsert for an existing row with exact creation identity and
  unchanged lifecycle and revision. Retain rejection of a reused creation
  identity, the complete snapshot, missing-node handling and outbox replay.
- Use a fixed default wheel timestamp for offline builds. Two builds of the
  same accepted source previously produced different hashes and could trigger a
  same-version conflict. The installer still rejects different fingerprints.
- Repair two obsolete fixtures and audit sandbox preconditions precisely. Tests
  that model system ownership retain the actual installation code, layout and
  mode checks and real test ownership for all other paths.

The accepted 6A full run gave **1,262 PASS, 11 FAIL, 0 SKIP**, reproducing all
reported failures. Reproduce any row on a clean baseline checkout with
`python -m pytest -q -vv <file>::<test>`, substituting the file and exact
node ID from the table, with the pinned offline wheelhouse available.
`test_packaging.py` and `test_simple_install.py` refer to files under `tests/`.

| File and exact test | Accepted 6A | Root cause and classification | Data risk and 6B outcome |
| --- | --- | --- | --- |
| test_contacts_architecture.py · `test_explicit_migration_preserves_ids_audit_relations_and_metadata` | FAIL | The fixture moves a managed DB to the flat legacy path while retaining its managed receipt. The documented inventory marks that managed installation incomplete. | CLI refused access before writing. The test now expects the structured refusal and still proves explicit reinstall preserves IDs, audit, relations and profile metadata. PASS. |
| test_engine_lifecycle.py · `test_historical_release_upgrade_preserves_uninventoried_engine_files` | FAIL | Current bundle builder requires tester documents that did not exist in the real 0.1.0 checkout. Historical fixture error. | Baseline stopped before installing. The historical builder now creates the actual 0.1.0 runtime. Upgrade retains old Engine and workspace files. PASS. |
| test_packaging.py · `test_offline_install_runs_outside_checkout_and_ignores_injected_imports` | FAIL | Production installer refuses mapped UID 65534 on a system ancestor before installation. | No prefix or launcher writes on refusal. Positive full subprocess workflow SKIP here. Actual installed wheel and separate absolute launcher smoke passed. |
| test_packaging.py · `test_existing_resources_are_preserved[prefix]` | FAIL | Mapped system owner prevented the intended conflict check. Fixture also created an unsafe 0775 prefix under umask 0002. | Existing prefix preserved. With a private fixture prefix and modeled system owner, the expected unmanaged-prefix error is reached. PASS. |
| test_packaging.py · `test_existing_resources_are_preserved[launcher]` | FAIL | Mapped system owner prevented the expected launcher conflict. | Existing launcher preserved. Conflict verified with modeled system owner. PASS. |
| test_packaging.py · `test_existing_resources_are_preserved[dangling-launcher]` | FAIL | Mapped system owner prevented the expected symlink rejection. | Link and destination preserved. Rejection verified with modeled system owner. PASS. |
| test_packaging.py · `test_hash_mismatch_rolls_back_new_installation_and_preserves_other_files` | FAIL | Mapped system owner prevented reaching pip hash verification. | No install writes on refusal. Real hash mismatch, rollback and unrelated-file preservation verified with modeled system owner. PASS. |
| test_packaging.py · `test_missing_bundle_is_rejected_without_creating_prefix` | FAIL | Mapped system owner took precedence over missing bundle diagnostics. | No writes. Intended rejection reached with modeled system owner. PASS. |
| test_simple_install.py · `test_single_command_install_with_default_destinations[python]` | FAIL | With UID 65534 on scratch ancestors, the real Python entrypoint stops at preflight. | No writes. Positive defaults and repeat through this entrypoint SKIP here. |
| test_simple_install.py · `test_single_command_install_with_default_destinations[shell]` | FAIL | With UID 65534 on scratch ancestors, the real Bash entrypoint stops at preflight. | No writes. Positive defaults and repeat through this entrypoint SKIP here. |
| test_simple_install.py · `test_invalid_layout_does_not_create_directories` | FAIL | Mapped system owner took precedence over nested prefix/launcher validation. | No writes. Intended layout error verified with modeled system owner. PASS. |

The nine affected tests take their scratch path under `/tmp`. The standalone
shell smoke also rejected the namespace-mapped `/home` on the default home
configuration path. The three positive subprocess skips apply only after the
tests confirm the real ownership refusal. Test-only system owner modeling
exercises additional real validation branches. The VM must use unmodified
ownership checks and authorized private scratch paths.

Final full suite, `python -m pytest -q -rs --tb=short`: **1,276 PASS,
0 FAIL, 3 SKIP**. Eight prior failures passed and three are the ownership
skips above. No new failures. The separate Learning, Contacts, Graph,
Protocol v1 and CLI group passed **885** cases. The installed candidate
passed the public CLI workflow and packaged Protocol v1 example outside
the checkout. Two builds produced byte-identical application wheels and
pinned requirements. Ruff, shell syntax, Git whitespace, `pip check`,
manifest hashes and packaged source checks passed.

Changed files by area:

- Runtime and build: `cerebro/modules/learning/storage.py`,
  `cerebro/core/profiles.py`, `cerebro/core/graph/registry.py` and
  `scripts/build_bundle.py`.
- Audit tools: `scripts/audit_learning_migrations.py` and
  `scripts/benchmark_learning.py`.
- Tests: `tests/conftest.py`, `tests/test_learning.py`,
  `tests/test_learning_cli_acceptance.py`, `tests/test_graph_entities.py`,
  `tests/test_contacts_architecture.py`, `tests/test_engine_lifecycle.py`,
  `tests/test_packaging.py` and `tests/test_simple_install.py`.
- Operator and agent documentation: `README.md`, `REAL_TEST.txt`,
  `cerebro/modules/catalog/learning/SKILL.md`, and Learning's
  `DATABASE_DESIGN.md`, `DEVELOPMENT_ROADMAP.md`, `PROGRESS.md` and this report.

## Migration and data integrity

Run `python scripts/audit_learning_migrations.py <candidate-bundle>` from the
checkout with the historical bundles in `dist/history`. The audit installs
wheel packages with their pinned offline hashes into separate virtual environments
and checks their dependencies with `pip check`. Historical inputs cover every
schema version.

| Version | Historical bundle phase |
| --- | --- |
| 1 | Learning foundation, Engine 0.3.0, 20261117-02 |
| 2 | Learning 2A.1 QA, Engine 0.4.5 |
| 3 | Learning 2A.2 |
| 4 | Learning 2B.1 |
| 5 | Learning 2B.2 |
| 6 | Learning 3A |
| 7 | Learning Phase 4 |
| 8 | Learning Phase 5A |

The historical wheels create and populate a real workspace sequentially. The
candidate independently upgrades each preserved checkpoint v1–v7 to v8 and
reinstalls v8. The audit compares previous data and migration ledger prefixes,
database/profile UUIDs, Concept UUIDs and Graph nodes, verification history,
area parents, classification, Progress events, Sessions, Evidence,
memberships and tombstones. SQLite integrity and foreign keys are checked at
each checkpoint. The final historical-workspace reinstall preserves the Learning
database byte for byte. Separate Graph sync tests verify byte-idempotence. A real
v7 wheel refuses populated v8 with the workspace unchanged.

A real SIGKILL before v7→v8 commit leaves a hot rollback journal. The candidate
recovers the last committed state and reapplies the same migration with
identities intact. The first initialization crash case also proves no live
database is published before commit. Additional tests cover failure after partial
DDL, version and ledger mismatches, invalid definitions, failed backup/dependency
preflight, unsafe files and corrupt SQLite. A separate SQLite writer can force
`learning_database_error` after the busy timeout with unchanged committed data.
Retry after releasing the lock. Preserve mismatched backups or orphaned
sidecars for operator inspection. A zero-byte live database left by an
earlier binary still requires operator inspection.

Focused tests exercise active-name constraints, stable record IDs, verification
revisions, area cycles and subtree moves, retained and repeated membership
operations, projection/event agreement, sequence and atomicity, timestamp and
duration validation, retained-session reporting and unchanged declared Progress
after activity operations. Search and Context use one read-only transaction.
Tests verify ranking and pagination, inactive filtering, concurrent snapshot
behavior and byte-identical storage across reads.

## Graph and workspace boundaries

Learning commits the Concept change and its outbox revision in the same local
transaction. Graph then commits the validated node batch in its own database
before acknowledgement in Learning. A failure between commits retains the
durable revision, and retry reuses the existing node UID. `graph reconcile`
is read-only. Run `graph sync` after `graph_sync_pending` and retain the
returned Concept ID. Protocol v1.0.0 and Graph schema are preserved. Areas,
Progress, Sessions, Evidence and memberships produce no nodes or edges. Search
and Context never deliver Graph writes.

Workspace selection uses an existing canonical path, explicit or current,
without symlink aliases or parent traversal. A moved registration fails with
`profile_mismatch`, and moving it back preserves identity. Ownership, the
privacy of managed paths and records, and the no-fallback rule are checked.
Use trusted ancestors. Registration does not verify every ancestor's owner
and mode as the Engine installer does. Module uninstall preserves storage,
registration and editable Skills. Engine uninstall preserves external workspaces.

## Installation and compatibility

Use an absolute launcher, Python 3.12+ and venv/pip on Linux as an ordinary
user. Install the 6B candidate to a new private prefix and launcher directory.
The installer preflights Python and venv availability, validates
hash-pinned offline dependencies and preserves unrecognized files. Modeled
lifecycle tests cover fresh install, same-build repeat, different same-version
rejection, newer Engine activation, downgrade refusal and application removal
with workspace data preserved. The installed candidate wheel and bundled
Protocol v1 example also run outside the checkout. For the official procedure,
including package hash and independent acceptance gates, see [REAL_TEST.txt](../../REAL_TEST.txt).

## Performance

Run `python -m scripts.benchmark_learning --samples 15` from the checkout.
Synthetic inputs used the actual on-disk schema, foreign keys, constraints and
outbox triggers. Seed data included a 48-area hierarchy, active and retained
records, two or three events per declared Concept, and a high-fanout MQTT
Concept. At 50,000 Concepts, this target had 3,843 active Sessions and 3,851
active Evidence links. Learning and Graph files were about 338 and 14 MiB.

Measured on an Intel Core i7-14700F with 28 available logical CPUs, 31.2 GiB RAM,
Linux 6.17 x86-64, ext4 on NVMe, Python 3.12.3 and SQLite 3.45.1. Caches were warm.
Results are median/p95 in milliseconds over 15 samples per series, with the
nearest-rank p95. SQLite-driver time includes statements, result fetching, and
transactions in the actual operation, including validation and Graph checks.
CLI time includes a fresh process, application validation, I/O and JSON.
The `--version` CLI measured 91.845/100.723 ms.

Dataset row counts, including retained rows.

| Concepts | Areas | Classifications | Progress events | Current Progress | Sessions | Session memberships | Evidence | Evidence memberships |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 48 | 1,999 | 1,668 | 667 | 2,000 | 4,000 | 2,000 | 4,000 |
| 10,000 | 48 | 19,999 | 16,668 | 6,667 | 20,000 | 40,000 | 20,000 | 40,000 |
| 50,000 | 48 | 99,999 | 83,335 | 33,334 | 100,000 | 200,000 | 100,000 | 200,000 |

Candidate SQLite-driver and fresh CLI latency in milliseconds, median/p95.

| Operation | 1,000 SQLite | 1,000 CLI | 10,000 SQLite | 10,000 CLI | 50,000 SQLite | 50,000 CLI |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Concept Lookup | 0.284 / 0.292 | 96.340 / 102.351 | 0.285 / 0.299 | 96.743 / 103.507 | 0.290 / 0.359 | 96.063 / 104.379 |
| Search | 1.726 / 1.743 | 97.874 / 105.081 | 16.850 / 17.104 | 115.970 / 121.605 | 91.715 / 94.579 | 191.853 / 198.628 |
| Filtered Search | 0.448 / 0.471 | 95.302 / 105.668 | 1.317 / 1.328 | 98.736 / 111.782 | 5.295 / 5.485 | 105.139 / 110.318 |
| Unified Context (High Fanout) | 0.638 / 0.696 | 98.409 / 108.599 | 2.228 / 2.287 | 100.066 / 102.116 | 11.674 / 12.054 | 111.061 / 119.657 |
| Progress Lookup | 0.288 / 0.309 | 96.941 / 102.450 | 0.294 / 0.304 | 95.530 / 103.409 | 0.300 / 0.347 | 98.684 / 104.075 |
| Progress History | 0.305 / 0.336 | 95.263 / 101.209 | 0.307 / 0.326 | 98.040 / 112.340 | 0.308 / 0.323 | 96.609 / 104.817 |
| Session List | 0.302 / 0.317 | 95.888 / 106.192 | 0.310 / 0.331 | 96.948 / 104.620 | 0.307 / 0.314 | 97.270 / 107.066 |
| Evidence List | 0.365 / 0.378 | 96.155 / 101.601 | 0.375 / 0.385 | 98.158 / 104.026 | 0.393 / 0.414 | 97.330 / 103.034 |
| Graph Sync (Clean) | 11.717 / 11.850 | 111.867 / 132.938 | 119.870 / 123.437 | 236.196 / 242.911 | 866.890 / 881.300 | 1053.869 / 1107.419 |
| Graph Reconcile | 3.241 / 3.547 | 102.664 / 108.085 | 30.167 / 33.496 | 165.274 / 189.967 | 204.090 / 207.933 | 496.340 / 512.906 |
| Concept Create | 86.099 / 123.881 | 194.732 / 218.553 | 140.005 / 156.543 | 271.578 / 288.738 | 594.444 / 613.280 | 756.847 / 770.776 |

In-process baseline and candidate operation latency in milliseconds, median/p95.

| Concepts | Create 6A | Create 6B | Clean sync 6A | Clean sync 6B | Reconcile 6A | Reconcile 6B |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 75.817 / 103.772 | 101.854 / 112.363 | 19.084 / 19.690 | 14.942 / 15.602 | 7.367 / 12.617 | 7.302 / 9.502 |
| 10,000 | 238.428 / 268.577 | 154.820 / 175.769 | 187.742 / 193.432 | 133.721 / 142.064 | 80.571 / 84.297 | 62.366 / 63.905 |
| 50,000 | 859.200 / 906.546 | 650.885 / 677.055 | 1231.491 / 1459.380 | 937.905 / 951.420 | 387.700 / 395.360 | 380.982 / 387.431 |

Initial sync single observation and CLI peak RSS median/p95 in MiB.

| Concepts | Initial full sync ms (6A / 6B) | Create RSS MiB | Sync RSS MiB | Reconcile RSS MiB |
| ---: | ---: | ---: | ---: | ---: |
| 1,000 | 70.63 / 43.32 | 32.512 / 32.684 | 32.281 / 32.523 | 32.008 / 32.270 |
| 10,000 | 176.95 / 149.44 | 43.484 / 43.711 | 43.320 / 43.773 | 44.875 / 45.059 |
| 50,000 | 809.11 / 769.74 | 78.176 / 78.492 | 77.902 / 78.184 | 100.242 / 100.625 |

At 50,000 Concepts the median in-process create and clean sync both improved
about 24%. Reconcile follows its original path. Separate run variation is
visible at 1,000 Concepts. A paired comparison on the same 1,000-Concept
workspace, alternating the old and new upsert logic, measured clean sync at
19.202→15.222 ms and create at 76.456→73.706 ms median.

Unfiltered description search scans active rows and sorts matches. An area
filter can start from the active membership index. High-fanout Context uses
membership indexes and sorts matching activity rows. Deep offsets and cold
caches can cost more. Graph still validates the full authoritative snapshot,
with approximately linear clean-sync time and memory in the tested data.
Serial bulk creation that grows the workspace one Concept at a time incurs
roughly quadratic total Graph work. The benchmark does not cover concurrent
writers, dense manual Graph edges or cold-cache runs. These results describe
one host and data shape.
