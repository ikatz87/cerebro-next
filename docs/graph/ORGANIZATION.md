# 0.4.3 organization review

Inspection of tracked source, tests and docs identified these large files before
implementation (bytes; Python line counts):

| File | Size | Decision |
| --- | --- | --- |
| `cerebro/modules/contacts.py` | 43,386; 835 lines | Defer further split of domain/storage orchestration; existing groups, transfer, skill and storage components are already separate. Traversal does not need this file. |
| `cerebro/core/main_router.py` | 42,253; 834 lines | Defer moving Contacts/module/service handlers; existing tests and wrappers depend on router symbols and monkeypatch composition. New context handlers live outside it. |
| `cerebro/core/modules.py` | 30,288; 603 lines | Defer lifecycle/security refactor; authorization and installation invariants are unrelated to BFS. |
| `tests/test_contacts.py` | 25,714 | Keep stable domain suite; new traversal, CLI and scale suites are independent files. |
| `tests/test_contacts_pkm.py` | 23,955 | Keep PKM regressions independent of Graph inspection. |
| `tests/test_engine_lifecycle.py` | 22,267 | Preserve historical installation fixtures and tests. |
| `docs/learning/DATABASE_DESIGN.md` | 21,761 | Preserve design history; index explicitly distinguishes proposed and implemented behavior. |
| `docs/graph/RELATIONSHIPS.md` | 16,135 | Keep 0.4.2 contract; link to new traversal reference rather than duplicate it. |

Existing Graph files were already 5..238 lines. Extracted shared connection,
indexed relationship SQL, type lookup and lifecycle serialization from
`relationships.py` into `relationship_queries.py` so traversal and relationships
use one policy. Existing relationship function names/import paths remain intact,
including imported internal helpers. Migrations and SQL definitions are unchanged.
The new BFS and context CLI composition have independent files and tests.

`docs/README.md` supplies a subsystem map; AGENTS.md links it and focused checks.
A Contacts agent can start with its own handlers/storage; a traversal agent can
start with Graph alone. No broad rename, public command move, dependency or generic
framework was introduced. Larger router/domain splits should be separate tasks
with explicit compatibility review rather than incidental changes to 0.4.3.

## 0.4.4 maintenance organization

Integrity diagnostics, authoritative reconciliation and controlled repair live
in `integrity.py`, `reconcile.py` and `repair.py`. Existing Graph CLI composition
selects universal module adapters; Core does not import module business schemas.
Maintenance read sessions are separate from writable synchronization sessions so
inspection cannot migrate or drain a source outbox. Existing registry identity
and outbox semantics remain shared with normal synchronization.

Start with [Integrity](INTEGRITY.md) for diagnostics and adapter access,
[Recovery](RECOVERY.md) for safe application/interruption behavior and
[Purge design](PURGE_DESIGN.md) for proposed administrative deletion. The latter
contains no executable 0.4.4 deletion contract. No unrelated Contacts/router
split or Universal Module SDK is introduced.
