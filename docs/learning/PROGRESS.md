# Learning progress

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
