# Changelog

## 1.0.0a5 — Internal Alpha 5 source candidate

- Target one clean offline Linux x86_64 installation. Bundle preparation
  and installed verification are pending. No public release, upgrade or
  parallel installation is planned for this trial.
- D adds local-owner CLI management of JSON module definitions, revisions,
  lifecycle, explicit rights and versioned records. Record operations include
  create, read, list, search, update and confirmed moves to Trash.
- R1 aligns CLI help and examples and covers confirmation of the exact
  module, record and version when moving records to Trash across modules.
- R2 adds one-time manual Recovery enrollment and shared snapshots for
  built-in and user-defined modules. Grants and activation remain separate.
  Ordinary writes require automatic backup after enrollment. Historical
  restore of shared generations remains internal and requires owner approval.

## 1.0.0a4 — Cerebro 1.0 Alpha 4 candidate

- Validate launcher and installation ancestors without reading shadow group
  credentials. Group-writable paths require a private alternative.
- Allow an explicit `--fix-launcher-permissions` option to clear group write
  from verified, user-owned `~/.local` and `~/.local/bin` when needed.
- Remove managed public launcher links on application uninstall and retain
  the private recovery manager.

## 1.0.0a3 — Cerebro 1.0 Alpha 3

- HOTFIX-002 verifies the installation prefix and the public launcher directory
  separately. Standard launchers work immediately when their verified directory
  is already on PATH.
- Report why the private prefix or private launchers are needed and print an
  activation command when the current shell cannot find Cerebro. The public
  installer leaves shell startup files untouched.

## 1.0.0a2 — Cerebro 1.0 Alpha 2

- HOTFIX-001 supports user-owned mode 775 installation and launcher ancestors
  when the local account databases establish a private group and the access ACL
  permits the check. Shared, world-writable and otherwise unsafe paths remain
  restricted, including the existing exception for root-owned sticky directories.
- Use a private prefix under HOME for a fresh default installation when the
  group on the standard path cannot be verified. Explicitly selected and
  known unsafe paths are still rejected. Rejected preflights create no
  installation or public launchers.

## 0.4.28 — Accepted and frozen

- Integrate the Assets groups and AI retrieval lines into one release.
- Mark Assets Group Management **ACCEPTED / FEATURE FROZEN** after
  independent functional acceptance and targeted Graph verification, with
  zero confirmed remaining Assets defects.
- Accept the functionality integrated from 0.4.27 after independent VM
  verification of all 22 cases across four plans. Freeze the verified Engine
  source under `cerebro-cli-frozen-v1` with the owner's approval.
- Designate one verified package by source commit and checksums. The root
  VM transfer stages and validates the next candidate before activation.

## 0.4.27 — AI-G and AI-H candidate

- Add read-only `entity get REFERENCE` for registered owner readers.
- Add deterministic `search --query TEXT` with module and entity-type filters,
  bounded results and per-module coverage. Include structured Projects records.
- Prefer `MODULE search --query TEXT` and preserve existing search syntax.
- Update the Application Skill and document independent phase acceptance.
  Release is pending the 0.4.26 checkpoint and candidate acceptance.

## 0.4.26 — Assets group management

- Add Assets 1.3.0, user-defined location and purpose groups, optional primary
  asset membership, workspace-local statistics, and recoverable group Trash.
- Migrate Assets SQLite to schema 4 in a transaction. Existing data, custom
  properties, historical Trash, and Graph identities are preserved.
- Register `assets:group:GROUP_UUID` for explicit relationships using Graph
  Protocol 1.0.0. Assets SQLite remains authoritative for membership.
- Default Assets list, find and search to compact, paginated discovery. Add
  combined group filtering, standard and full views, and last-N retrieval.
  Individual asset get continues to return complete records.
- Update the editable Assets skill and [CLI contract](docs/assets/CLI.md).
  Independent acceptance was recorded in the integrated Engine 0.4.28 candidate.

## 0.4.25 — Stable, Shopping S1 accepted

