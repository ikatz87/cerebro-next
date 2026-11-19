# Documentation map

Read only the subsystem needed for the current task. Root README.md covers setup,
commands and checks; PRODUCT.md covers requirements; ROADMAP.md covers delivered
scope; WORKFLOW.md covers development and VM delivery. REAL_TEST.txt is the current
candidate's acceptance plan, not a permanent architecture specification.

| Task | Entry point | Implementation / focused tests |
| --- | --- | --- |
| Graph integrity / recovery | [Integrity](graph/INTEGRITY.md), [Recovery](graph/RECOVERY.md) | `core/graph/integrity.py`, `reconcile.py`, `repair.py`; focused maintenance tests |
| Future permanent deletion (design only) | [Purge proposal](graph/PURGE_DESIGN.md) | No executable purge command in 0.4.4 |
| Graph context and BFS | [Traversal](graph/TRAVERSAL.md) | `core/graph/traversal.py`, `cli_context.py`; `test_graph_traversal*.py`, `test_graph_context_cli.py` |
| Graph resolution / typed links | [Relationships](graph/RELATIONSHIPS.md) | `core/graph/resolver.py`, `relationships.py`, `relationship_queries.py`; `test_graph_resolution.py`, `test_graph_relationship*.py` |
| Module integration / compatibility | [Protocol v1 (authoritative)](graph/PROTOCOL_V1.md), [Module authoring](modules/MODULE_AUTHORING.md) | Public `module_sdk/`; trusted `modules/registration.py`; `tests/protocol_v1/` |
| Graph database / migrations | [Foundation (historical)](graph/FOUNDATION.md), then current references above | `core/graph/storage.py`, `migrations.py`; `test_graph_foundation.py` |
| Contacts | Root README.md Contacts commands | `modules/contacts.py`, `contacts_groups.py`, `contacts_transfer.py`, `contacts_skill.py`, `modules/storage/`; `test_contacts*.py` |
| Learning | [Architecture](learning/ARCHITECTURE.md), [database design](learning/DATABASE_DESIGN.md), [roadmap](learning/DEVELOPMENT_ROADMAP.md) | `modules/learning/`; `test_learning*.py` |
| Installation / workspace | Root README.md, WORKFLOW.md | `core/modules.py`, `profiles.py`, `scripts/install_cli.py`; `test_module*.py`, `test_workspace*.py`, `test_packaging.py` |
| VM acceptance | [Tester entry point](testing/TESTER_README.md), root REAL_TEST.txt | `scripts/build_bundle.py`, `copy_to_vm.sh` |

Implementation paths are relative to `cerebro/`; test paths are relative to
`tests/`. Historical design documents may describe proposals beyond current scope.
