# Documentation map

The [Cerebro user guide in Serbian](user-guide/README.sr.md) is the entry point for user tutorials.

Native tool authors: [discoverability standard and 67-tool audit](NATIVE_TOOL_STANDARDS.md).

Read only the subsystem needed for the current task. Start with the root
[README](../README.md) for setup and commands, [PRODUCT](../PRODUCT.md) for
requirements, [ROADMAP](../ROADMAP.md) for delivered scope, and
[WORKFLOW](../WORKFLOW.md) for development and VM delivery.

| Task | Entry point | Implementation / focused tests |
| --- | --- | --- |
| Workspace backup and retention | [Public recovery CLI and settings](RECOVERY_RETENTION.md) | `recovery_retention.py`, `recovery_cli.py`; `test_recovery_retention.py` |
| REC-2 consistent snapshots | [Publication, validation, measurements and limitations](RECOVERY_SNAPSHOTS_REC2.md) | `recovery_snapshots.py`, `recovery_validation.py`; `test_recovery_snapshots.py` |
| REC-1 recovery storage | [Contracts, scope and local verification](RECOVERY_STORAGE_REC1.md) | `recovery_storage.py`; synthetic `test_recovery_storage.py`; no mutation hooks or snapshots |
| A6-R2 stabilization | [Implementation, coverage, security and acceptance](testing/A6_R2_STABILIZATION_IMPLEMENTATION.md), [MCP workflows](MCP_STDIO_NG911.md#a6-r2-permission-aware-workflows) | Endpoint grants; MCP-only registry; 119/53 default tools; independent acceptance required |
| A6.0 pre-Alpha | [Independent procedures](testing/A60_ACCEPTANCE.md), [baseline evidence](testing/A60_VERIFICATION_REPORT.md), [R1 remediation and candidates](testing/A60_R1_REMEDIATION.md) | A6.0 LOCAL VERIFIED — READY FOR INDEPENDENT ACCEPTANCE; full feature freeze; independent acceptance not started |
| ARCH-1 / workspace architecture | [Approved A0 baseline, phase boundaries and A1 gate](ARCH1_BASELINE.md), [WS-D1 evidence and traceability](testing/ARCH1_WSD1_TRACEABILITY.md) | A0 VERIFIED / COMPLETED; ARCH-1 frozen; [A1 implemented, acceptance pending](WORKSPACES_A1.md) |
| Private Python lifecycle / DIST-1 | [ACCEPTED / VERIFIED checkpoint](testing/DIST1_ACCEPTANCE_CHECKPOINT.md), [Runtime lifecycle and recovery](testing/DIST1_RUNTIME_LIFECYCLE.md), [PORT-4/5 acceptance](testing/PORT45_ACCEPTANCE_CHECKPOINT.md) | `scripts/dist_install.py`, `private_runtime.py`; `test_dist_lifecycle.py` |
| Linux portability / PORT-4 | [PORT-3 acceptance](testing/PORT3_ACCEPTANCE_CHECKPOINT.md), [multi-architecture build and Pi acceptance](testing/PORT4_MULTIARCH.md) | `scripts/multiarch_bundle.py`, `scripts/locks/`; `test_multiarch_bundle.py` |
| AI-Native Architecture | [Roadmap and contracts](AI_NATIVE_ARCHITECTURE.md) | AI-G retrieval, AI-H cross-module search, and AI-D syntax |
| NG1 native tools | [Python API, Notes tools, and result contract](NATIVE_TOOLS_NG1.md) | `native_tools.py`, `application/`, `test_native_tools.py` |
| MCP client integration | [Manual setup, verification and binding lifecycle](MCP_INTEGRATION.md) | Generic JSON, Hermes YAML and optional managed setup |
| A3 persistent MCP | [Binding administration, authorization and generic configuration](WORKSPACES_A3.md), [local evidence](testing/A3_IMPLEMENTATION_REPORT.md) | Implemented on task branch; independent acceptance deferred |
| NG9.1.1 MCP stdio | [Commands, client configuration and runtime limits](MCP_STDIO_NG911.md) | `integrations/mcp_server.py`, `scripts/next_install.py`; `test_mcp_server.py` |
| NG9.2 independent acceptance | [ACCEPTED / VERIFIED checkpoint](testing/NG92_ACCEPTANCE_CHECKPOINT.md), [non-blocking usability findings](testing/NG92_USABILITY_FINDINGS.md) | Owner-confirmed VM results and Hermes functional acceptance with `gemma4:26b`; sealed candidate preserved |
| Public CLI navigation | [Discovery and preferred syntax](CLI_DISCOVERY.md), [Graph skill](skills/GRAPH.md) | Capabilities, retrieval hints, error recovery and migration |
| Cerebro skill distribution (CT-02R) | [Separate VM transfer and agent loading](skills/AGENT_SKILL_DISTRIBUTION.md), [focused report](testing/CT02R_SKILL_DISTRIBUTION_REPORT.md), [ten evaluation scenarios](testing/ct02r/SCENARIOS.md) | Portable CT-01 directory; no application or agent-profile lifecycle integration |
| Cerebro MCP agent operations (CT-01) | [Official Cerebro Agent Skill](skills/cerebro-agent/SKILL.md), [validation report](testing/CT01_AGENT_SKILL_REPORT.md), [Hermes plan](testing/CT01_HERMES_EVALUATION.md) | Model-independent MCP guidance; progressive domain references and synthetic traces |
| Agent workflows across Cerebro | [Cerebro Application Skill](skills/cerebro-application/SKILL.md) | Workspace selection, module routing, prerequisites, Graph, and result verification |
| Graph integrity / recovery | [Integrity](graph/INTEGRITY.md), [Recovery](graph/RECOVERY.md) | `core/graph/integrity.py`, `reconcile.py`, `repair.py`; focused maintenance tests |
| Future permanent deletion (design only) | [Purge proposal](graph/PURGE_DESIGN.md) | No executable purge command in 0.4.4 |
| Graph context and BFS | [Traversal](graph/TRAVERSAL.md) | `core/graph/traversal.py`, `cli_context.py`; `test_graph_traversal*.py`, `test_graph_context_cli.py` |
| Graph resolution / typed links | [Relationships](graph/RELATIONSHIPS.md) | `core/graph/resolver.py`, `relationships.py`, `relationship_queries.py`; `test_graph_resolution.py`, `test_graph_relationship*.py` |
| Module integration / compatibility | [Protocol v1 (authoritative)](graph/PROTOCOL_V1.md), [Module authoring](modules/MODULE_AUTHORING.md) | Public `module_sdk/`; trusted `modules/registration.py`; `tests/protocol_v1/` |
| Graph database / migrations | [Foundation (historical)](graph/FOUNDATION.md), then current references above | `core/graph/storage.py`, `migrations.py`; `test_graph_foundation.py` |
| Contacts | Root README.md Contacts commands | `modules/contacts.py`, `contacts_groups.py`, `contacts_transfer.py`, `contacts_skill.py`, `modules/storage/`; `test_contacts*.py` |
| Learning | [Phase roadmap](learning/DEVELOPMENT_ROADMAP.md), [architecture](learning/ARCHITECTURE.md), [database design](learning/DATABASE_DESIGN.md), [Phase 1 progress](learning/PROGRESS.md) | `modules/learning/`; `test_learning*.py` |
| Bills | [Data integrity and recovery](bills/B5.2.md), [Comparative analytics](bills/B4C.md), [Statistics](bills/B4B.md), [Providers and payment metadata](bills/B4A.md), [Payments](bills/B3.md), [Recurring Bills](bills/B2.md), [individual bills](bills/B1.md) | `modules/bills/`, `test_bills*.py` |
| Assets | [CLI, groups and lifecycle](assets/CLI.md), [Custom properties](../README.md#assets-custom-properties) | `modules/assets/`, `catalog/assets/`; `test_assets.py` |
| Companies | [Usage and Graph](../README.md#companies), `cerebro companies skill` | `modules/companies/`, `catalog/companies/`; `test_companies.py` |
| Projects | [Registry](../README.md#projects), [record CLI and migration](projects/RECORDS.md), `cerebro projects skill` | `modules/projects/`, `catalog/projects/`; `test_projects.py`, `test_project_records.py` |
| Calendar | [CLI and temporal rules](calendar/CLI.md), `cerebro calendar skill` | `modules/calendar/`, `catalog/calendar/` |
| Notes | [CLI, search and recovery](notes/CLI.md), `cerebro notes skill` | `modules/notes/`, `catalog/notes/`, `test_notes*.py` |
| Shopping | [CLI and lifecycle](shopping/CLI.md), `cerebro shopping skill` | `modules/shopping/`, `catalog/shopping/`, `test_shopping*.py` |
| Tasks | [CLI and counting rules](tasks/CLI.md), `cerebro tasks skill` | `modules/tasks/`, `catalog/tasks/`; `test_tasks.py` |
| Links | [Usage](../README.md#links-bookmarks), `cerebro links skill` | `modules/links/`, `catalog/links/`; `test_links.py` |
| Installation / workspace | Root README.md, WORKFLOW.md | `core/modules.py`, `profiles.py`, `scripts/install_cli.py`; `test_module*.py`, `test_workspace*.py`, `test_packaging.py` |
| NG5 native tools and CLI | [Native inventory](NATIVE_TOOLS_NG5.md), [CLI output](CLI_OUTPUT.md), [Hermes binding](testing/NG5_HERMES.md) | `cerebro/application/`, `cerebro/next_cli.py` |
| Hermes real-runtime compatibility | [NG6.2.1 adapter](HERMES_INTEGRATION_NG621.md), [isolated Podman lab](testing/HERMES_INTEGRATION_LAB.md) | `cerebro/integrations/hermes_runtime.py`, `integrations/hermes/lab/` |
| Next VM acceptance | [Delivery and installation](testing/NEXT_DELIVERY.md), [NG5.4 profile installation acceptance](testing/NG54_REAL_TEST.txt), [NG5 acceptance checklist](testing/NG5_REAL_TEST.txt), [NG4 acceptance](testing/NG4_REAL_TEST.txt), [NG3 acceptance](testing/NG3_REAL_TEST.txt), [Hermes plugin migration](testing/NG4_HERMES.md) | `scripts/next_candidate.py`, `copy_to_vm.sh` |
| Legacy VM acceptance | [Historical candidate reports](../REAL_TEST.txt), [tester entry point](testing/TESTER_README.md), [legacy transfer notes](testing/kopiranje-vm.txt) | `codex-cli` checkout |

Timeline TL-2: [contextual Contacts creation and durable recovery](TIMELINE_TL2.md).

Timeline TL-1: [architecture, public interfaces, recovery and remaining scope](TIMELINE_TL1.md).
Implementation: `cerebro/modules/timeline/`, `cerebro/application/context.py`;
focused checks: `tests/test_timeline.py`, `tests/test_context_operations.py`.

Implementation paths are relative to `cerebro/`; test paths are relative to
`tests/`. Historical design documents may describe proposals beyond current scope.

Historical references include the [Contacts Hermes acceptance plan](testing/HERMES_TEST_PLAN.md),
the [Engine 0.2.1 reference in Serbian](archive/CEREBRO_DOCUMENTATION.md), and the
[Engine 0.2.1 Contacts acceptance checklist](archive/test_test.md).

- [A2 production initialization and module lifecycle](WORKSPACES_A2.md)
- [A3 persistent MCP bindings and generic configuration](WORKSPACES_A3.md)

- [A4 managed Hermes MCP setup](HERMES_MCP_A4.md): explicit profiles/workspaces, grants, YAML compatibility and recovery.

- [A5 shared installation and private Release retrieval](INSTALLATION_A5.md): DIST-1 lifecycle, public commands, migration and trust.