- Record independent Hermes acceptance with 12 PASS, 0 FAIL, 0 BLOCKED,
  and no confirmed defects. Freeze Shopping 1.0.0, defer Shopping S2, and
  retain the Graph Protocol 1.0.0 freeze. See the [acceptance record](REAL_TEST.txt).
- Add Shopping 1.0.0 with SQLite schema 1, shopping lists and wishlists,
  exact quantities and prices, duplicate pending protection, confirmed
  purchases, bounded retrieval and recoverable Trash.
- Register Shopping list and item nodes on Graph Protocol 1.0.0, preserve
  relationships through lifecycle changes, and support workspace-aware help
  and offline reinstall with preserved data.
- Document the [Shopping CLI](docs/shopping/CLI.md). Record Cerebro AI Skill
  Architecture as the next proposed planning stage.

## 0.4.24 — Stable, Notes N1 accepted

- Record owner acceptance of Notes N1 and freeze Notes 1.0.1. Independent
  Hermes acceptance returned ACCEPT with 20 PASS, 0 FAIL, 0 BLOCKED and
  1 NOT TESTED across 21 scenarios, with zero confirmed remaining defects.
  Scenario 02 was untested by Hermes. The existing-data upgrade was covered
  separately by developer verification. See `REAL_TEST.txt` at commit
  `f85c67f8eec026ef38671554562407d56cb52a00`.

- Default Notes list, find and recent items to IDs and titles. Preserve explicit
  standard and full views, full get by default and the existing pagination envelope.
- Add `notes list --last N` for the first page in latest-update order and allow
  `notes find` with metadata filters alone.
- Document descriptive titles, literal stdin with quoted heredocs and the shared
  workspace permission contract. Notes 1.0.1 uses SQLite schema 1 and Graph
  Protocol 1.0.0.

## 0.4.23 — Notes N1 candidate

- Add Notes 1.0.0 with workspace-local SQLite schema 1, Unicode text search,
  bounded views, optional metadata, and atomic append.
- Add recoverable Trash, optional Graph Protocol 1.0.0 relationships and
  durable synchronization recovery under the original note UUID.
- Integrate Notes with workspace-aware help and module discovery. Document
  [the Notes CLI](docs/notes/CLI.md) and prepare independent VM acceptance.

## 0.4.22 — Stable

- Mark Workspace-aware Help **ACCEPTED / FEATURE COMPLETE**. Independent
  Hermes functional acceptance returned ACCEPT with 15 PASS, 0 FAIL,
  0 BLOCKED, and zero confirmed defects. The tested candidate was accepted
  without corrective application changes. See `REAL_TEST.txt` at commit
  `505c2799b94b53d5c86fed03c9597fb8dac97b96`.

- Show active workspace modules and initialized Graph infrastructure in root
  help. Accept explicit workspace selection with `cerebro -d PATH --help`.
- Keep module discovery in `cerebro modules list` and document the
  workspace-independent `cerebro calendar now` command in root help.
- Keep hidden commands registered and module-specific help available before
  installation. Generate root help read-only.

## 0.4.21 — Calendar C1 accepted

- Record owner acceptance of the existing candidate after 11 independent
  Hermes targeted retest passes, with zero failures or blockers. The
  reported duplicate creation was not reproduced, and the uninstall command
  behaved as documented with the `DELETE` confirmation. The candidate was
  accepted without corrective application changes. See `REAL_TEST.txt` at
  commit `770c505b505786becad380a6e810b6e40d6c3c51`.
- Mark Calendar 1.0.0 **STABLE / FEATURE FROZEN** and Calendar C2 **DEFERRED**.

- Add Calendar 1.0.0 and SQLite schema 1 for workspace-local timed and all-day
  events, rescheduling, literal search, bounded views, and recoverable Trash.
- Add the workspace-independent `calendar now` command and timezone-aware
  today, tomorrow, week, month, upcoming, and past queries.
