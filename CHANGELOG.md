# Changelog

## 0.4.0 — 2026-11-18

- Add workspace-local Core Graph foundation with identity-bound SQLite storage,
  checksum migrations, a module registry and reserved node identities.
- Initialize/validate Graph through authorized module installation; preserve it on
  uninstall and record module availability. Add read-only JSON `graph status/check`.
- Migrate Contacts to schema 7 with stable internal entity UIDs, verified migration
  backups and unchanged numeric IDs, groups and local relationships.
- Learning Phase 1 has no domain entities to migrate. Adapters, outbox, sync,
  relations, ranking and embeddings remain future work. See docs/graph/FOUNDATION.md.