- Register `calendar:event:EVENT_UUID` under Graph Protocol 1.0.0 with
  durable synchronization and preserved relationships through Trash and
  reinstall. Ship the [Calendar CLI contract](docs/calendar/CLI.md) and skill.

## 0.4.20 — Tasks T1 accepted

- Record the owner's acceptance following independent Hermes functional CLI
  testing and targeted retesting. The retest verified the existing
  implementation without corrective application changes.
- Mark Tasks 1.0.0 **STABLE / FEATURE FROZEN** and Tasks T2 **DEFERRED**.
- Clarify workspace permissions, Graph endpoint identifiers, and directed
  and symmetric relationship ordering. See the [Tasks CLI contract](docs/tasks/CLI.md)
  and [acceptance record](REAL_TEST.txt).
- Add Tasks 1.0.0 and SQLite schema 1 for workspace-local planning,
  confirmed historical activities, priorities, deadlines and recoverable Trash.
- Compute deterministic completion counts and elapsed durations on demand,
  with activity filters, local completion dates and weekday or hour grouping.
- Register stable task entities and durable lifecycle delivery with Graph
  Protocol 1.0.0. Ship the Tasks CLI contract and agent skill.

## 0.4.19 — Projects P1–P5 accepted

- The owner reported **ACCEPT** from the independent Hermes functional CLI
  retest of Projects P4 and P5. Projects 1.3.0 is **STABLE / FEATURE FROZEN**.
  P1–P5 are accepted and P6 is deferred. See the [Projects acceptance history](ROADMAP.md).
- The initial restore report arose from an incorrect assumption about
  confirmation arguments. Both Trash restore commands run without confirmation.
  Content rollback on an active record requires confirmation to execute and
  supports a read-only preview. The retest identified no implementation defect.

- Add Projects 1.3.0 with append-only record snapshots, paginated history
  and full lookup by revision UUID.
- Upgrade Projects SQLite to schema 3 transactionally, assigning one
  migration baseline to every existing record, including records in Trash.
- Add expected-revision checks, declared change metadata and a read-only
  rollback preview. Confirmed rollback appends a revision and preserves history.
- Preserve current-state retrieval, independent Trash lifecycles and
  Graph Protocol 1.0.0. Refresh the shipped Projects skill on module install.

## 0.4.18 — Projects P3 candidate

- Add Projects 1.2.0 with read-only project summary and statistics, recent
  records and context packages with explicit record and character limits.
- Add multi-type and UTC date filters to record list and find while retaining
  the existing default record payload and ordering. Add short and standard
  record views alongside full output.
- Keep Projects SQLite schema 2 and Graph Protocol 1.0.0.

## 0.4.17 — Projects P2 candidate

- Add Projects 1.1.0 with nine structured record types, literal Unicode
  search, pagination, and recoverable deletion independent of project Trash.
- Upgrade Projects databases from SQLite schema 1 to 2 through module
  installation. Retain project metadata and refresh the shipped Projects skill.
- Preserve Graph Protocol 1.0.0 and workspace-local operation.

## 0.4.14 — B5 final candidate

- Bound workspace lock waits and report contention with retry guidance.
- Use recorded skill paths for installed module maintenance and show the
  correct skill path in uninstall previews.
- Freeze the published Bills migration inputs and improve CLI discovery and
  workflow documentation. Bills remains at 1.6.0 and schema 5.

## 0.4.0 — 2026-11-18

- Add workspace-local Core Graph foundation with identity-bound SQLite storage,
  checksum migrations, a module registry and reserved node identities.
- Initialize/validate Graph through authorized module installation; preserve it on
  uninstall and record module availability. Add read-only JSON `graph status/check`.
- Migrate Contacts to schema 7 with stable internal entity UIDs, verified migration
  backups and unchanged numeric IDs, groups and local relationships.
- Learning Phase 1 has no domain entities to migrate. Adapters, outbox, sync,
  relations, ranking and embeddings remain future work. See docs/graph/FOUNDATION.md.
