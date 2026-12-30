# Implementation and acceptance status

Status refers to the current working tree, including consolidated Contacts and
lifecycle work, not necessarily main. Product/design: PRODUCT.md. Procedures:
WORKFLOW.md. Current VM commands/artifact: REAL_TEST.txt.

**UX011 — retained Contacts schema 9 to 10 (1.0.0a5 source).** Implemented
on `feature/bts-schema-core` from `c42f9d05`. The owner can inspect a
registered workspace, review unresolved roles and explicitly confirm a
protected conversion. Individual built-in installation remains refused.
See the [owner walkthrough](docs/user-guide/WORKSPACE_MIGRATION.sr.md)
and [technical contract](docs/WORKSPACES_A2.md#migration-requirements).

Hermes reported focused synthetic source passes for preservation, refusal
and race controls, rollback, committed changes with pending Recovery,
the current-schema no-op and CLI presentation. The latest runs cover
built-in guidance and refusal (3), the narrow preview and readability
regressions (57), and preview parity (4). These are separate run counts.
Final help, inventory, affected regressions, documentation and guide replay
remain open. See [current evidence and gates](REAL_TEST.txt).

Git review and publication, a fresh verified package and sole VM application
replacement are subsequent steps. The existing v2 workspace still needs
owner decisions about relationship meanings and genuine local confirmation.
Its migration and verification are pending. V2-FULL001 T1–T6 have not begun.

**Earlier UX010 — Timeline history (1.0.0a5).** At handoff the source awaited
independent Hermes VM review. The scope covers descendant defaults, explicit continuation,
bounded history and connections, display timezones and revision-checked
placement changes. See the [walkthrough](docs/user-guide/TIMELINE.sr.md).
Git and internal BTS package verification remain separate gates. No installation,
existing workspace migration or owner acceptance is implied.

**Earlier UX009 — Contacts relationship vocabulary (1.0.0a5).** At handoff the
source awaited independent Hermes VM review. The scope covers new empty workspaces, registered
types, direction, typed transitions, history and reviewed exclusions. Git and
internal BTS package verification were separate gates. Existing workspace
upgrades, installation and owner acceptance remained open at that checkpoint.

RELEASE-2B stale MCP binding revocation: **INDEPENDENT HERMES VM ACCEPTANCE PASSED
WITHIN THE REPORTED SCOPE**.
All reported MCP integration and authorization checks passed on candidate
`ng-75dd8e8976bf581954f8dcee6b4dd27dea3851fc`. Successful stale-binding
revocation passed locally and remains independently unverified because the
tester could not provision a disposable stale binding. See
[the independent Hermes VM acceptance record](REAL_TEST.txt).

RELEASE-1 workspace recovery storage management: **OWNER VM ACCEPTANCE PASSED
WITHIN THE REPORTED SCOPE — FINAL FULL REGRESSION PENDING**.
The owner confirmed acceptance for candidate
`ng-2f903810d431ebade5860875a8ccebefc88ffa9f`, covering cross-version upgrade,
uninstall and offline reinstallation, preservation of workspace data and
recovery history, automatic backup and baseline creation, manual snapshots,
retention preview and authorized cleanup, automatic retention policy behavior,
and generation protection. The final Graph integrity check reported zero
issues.

Uninstall preserved public launchers and the recovery manager. The intended
behavior still needs verification and documentation. Human-mode installation
output is excessively verbose, and the cause of the original `runtime_corrupt`
error remains unverified. See [the owner VM acceptance record](REAL_TEST.txt).

REBRAND-1 Cerebro rebranding: **MANUAL VM ACCEPTANCE PASSED WITHIN THE REPORTED
SCOPE**.
The owner confirmed acceptance for candidate
`ng-649a29560983e7a55c5949246cbe7b9cee56bab0`, covering clean installation in
a new private prefix, launcher migration protection, both CLI generations,
workspace and Graph identity preservation, repeated installation with stable
installation identity and data availability, and automatic recovery snapshots.
The original installation still reports `runtime_corrupt`, with the exact cause
unverified. The new installation did not reproduce the error. Cross-version
upgrade was later verified on the RELEASE-1 candidate. See
[the manual VM acceptance record](REAL_TEST.txt).

REC-6 recovery stabilization: **VM AND INDEPENDENT HERMES MCP ACCEPTANCE PASSED
WITHIN THE REPORTED SCOPE — FINAL RELEASE VERIFICATION PENDING**.
The owner confirmed acceptance for candidate
`ng-8a903adf0e3bedcb9acc1d9e287405f888023c75` on
`fix/rec6-recovery-stabilization`. The full regression on `8a903ad` and
independent VM verification of MCP revocation preservation after restore remain
pending. See [acceptance evidence and limitations](REAL_TEST.txt).

REC-3 automatic mutation protection: **IMPLEMENTED — INDEPENDENT ACCEPTANCE PENDING**.
See [REC-3 scope and measurements](docs/RECOVERY_MUTATIONS_REC3.md).

REC-2 consistent recovery snapshots: **IMPLEMENTED — INDEPENDENT ACCEPTANCE PENDING**.
Explicit full independent generations use SQLite Backup API, all supported module
databases (including disabled retained data), Graph and lifecycle metadata,
immutable durable publication and source/pointer-independent discovery.
See [REC-2 checks, measurements and limitations](docs/RECOVERY_SNAPSHOTS_REC2.md).
No automatic mutation hooks, restore orchestration, retention or background workers.
Candidate selectors are preserved; no promotion or integration is authorized.

REC-1 recovery storage: **IMPLEMENTED — INDEPENDENT ACCEPTANCE PENDING**.
Central per-user catalog, existing workspace UUID bindings, private metadata,
immutable generation/pending contracts and ordered UUID locking are isolated
from mutation execution. No snapshots, restore orchestration or retention runs.
See [REC-1 scope and evidence](docs/RECOVERY_STORAGE_REC1.md). Candidates remain
unselected; no promotion or integration is authorized.

Current architecture checkpoint: **ARCH-1 / A0 VERIFIED / COMPLETED (documentation only)**.
ARCH-1 is the **FROZEN IMPLEMENTATION BASELINE**; changes to its approved
contracts or phase boundaries require explicit owner approval.
The owner approved the revised architecture baseline on 2026-12-01. A1 is
**IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
The owner authorized integration of `d3d370b` into develop on 2026-12-01.
Independent VM and Hermes acceptance is deferred to consolidated pre-Alpha acceptance. See [A1 usage](docs/WORKSPACES_A1.md)
and [local evidence](docs/testing/A1_IMPLEMENTATION_REPORT.md). No implementation is part of A0. See [the baseline and A1 acceptance criteria](docs/ARCH1_BASELINE.md)
and [WS-D1 evidence/limitations](docs/testing/ARCH1_WSD1_TRACEABILITY.md).

Existing application work: **TL-1 IMPLEMENTED (partial boundary), acceptance pending**.
Timeline storage, hierarchy/events, Graph adapter, bounded retrieval and public
CLI/Native/MCP operations are implemented. Shared contextual LINK and conservative
FIND-OR-LINK discovery use existing Contacts operations; names never establish identity.
TL-2 contextual CREATE, FIND-OR-CREATE and durable creation replay are implemented
and integrated into `develop` with owner authorization (`2150f1b`, including `ade6dc8`).
Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
See [TL-2 contract](docs/TIMELINE_TL2.md). See [scope, decisions and limitations](docs/TIMELINE_TL1.md).
The full application feature freeze now applies; Graph Protocol 1.0.0 remains
FROZEN. Implementation tests do not
constitute TL-1 functional acceptance.

Last accepted project checkpoint: **DIST-1 ACCEPTED / VERIFIED**. Owner-confirmed
independent Raspberry Pi lifecycle acceptance returned OVERALL PASS; PORT-3,
PORT-4 and PORT-5 remain accepted. See the
[DIST-1 checkpoint](docs/testing/DIST1_ACCEPTANCE_CHECKPOINT.md).
The final DIST-1 source is `9f3cb27d30ef35417123eff97b4dc4375d06e97b`;
sealed DIST-1 candidates remain preserved. TL-1 is a separate application change.

Selected Next delivery checkpoint: **NG9.2 ACCEPTED / VERIFIED**, following
owner-confirmed independent VM acceptance and Hermes functional acceptance with
`gemma4:26b`.
Accepted candidate: `ng-0b97ef2fa0f4cb574f062d78f4a91fc4ac643086`.
See [the NG9.2 checkpoint](docs/testing/NG92_ACCEPTANCE_CHECKPOINT.md).
NG9.3 is NOT STARTED; this closure authorizes no further implementation.

## ARCH-1 architecture baseline — A0 complete

A0 is **VERIFIED / COMPLETED**. The owner confirmed checkpoint `19ba4ea` and
explicitly authorized integration into `develop`. ARCH-1 is the frozen
implementation baseline; this documentation acceptance does not certify A1 or
any new application behavior.

The frozen, owner-approved [ARCH-1 specification](docs/ARCH1_BASELINE.md) separates
a shared installation from multiple independent named/registered workspaces, explicit
selection/activation and persistent authorized MCP bindings. The CLI remains a
complete standalone interface; public domain commands, arguments, capabilities,
JSON outputs and skills remain compatible. Default authorized initialization
covers the accepted production modules; Timeline remains available but excluded
until implementation and acceptance are complete. Graph Protocol 1.0.0 and
DIST-1 installation/recovery guarantees remain preserved. Hermes Native Tools
remains frozen pending independent MCP replacement acceptance.

Phase boundaries: **A0** VERIFIED / COMPLETED (documentation) → **A1** workspace foundation →
**A2** default production initialization / **A3** persistent MCP bindings →
**A4** simplified Hermes setup and configuration compatibility → **A5**
distribution/authentication/trust → **A6** independent replacement acceptance.
A2/A3 depend on A1; A4 depends on A3; A6 covers the integrated result.
A2 is IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED,
integrated into `develop` with owner authorization on 2026-12-01 (`ee09ab5`).
See [A2 lifecycle](docs/WORKSPACES_A2.md) and [local evidence](docs/testing/A2_IMPLEMENTATION_REPORT.md).
A3 is IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED integrated into `develop` with owner authorization on 2026-12-01
(`506f18ba64b364d3699bb32457dd686f0262dbc7`).
See [A3 bindings](docs/WORKSPACES_A3.md) and [local evidence](docs/testing/A3_IMPLEMENTATION_REPORT.md).
A4 is IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED,
integrated into develop with owner authorization (`024e208`) on 2026-12-01.
See [A4 Hermes setup](docs/HERMES_MCP_A4.md) and [local evidence](docs/testing/A4_IMPLEMENTATION_REPORT.md).
A5 is IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED integrated into `develop` with owner authorization on 2026-12-01
(source `24de832665b3c177071b6ead3e6216c123f98bb5`).
See [A5 installation](docs/INSTALLATION_A5.md) and [local evidence](docs/testing/A5_IMPLEMENTATION_REPORT.md).
The historical A6.0 consolidated local pre-Alpha verification finished with **2663 PASS, 9 FAIL,
2 SKIPPED, 0 BLOCKED** unique automated cases and a separately confirmed schema-8
backup recovery defect. That historical gate was **REJECTED**; it is superseded
by the completed R1 local checkpoint below. See [the exact evidence and candidates](docs/testing/A60_VERIFICATION_REPORT.md).
A6.0-R1, integrated into `develop` with explicit owner authorization on 2026-12-02
(fast-forward through `8771472`, including `86e406b`), fixes the schema-8 recovery and interactive
directory-selection compatibility defects. Full local regression: **2684 PASS,
0 FAIL, 2 SKIPPED, 0 ERRORS**; the skips require the original B5.2 bundle.
A6.0-R1: **LOCAL VERIFIED / COMPLETED**.
A6.0: **LOCAL VERIFIED — READY FOR INDEPENDENT ACCEPTANCE**.
Independent acceptance has not started. The existing verified candidate
`ng-86e406b22edcba16a551df4130c72ccaf033c21c` is preserved without rebuilding. See [classifications, recovery evidence and new delivery](docs/testing/A60_R1_REMEDIATION.md).
A6-R2 full stabilization is implemented on `feature/a6-r2-stabilization` under
owner authorization against accepted investigation `ab8db18`. Endpoint-scoped MCP
authorization, permission guidance, production coverage and conservative administrative
fixes are included. Final local checks/delivery and the independent Luna/Gemma plan:
[A6-R2 evidence](docs/testing/A6_R2_STABILIZATION_IMPLEMENTATION.md). Integration into
develop and independent Hermes acceptance remain owner gates; prior candidates stay
available for rollback. No release or NG11 transition is included.
The specification defines the detailed boundaries and focused A1 acceptance gate.

Timeline default inclusion, A4 Hermes format compatibility, A5 GitHub Release
authentication/trust and the separate owner decision on Native Tools deprecation
after A6 are deferred and do not block A1. WS-D1 original evidence is unavailable;
the [traceability ledger](docs/testing/ARCH1_WSD1_TRACEABILITY.md) distinguishes
current repository observations, earlier owner-confirmed results and missing
originals. No WS-D1 test results are fabricated.

This checkpoint changes documentation only: no A1 implementation, regression
runs, candidate builds, artifact/selector updates, VM work or subagents. Earlier
freeze/development sections below retain historical scope; ARCH-1 is the current
frozen implementation baseline and does not authorize changing frozen public
domain, Graph or Hermes Native Tools contracts.

## Application freeze and AI interface development

Cerebro Engine 0.4.28 is **ACCEPTED / FROZEN**. The annotated tag
`cerebro-cli-frozen-v1` identifies the verified application source commit
`f5d30a025a2ac4ccaf528b406a361b84536d9bb7`. The freeze covers Core, all existing
modules, the public CLI, Graph Protocol 1.0.0, database schemas, the installer,
and application packaging. The authoritative release line verifies the sealed
0.4.28 package against this source and its original tester context.

The owner confirmed independent VM acceptance of the functionality integrated
from 0.4.27 and approved the freeze. All four plans and all 22 cases passed,
with zero failures, blocked or untested cases, and zero confirmed application
defects. Assets Group Management retains its separate acceptance. The
owner-confirmed summary and original report location are in
[REAL_TEST.txt](REAL_TEST.txt).

The `feature/ai-interface` branch starts at the frozen source commit. Its scope is
the MCP adapter, native structured tools, tool schemas and descriptions,
AI-oriented response formats, AI operational instructions, and Training Lab
evaluation and optimization. The interface is optional, local-first, isolated
to the selected workspace, and independent of Hermes and any specific AI
agent. See [the development workflow](WORKFLOW.md#application-freeze-and-ai-interface)
and [the AI architecture roadmap](docs/AI_NATIVE_ARCHITECTURE.md).

## Cerebro Next native tools

NG1 is **FUNCTIONALLY ACCEPTED** within the independently tested VM scope.
The owner reported 11 PASS, 0 FAIL, 0 BLOCKED and zero confirmed application
defects. See the [verified candidate checkpoint](docs/testing/NG1_ACCEPTANCE_CHECKPOINT.md).

NG2 is **ACCEPTED** within the independently tested functional scope on
Hermes Agent v0.22.2 with GPT-6 Luna. Authorization, profile isolation,
runtime schema comparison, upgrade and failure recovery checks remain open
for independent acceptance. See [the NG2 record](docs/testing/NG2_REAL_TEST.txt).

NG3 is **FUNCTIONALLY ACCEPTED** within the independently verified VM scope.
The owner reported successful installation and basic CLI operations for all 11
modules, Graph integrity, global search, canonical entity retrieval, bidirectional
CLI/native Notes interoperability and workspace path isolation. No functional
defects were confirmed. Upgrade persistence, Graph relationship creation,
backup/recovery, legacy isolation and control-profile isolation remain open for
independent VM acceptance. See [the NG3 checkpoint](docs/testing/NG3_REAL_TEST.txt).

NG4 is **FUNCTIONALLY VERIFIED** within the independently tested VM scope.
Hermes Plugin Doctor confirmed all four Notes registrations. Native creation, CLI
interoperability and Graph integrity passed. Independent multi-group
registration, upgrade persistence, authorization and failure recovery remain
open. See the [NG4 record](docs/testing/NG4_REAL_TEST.txt).

NG5 adds Learning and Projects to the production registry and standardizes
Next CLI presentation. See the [native inventory](docs/NATIVE_TOOLS_NG5.md),
[CLI output convention](docs/CLI_OUTPUT.md), and
[NG5 acceptance procedure](docs/testing/NG5_REAL_TEST.txt).

## AI-Native Architecture roadmap

[AI-G and AI-H](docs/AI_NATIVE_ARCHITECTURE.md) specify unified entity retrieval,
followed by deterministic cross-module search and the AI-D syntax follow-up.
The 0.4.27 implementation was independently accepted in Engine 0.4.28. See
[the independent AI-G/AI-H scenarios](docs/testing/HERMES_ENTITY_DISCOVERY.md).

## Engine 0.4.26 AI discoverability candidate

The application and Graph skills ship with the CLI. The capabilities command
lists modules and gives a compact view of primary operations, prerequisites
and workspace availability. Graph CLI context and targeted node reads link
back to owning records. Projects 1.4.0 (SQLite schema 4) adds project registry
entities using Graph Protocol 1.0.0. Existing UUIDs and structured record
history carry forward. See [CLI discovery](docs/CLI_DISCOVERY.md) and
[the independent acceptance plan](docs/testing/HERMES_DISCOVERABILITY.md).
Local regression covered 2,074 passing cases and three shell-installer
environment skips. Offline wheel execution and both 0.4.25 upgrade paths passed.
The independent discoverability checkpoint was completed on Engine 0.4.28.

## Assets Group Management accepted on Engine 0.4.28

| Scope | Status |
| --- | --- |
| Assets Group Management (Assets 1.3.0, SQLite schema 4) | **ACCEPTED / FEATURE FROZEN** |
| Graph Protocol 1.0.0 | FROZEN |

Assets gains workspace-local groups, optional primary membership, compact
discovery, deterministic last-N queries, group statistics and explicit Graph
relationships for groups. The migration preserves existing Assets records and
identities. The [Assets CLI contract](docs/assets/CLI.md) documents the behavior
and compatibility changes. Independent functional acceptance returned
**ACCEPT** with zero confirmed remaining Assets defects. Targeted Graph
verification **PASS** confirmed that renaming a group preserved its Graph
identity and `RELATED_TO` relationship. See [REAL_TEST.txt](REAL_TEST.txt)
for the acceptance record.

## Engine 0.4.25 stable and Shopping S1 accepted

| Scope | Status |
| --- | --- |
| Engine 0.4.25 | STABLE |
| Shopping S1 | ACCEPTED |
| Shopping 1.0.0 (SQLite schema 1) | FEATURE FROZEN |
| Shopping S2 | DEFERRED |
| Graph Protocol 1.0.0 | FROZEN |

The owner prioritized Shopping S1 before general stabilization. Independent
Hermes functional acceptance returned ACCEPT with 12 PASS, 0 FAIL, 0 BLOCKED,
and no confirmed defects. See the [CLI contract](docs/shopping/CLI.md) and
[acceptance record](REAL_TEST.txt).

## Engine 0.4.24 stable and Notes N1 accepted

| Scope | Status |
| --- | --- |
| Engine 0.4.24 | STABLE |
| Notes N1 | ACCEPTED |
| Notes 1.0.1 | STABLE / FEATURE FROZEN |
| Notes N2 | DEFERRED |

The owner accepted Notes 1.0.1, Notes SQLite schema 1 and Graph Protocol 1.0.0
following an independent Hermes recommendation of ACCEPT. Hermes reported 21
scenarios, with 20 PASS, 0 FAIL, 0 BLOCKED, 1 NOT TESTED and zero confirmed
remaining defects. Scenario 02, upgrade compatibility, was not tested because
the selected workspace was empty. Developer verification previously covered
preservation of existing Notes and Graph data during the 0.4.23 to 0.4.24
upgrade. See `REAL_TEST.txt` at commit `f85c67f8eec026ef38671554562407d56cb52a00` and
[Notes CLI contract](docs/notes/CLI.md).

Feature freeze permits confirmed defect fixes, security fixes and documentation
improvements. Future functionality must be justified by actual user or agent
requirements.

## Next proposed planning stage

Cerebro AI Skill Architecture is proposed as the next planning stage.
Its status is **PROPOSED FOR PLANNING**.

## Engine 0.4.22 baseline

Engine 0.4.22 was accepted as **STABLE**. Workspace-aware Help is
**ACCEPTED / FEATURE COMPLETE**. Independent Hermes functional acceptance
returned ACCEPT with 15 PASS, 0 FAIL, 0 BLOCKED, and zero confirmed defects.
See `REAL_TEST.txt` at commit `505c2799b94b53d5c86fed03c9597fb8dac97b96`.

## Calendar C1 accepted and feature frozen

| Phase | Scope | Status |
| --- | --- | --- |
| Calendar C1 | Host clock, timed and all-day events, period queries, Trash, and optional Graph relationships | ACCEPTED |
| Calendar C2 | Future functionality subject to demonstrated user or agent requirements | DEFERRED |

Independent Hermes targeted retesting returned ACCEPT (11 PASS, 0 FAIL,
0 BLOCKED). The owner accepted the existing candidate with Engine 0.4.21,
Calendar 1.0.0, Calendar SQLite schema 1, and Graph Protocol 1.0.0.
Calendar 1.0.0 is **STABLE / FEATURE FROZEN**. Confirmed defect fixes, security
fixes, and documentation improvements remain in scope. See the
[Calendar CLI contract](docs/calendar/CLI.md) and `REAL_TEST.txt` at commit
`770c505b505786becad380a6e810b6e40d6c3c51`.

## Tasks T1 accepted and feature frozen

The owner accepted Tasks T1 after the independent Hermes functional CLI
testing and targeted retest. The accepted versions are Engine 0.4.20,
Tasks 1.0.0, Tasks SQLite schema 1, and Graph Protocol 1.0.0.

| Phase | Scope | Status |
| --- | --- | --- |
| Tasks T1 | Planning, confirmed completion, Trash, on-demand statistics, and Graph relationships | ACCEPTED |
| Tasks T2 | Future functionality subject to demonstrated user or agent requirements | DEFERRED |

Tasks 1.0.0 is **STABLE / FEATURE FROZEN**. Defect fixes, security fixes, and
documentation improvements remain in scope. See [Tasks usage](docs/tasks/CLI.md)
and [release history](CHANGELOG.md#0420--tasks-t1-accepted).

## Projects P1–P5 accepted — feature frozen

The owner reported **ACCEPT** from the independent Hermes functional CLI
retest of P4 and P5 and closed the P1–P5 cycle. The accepted versions are
Engine 0.4.19, Projects 1.3.0, Projects SQLite schema 3, and Graph Protocol 1.0.0.

| Phase | Scope | Status |
| --- | --- | --- |
| Projects P1 | Workspace-local project registry and Trash | ACCEPTED |
| Projects P2 | Structured project records | ACCEPTED |
| Projects P3 | Bounded project memory retrieval | ACCEPTED |
| Projects P4 | Record snapshots and paginated revision history | ACCEPTED |
| Projects P5 | Read-only preview and confirmed content rollback | ACCEPTED |
| Projects P6 | Future scope subject to demonstrated requirements | DEFERRED |

Projects 1.3.0 is **STABLE / FEATURE FROZEN**. Defect fixes, security fixes,
and documentation improvements remain in scope. New functionality requires
a demonstrated user or agent requirement. See the
[Projects CLI contract](docs/projects/RECORDS.md).

## Companies C1–C3 candidate

Companies 1.0.0 adds an offline organization registry, SQLite schema 1, and
durable delivery to Graph Protocol 1.0.0. Engine 0.4.15 and Graph SQLite
schema 4 are retained. See [Companies usage](README.md#companies) and the
archived Companies candidate for its verification and VM acceptance procedure.

## Graph relationship type descriptions

Engine 0.4.15 adds descriptions and direct lookup to the existing workspace-local
registry. Graph SQLite schema 4 preserves the existing rows and identities.
Graph Protocol remains 1.0.0. See [Relationships](docs/graph/RELATIONSHIPS.md)
and the archived Graph relationship types candidate for its acceptance procedure.

## Links L3/L4 final candidate

Links 1.2.0 registers bookmarks with Graph Protocol 1.0.0 and keeps observations
local. SQLite schema v3 migrates L1 and L2 workspaces additively and uses a durable
outbox for Graph delivery. The combined L3/L4 candidate uses Engine 0.4.14.
The owner reported independent USER AI acceptance for L1 and L2. Local
verification and final acceptance checks are recorded in [REAL_TEST.txt](REAL_TEST.txt).

## Assets A4 stabilization

Assets 1.2.1 makes first installation retryable after a process interruption
before SQLite initializes. Assets schema v3 and Graph Protocol 1.0.0 are
unchanged. The owner reported independent USER AI acceptance for A1 through A4.

## Assets A3 Graph integration

Assets 1.2.0 registers stable item identities through Graph Protocol 1.0.0.
Assets SQLite v3 adds a durable delivery outbox. Existing asset and property
tables remain intact. See [Assets in Graph](README.md#assets-in-graph) for
references, relationships, lifecycle, and recovery. Independent acceptance
is tracked in REAL_TEST.txt.

## Assets A2 custom properties

Assets 1.1.0 adds typed, workspace-local custom properties to individual items.
SQLite v2 adds type-scoped field definitions and values. Explicit module
reinstallation upgrades a v1 workspace while retaining historical records and
identities. See [Assets custom properties](README.md#assets-custom-properties)
for CLI and validation behavior. Graph integration was added in A3.
Independent user acceptance is tracked in REAL_TEST.txt.

## Assets A1 foundation — Engine 0.4.14

Assets 1.0.0 adds workspace-local SQLite v1 storage for individual physical
items and user-defined types, stable UUIDs, combined filters and recoverable
deletion. Custom properties remain A2; Graph integration remains A3. See
`cerebro assets --help` and the Assets entry in the root README.

## B5 final stabilization — Engine 0.4.14

B5.4, B5.5 and B5.6 share one candidate. Workspace lock waits are bounded,
module removal previews reflect the actual skill location, and supported
commands are discoverable before module installation. Bills remains 1.6.0
on schema 5. Graph Protocol remains frozen at 1.0.0.
See [the candidate report](REAL_TEST.txt) for technical and acceptance results.

## B5.3 installation and upgrade reliability — Engine 0.4.13

Install and verify releases off the active path, activate with an atomic selection,
and preserve legacy installs for application rollback. See the
[installation and recovery guide](docs/testing/INSTALLATION.md) and
[local release report](REAL_TEST.txt) for evidence and remaining acceptance.

## B5.2 data integrity and recovery — Engine 0.4.12

Bills 1.6.0 and SQLite schema 5 add persistent payment request keys and
read-only financial integrity checks. The offline workspace recovery tool
backs up and restores all local modules at the original canonical path.
Graph Protocol 1.0.0 remains frozen. Independent acceptance is pending.
See [Bills B5.2](docs/bills/B5.2.md), [workspace recovery](docs/testing/WORKSPACE_RECOVERY.md)
and [the current VM plan](REAL_TEST.txt).

## Bills B4C — Engine 0.4.11

Bills 1.5.0 adds read-only comparative analytics for two selected periods
over the B4B statistics engine. SQLite schema 4 and Graph Protocol 1.0.0
remain unchanged. Independent Hermes testing is pending. See
[Bills B4C](docs/bills/B4C.md) and [the current VM plan](REAL_TEST.txt).

## Bills B4B — Engine 0.4.10

Bills 1.4.0 reads existing schema 4 and adds payment-date and due-date
statistics with currency-specific totals, daily or monthly grouping,
and payment averages and extrema. The project owner reported 33 independent
Hermes PASS, 0 FAIL and 0 BLOCKED. See [Bills B4B](docs/bills/B4B.md).

## Bills B4A — Engine 0.4.9

Bills 1.3.0 and SQLite schema 4 add provider identities, provider associations
for bills and recurring templates, and immutable optional payment metadata.
The project owner reported 18 functional Hermes PASS and one blocked
migration scenario due to the test environment. The original-artifact
migration passed in the development environment. See [Bills B4A](docs/bills/B4A.md).

## Bills B3 — Engine 0.4.8

Bills 1.2.0 and SQLite schema 3 add payment records, partial and full settlement,
payment history and recoverable deletion. The project owner reported
16 of 16 independent Hermes scenarios passed. B1 and B2 are accepted. See [Bills B3](docs/bills/B3.md), [Bills B2](docs/bills/B2.md),
[Bills B1](docs/bills/B1.md) and [the VM plan](REAL_TEST.txt).

## Universal Module Protocol — 2026-11-19

Engine 0.4.5 introduced the candidate for Graph Protocol 1.0.0. Version 1.0.0
is frozen for subsequent phases.
Public SDK, trusted registration and negotiation reuse existing Graph primitives;
the test-only inventory module demonstrates integration without domain branches
in Graph Core. Schema versions remain Graph 3, Contacts 8, Learning 1.
Local results and remaining blockers are recorded in REAL_TEST.txt. Independent
VM/Hermes acceptance of this candidate has not occurred. No merge/push/publication.
See [protocol](docs/graph/PROTOCOL_V1.md) and [authoring](docs/modules/MODULE_AUTHORING.md).

## Graph Integrity & Recovery — 2026-11-19

Engine 0.4.4 adds explicit integrity, read-only reconciliation and controlled
backed-up repair using authoritative adapters and the existing durable outbox.
Graph schema remains 3, Contacts 8 and Learning 1. Permanent deletion remains
disabled; [purge](docs/graph/PURGE_DESIGN.md) is a proposed administrative design.
Actual checks, inherited failures and current VM readiness: REAL_TEST.txt.
Universal Module Protocol v1 is implemented as the release candidate above.

## Graph Traversal — 2026-11-19

Engine 0.4.3 adds `graph context`, bounded BFS and lifecycle-aware historical
inspection using existing Graph schema 3 and universal adapters. See
[Traversal](docs/graph/TRAVERSAL.md) and [organization review](docs/graph/ORGANIZATION.md).
This traversal milestone precedes 0.4.4 recovery. Universal-contract finalization is tracked in the 0.4.5 milestone above. Actual checks and VM readiness: REAL_TEST.txt.

## Graph Relationships — 2026-11-18

Engine 0.4.2 adds read-only module-local entity resolution, typed directed/symmetric
relationships, type registration, lifecycle/history queries and bounded pagination.
Graph schema 3 preserves schema 1/2 identities and source ownership. Contacts
`person` aliases canonical `contact`; Learning still has no domain entities.
Relationship CLI verifies authoritative endpoint lifecycle, including pending
source deletion after synchronization failure. See
[RELATIONSHIPS.md](docs/graph/RELATIONSHIPS.md). Exact checks/current VM candidate:
REAL_TEST.txt. Advanced traversal, reinforcement and AI remain deferred.

## Graph Entity Registry — 2026-11-18

Engine 0.4.1 adds immutable node identity, a reusable module adapter protocol,
Contacts schema 8 transactional outbox, post-write sync, full reconciliation and
read-only node inspection. Graph schema 2 upgrades Foundation without rebuilding
its database. Learning remains infrastructure-only. See
[ENTITY_PROTOCOL.md](docs/graph/ENTITY_PROTOCOL.md). Actual checks, blockers and
current local VM candidate: REAL_TEST.txt. Typed relationships ship in 0.4.2.

## Graph Foundation — 2026-11-18

Engine 0.4.0 adds Core Graph schema/identity, module registry, idempotent installation
and read-only status/check. Contacts schema 7 assigns stable internal entity UIDs;
Learning Phase 1 still contains no domain entities. Foundation scope and migration:
[docs/graph/FOUNDATION.md](docs/graph/FOUNDATION.md). Adapters/outbox shipped in 0.4.1;
relations (0.4.2), future hardening and memory intelligence (0.5+) remain planned.
Current verification and VM limitations: REAL_TEST.txt.

## Learning through Phase 2B.2

Contacts is complete by user decision and set aside for possible future expansion.
Learning supersedes the historical Projects/Shopping sequence as the active module.
Learning implements workspace-local SQLite identity, transactional migrations,
concepts with Graph delivery, declared provenance, revision-specific content
verification and safe create retries. Phase 2B.1 adds locally stored Knowledge
Areas with paged hierarchy access and recoverable deletion. Phase 2B.2 adds
direct concept classification within Learning SQLite. Evidence, AI and embeddings
remain planned. See the [Learning progress log](docs/learning/PROGRESS.md) for
checks and the [Learning roadmap](docs/learning/DEVELOPMENT_ROADMAP.md) for later phases.
The [documentation map](docs/README.md#documentation-map) links to the Learning
architecture and database design. Current delivery: REAL_TEST.txt.

## Previous Contacts local delivery — 2026-11-17

Engine 0.2.1 packages registered groups, bidirectional relationships, relationship
filters/removal and related-name search. It upgrades the previous 0.2.0 Engine;
the older 20261114 bundle did not include these features. Current artifact and
actual verification results are in REAL_TEST.txt. VM results are user-run.

## Previous milestones and gap audit — 2026-11-13

Engine version: 0.2.0. The historical table below describes that version
against the November 14–20 target.

| Requirement | Implementation classification | Target gap classification |
| --- | --- | --- |
| Offline CLI, private venv, workspace registration and module lifecycle | IMPLEMENTED | DONE; actual positive shell/VM acceptance NEEDS TESTING |
| Contacts CRUD, filters/fuzzy search, recent/stats, expanded fields | IMPLEMENTED | DONE |
| Soft delete, indefinite Trash, same-ID Restore, atomic immutable audit | IMPLEMENTED | DONE; Hermes NEEDS TESTING |
| Direct contacts routing and legacy shared alias | IMPLEMENTED | DONE |
| Management list/install/uninstall, actionable missing/unknown errors | IMPLEMENTED | DONE |
| Strict exact CWD / explicit directory binding; independent child workspaces; no discovery or global fallback | IMPLEMENTED | Local verification recorded in REAL_TEST.txt; VM NEEDS TESTING |
| Per-module Contacts DB and editable Markdown | IMPLEMENTED | New installs covered at this checkpoint. The historical flat-file layout is distinct from UX011 schema conversion. |
| CSV/JSON contact data transfer and internal relation remapping | IMPLEMENTED | DONE; real-agent workflow NEEDS TESTING |
| Skill import/export infrastructure | Removed; old custom files preserved | DONE: replaced with editable local Markdown |
| Independent Hermes acceptance | MISSING | NEEDS TESTING; plan prepared, execution not claimed |
| Projects, Shopping | MISSING | Planned only; no runtime/catalog advertising |
| Bills, predictions, Inventory, pipx/uv | MISSING | Deferred |

No duplicate Contacts business logic, new service, database dependency or installer
redesign was introduced. Application routing is not OS security isolation.

## Historical seven-day sequence — November 14–20, 2026

Learning is now the active priority; this earlier sequence is retained as history.
Correctness takes priority over dates. These later phases require separate
implementation work; the current session implements only Contacts/central CLI.
Requirements for future modules are in PRODUCT.md, not executable features.

| Day | Focus | Exit criteria |
| --- | --- | --- |
| Nov 14 | Contacts finalization and CLI migration | Tests, safe data/skill migration, CSV/JSON, compatibility, fresh VM candidate and Hermes plan; stable focused commit |
| Nov 15 | Projects requirements | Minimal project/status/event schema, append-only history, CLI/JSON and editable skill contracts, acceptance cases; no broad implementation |
| Nov 16 | Projects core | Create/list/get/status, module installation, local SQLite and Markdown, isolated tests |
| Nov 17 | Projects memory | Events for decisions/issues/plan changes, chronological/recent history and recorded current state; use Cerebro as synthetic first project |
| Nov 18 | Projects acceptance | Final skill, isolation, automated checks and Hermes context-recovery scenario: “Where did we stop?”; fix confirmed bugs |
| Nov 19 | Shopping requirements | Separate product/catalog, list intent and purchases; editable categories, quantities/units, minimal CLI/schema/skill and test scenarios |
| Nov 20 | Shopping MVP | Products/categories, current list add/remove/mark, explicit purchases/history, skill, tests and Hermes “add milk/bread; show list” acceptance |

After Contacts acceptance, expand only for confirmed bugs. Projects preserves
reasoning/history; Git manages code. Shopping recommendations/statistics wait for
real purchase data. Purchases do not establish consumption. Bills stays separate;
Inventory requires evidence that it saves household work. No calendar/reminders,
cloud sync, Git integration, permission framework or ML dependencies this week.

## Pending work and limitations

- Run the current bundle's real shell installation and VM acceptance, including
  public/legacy routing, Markdown edits, contact transfer, DELETE and preservation checks. Obtain
  actual Hermes results before claiming agent acceptance or requesting merge.
- Resolve installer integration failures in an environment with ordinary system
  ownership. Full-suite installer checks still encounter sandbox-mapped ownership
  (UID 65534 at /tmp); production ancestry validation remains unchanged. New
  Contacts behavior has focused coverage and independent local QA/Security review.
  See current delivery evidence below and REAL_TEST.txt for actual run results.
- Actual reverse SSH/SCP pull with source port 2222 remains unverified. The user
  observed connection refusal on port 22 (SSH exit 255); that does not prove the
  source service is stopped. Source and destination host/port roles are distinct.
- Permanent contact purge, profile relocation, and automatic module repair/recovery
  are not implemented. Engine 0.2.0 supports verified candidate/rollback
  upgrades. Interrupted module initialization is rejected without reset. Unsupported command ideas remain recorded in PRODUCT.md.
- Before sensitive data, design stronger same-UID agent isolation, credentials,
  encryption, and key handling. Current routing and trusted-ancestor limitations
  are in PRODUCT.md.
- Legacy work: obtain daemon/template, confirm real configuration/memory/log paths,
  and verify retained systemd status/removal in a disposable VM. The old system
  installer has been replaced with the offline per-user Engine installer.
  No second-machine acceptance, real privilege-drop verification, online dependency
  vulnerability scan, or production deployment is established by local history.
- Actual VM results and explicit approval for the identified branch remain merge
  prerequisites. No external Hermes review is recorded.

## Standard Python Package Installation

Future evaluation only: the current custom offline installer and isolated Python
virtual environment remain unchanged for this release. Evaluate `pipx` and
`uv tool` as standard Python CLI distribution options in a future release.

Goals:

1. Support standard Python package installation.
2. Simplify installation and dependency management.
3. Reduce maintenance of custom installation logic.
4. Improve compatibility with common Python development workflows.
5. Preserve the existing offline installation option.
6. Maintain backward compatibility with existing Cerebro installations.
7. Ensure clean upgrades and uninstallation.
8. Avoid conflicts between installation methods.

No pipx/uv integration, installer redesign, launcher or installation-directory
change is included. Packaging only adds the Contacts Markdown template.

## Current delivery — 2026-11-13 Contacts architecture

Branch: `feat/contacts-safe-delete-skills`; Engine 0.2.0. Candidate:
`dist/cerebro-contacts-architecture-bundle-20261113-01`. See REAL_TEST.txt for exact
hash, destination, commands and limitations. Previous candidate is archived intact.

Status: **IMPLEMENTED**, pending environment-blocked shell checks and VM/Hermes
acceptance. Final full suite: **780 passed, 9 failed, 0 skipped** (789 executed);
all failures are the existing sandbox ownership integration blockers. Two final
new regression cases subsequently passed within **13 architecture tests**; current
collection has 791 cases (782 passing unique cases, nine environment failures).
Independent QA ran **306 focused tests**; Security ran **62 focused tests**.
Confirmed defects were fixed; no remaining confirmed blocking review finding.
Ruff, shell syntax and whitespace checks passed. Current wheel/source/assets and
all pinned hashes match. Offline wheel install plus **56 installed CLI checks**
outside checkout passed, with three isolated SQLite integrity checks. Actual shell
installation was attempted and refused ownership at /home; protections remain intact.
This is neither actual VM nor Hermes acceptance. The Hermes plan is prepared only.

Direct `contacts` shares implementation with `modules contacts`; management remains
central. CLI uses the exact CWD or explicit directory; subdirectories do not inherit access.
Markdown is editable and read fresh; reinstallation preserves customization.
Explicit legacy DB migration is atomic under cooperating workspace locking; rollback
preserves pre-existing migrated data. CSV/JSON transfers active portable fields with
validation, atomic imports, no-overwrite exports and ID remapping. Original IDs/timestamps,
Trash/audit and workspace metadata remain local history, not portable transfer.
Contacts without a phone do not have a reliable duplicate key; no name-only merges.
Projects/Shopping were specified for later work and not implemented. No installer
redesign, external service, automatic installation, SSH/SCP or merge/push occurred.

## Historical delivery — 2026-11-13 safe deletion and CLI skills

Branch: `feat/contacts-safe-delete-skills`. Candidate:
`dist/cerebro-contacts-safe-delete-bundle-20261113-01`; details: REAL_TEST.txt.
Full automated suite: **765 passed, 9 failed**, all nine existing sandbox ownership
installer blockers. Final focused checks after the last changes: **136 passed**.
Offline hash-checked wheel installation and **40 installed CLI checks** outside
checkout passed; three independent workspaces passed SQLite integrity checks.
Actual disposable shell installation refused `/home` ancestry; no ownership
safeguards were weakened. Ruff, shell syntax and whitespace checks passed. Schema v4 adds deleted_at plus minimal immutable audit history;
Contacts keeps its established command hierarchy. CLI skill discovery does not
depend on generated legacy files. Format 1 import customizes only supplementary
untrusted prose; built-in command contracts and safety rules remain authoritative.
Three-workspace isolation, rollback, exact-target confirmation, recovery and
legacy discovery have automated coverage. QA and Security reviewed local changes;
no Hermes or actual VM acceptance has been performed. The
[Contacts Hermes plan](docs/testing/HERMES_TEST_PLAN.md) covers that milestone
and has not been executed.
Application delivery remains IMPLEMENTED while environment-blocked installation
checks and actual VM acceptance are outstanding. No merge/push/deployment occurred.

## Historical delivery evidence — 2026-11-11

Candidate: `dist/cerebro-contacts-search-bundle-20261111` on branch
`feat/contacts-find-filters`. This consolidates Contacts PKM, module lifecycle,
inventory, documentation, and deterministic search filters before import/export.
The previous active bundle is preserved in `dist/history/`; `copy_to_vm.sh`
selects the sole active bundle without a hardcoded version. Application package
version at that milestone was 0.1.0; the lifecycle implementation now uses 0.2.0.

Current local evidence:

- Full suite: **600 passed, 9 failed**. All failures are installer integration
  checks blocked by sandbox-mapped ownership, including `/tmp` UID 65534;
  installation ancestry checks and tests were not weakened. Contacts coverage
  includes the previously verified **308 passing** tests.
- Full Ruff, Git whitespace checks, and shell syntax checks passed.
- After updating the bundled search Skill, **82 lifecycle/inventory/path tests**
  passed. The transfer script selected the new sole bundle and its exact SCP
  arguments passed a local stub check without opening a connection.
- Offline bundle build and hash-checked wheel installation in a disposable venv
  passed outside checkout. Twenty installed CLI search cases and four invalid
  argument cases passed, along with register/install idempotence, inventory,
  create/get/update/stats/recent, schema v3 and SQLite integrity verification.
  Packaged module/router/catalog files matched the source tree.
- Wheel SHA-256:
  `5efa3eced50466e05aebc972e574537d6efea5bf5e03e13a85a9f9004aff1df7`.
- Shell help passed. Actual bundle shell installation was attempted and rejected
  sandbox `/tmp` ownership before creating either destination. Wheel installation
  does not establish shell installer success. No safeguards were bypassed.
- No additional agents or independent review were invoked for this delivery.
  No SSH/SCP, VM acceptance, external Hermes review, merge, or push occurred.

Application delivery status remains **IMPLEMENTED**, not VERIFIED, pending
successful shell installation and VM acceptance. Use REAL_TEST.txt for exact
new-bundle acceptance commands; do not overwrite older installations.

## Concise history

These are historical results, not verification of the current working tree.
Earlier delivery paths are superseded by REAL_TEST.txt.

- **2026-11-09, initial CLI:** 75 tests passed on Python 3.12.3; isolated/offline
  install, relocation, quoted paths, import/Skill/pip isolation, existing-target
  rejection, and tampered-wheel rollback checked. QA/Security/DevOps reported no
  blockers. Python/venv remained prerequisites; the missing service was decoupled.
- **2026-11-09, first Contacts slice:** 112 tests passed; separate-process
  installed create/list, profile boundaries, and hostile Skill environment checked.
  Separator-based Skill loading and unexpected SQLite-trigger findings were fixed.
- **2026-11-10, registration/hardening:** application commit `4635887`, delivery
  rules `cc0a7cf`. Before hardening, 133 tests and disposable shell installation
  passed. A HIGH writable-ancestor/interpreter-substitution issue led to ancestor
  revalidation; afterward 134 passed/9 environment failures. Ten new path tests
  passed with modeled root-owned ancestors. Positive hardened install stayed pending.
- **2026-11-10, CLI uninstall:** commit `422971a`; 47 new tests passed, full suite
  181/9. Manifest/venv/launcher identity and descriptor removal added; installer
  metadata (`pyvenv.cfg`, `cerebro-install.json`) made 0600 for permissive umasks.
  Later work superseded the original y/--yes removal contract with exact DELETE.
- **2026-11-10, reverse pull:** commit `6535caf`; 44 new checks, full suite 225/9.
  Private staging/publication, default-no install, preserved downloads, and unique
  test destinations added. Port/diagnostic fix added 13 tests (full 238/9); QA
  ran 57 and Security 56 relevant checks. Network results remained pending.
- **2026-11-11, expanded Contacts:** v2 retained expanded fields and migrated v1;
  102 Contacts/registration checks passed, full suite 285/9. Current v3 supersedes
  the former required surname/phone contract and canonical mobile/email storage.
- **2026-11-11, Skill/lifecycle:** 215 targeted checks and full 352/9 recorded.
  Directory-swap deletion finding fixed using identity/hash checks on deletion
  descriptors; unknown tilde users return `invalid_skills_path`. Skill seeding,
  protected removal/reinstall, JSON, and retained data checked via installed wheels.
- **2026-11-11, transfer entry point:** pinned script/stub checks covered exact
  SCP arguments, other cwd, preview, failure status, invalid args, and missing
  bundle. This was local verification, not a transfer; older language-policy and
  smart-seeding candidates are not the current selected delivery.
- **Legacy foundation:** supplied context reported Phase A/B complete and named
  `5ffaadb`; that provenance was not independently verified. Router/systemctl and
  bounded cleanup were reconstructed; 59 isolated cleanup cases passed earlier.
  Service production readiness remains unverified. The old reminder-first phase
  was superseded by the current CLI/module/Contacts/Skill plan.

## NG5.1 tool installation manager

Locally verified implementation adds packaged Hermes v0.22.2 integration
management to Cerebro Next. The 130-case combined targeted suite, 38-case
affected rerun, static checks and disposable installed-wheel acceptance passed. Scope and pending VM checks are recorded in
[NG5.1](docs/TOOL_MANAGER_NG51.md) and the
[current checklist](docs/testing/NG51_REAL_TEST.txt). Native domain tools and
managed workspace architecture remain unchanged. Independent VM acceptance
is pending; no external review is claimed.


## NG5.3 confirmed VM installer fixes

Local targeted verification passed: 69 tests, Ruff, and 64 tests against an
isolated installed wheel outside the checkout, including controlling-PTY
navigation and profile lifecycle tests. The installer separates AI integration,
destination type, profile and group selection. Profile discovery includes default,
display-name and long-ID rows. The confirmed Hermes layout (private `.hermes`,
group-writable `profiles`, private named home) is supported without changing
permissions or admitting unsafe plugin write directories. See the
[NG5.3 acceptance checklist](docs/testing/NG53_REAL_TEST.txt). Live Hermes and
independent VM acceptance remain pending. No subagents or external review were used.


## NG5.4 effective integration path permissions

NG5.3 still rejected an existing mode-0775 profile `plugins` directory behind
private mode-0700 ancestors. NG5.4 replaces the directory-name exception with
whole-path effective traversal validation. Operator-owned, group-writable
intermediate directories are accepted only after an operator-owned ancestor
blocks group and other search access. Destination, ownership, symlink and
world-write protections remain strict; existing Hermes modes are never changed.
The exact 0700/0775/0700/0775 layout passes the interactive installation,
binding/manifest validation, optional activation, status, Doctor, update/backup
and uninstall workflow with profile/workspace isolation checks. Local results:
87 targeted tests, 82 isolated installed-wheel tests, Ruff and pip check passed.
The owner confirmed profile installation and automatic Hermes plugin activation
on the real VM. Other independent checks remain open; see
[NG5.4 VM acceptance](docs/testing/NG54_REAL_TEST.txt). Installer development is
frozen except for confirmed defects. No full regression, subagents or external review.


## NG6.1 Contacts and Companies native groups

Independent `contacts` and `companies` groups use the existing operation registry,
domain services, validation and Graph integration. Hermes, manifest generation
and tool installation discover both through the unchanged universal architecture.
CLI, schemas, installers and existing native operation contracts are preserved.
See the [compact inventory](docs/NATIVE_TOOLS_NG61.md) and
[NG6.1 acceptance checklist](docs/testing/NG61_REAL_TEST.txt).
NG5.4 profile installation/automatic activation are owner-verified; other
independent checks remain open. Development stops at NG6.1.


## NG6.1.1 native discoverability correction

Verified baseline: `ce6bcb3095f10b154a3964f3b6e1a6dae2a5f175`. NG6.1 VM
observations confirmed Contacts/Companies operations independently and together,
but models guessed invalid entity references and unsupported relationship names.
Native responses now expose canonical Graph entity references; the existing
Companies relationship reader discovers workspace type names, symmetry, direction
and endpoint constraints. All 67 schemas were audited; static finite choices
already had enums. No employment type is built in; no Graph v1 or installer
change is made. Future tools follow `docs/NATIVE_TOOL_STANDARDS.md`.
Targeted checks and the fresh candidate are recorded in
`docs/testing/NG611_REAL_TEST.txt`; NG6.1.1 is functionally accepted by the owner within the verified VM scope: canonical references, cross-module retrieval, relationship type discovery and correct rejection of unsupported relationships. This does not extend acceptance to untested scenarios.
No subagents or full regression are part of this correction.


## NG6.2 Tasks and Calendar native groups

Adds 10 Tasks and 7 Calendar tools backed by existing services. See
[tool inventory](docs/NATIVE_TOOLS_NG62.md) and
[local verification / VM checklist](docs/testing/NG62_REAL_TEST.txt).
Native discovery is automatic; installer, CLI, domain storage and Graph v1 remain
unchanged. The owner functionally accepted NG6.2 Tasks and Calendar within the
verified VM scenario; this does not extend to untested domain paths. Local checks: 213 targeted source tests and 22 installed-wheel
tests passed; the supplemental managed-prefix install was blocked by local
ancestor permissions. Development stops at NG6.2.


## NG6.2.1 zero-configuration Hermes integration

Status: **ACCEPTED / FEATURE FROZEN**. The owner confirmed independent VM
functional acceptance of candidate `825c296`
(`825c2960b0167bbabe6a9de443b28bdbe2742439`). Verified scope: interactive
installation without arguments, automatic toolset activation, normal Hermes
sessions without explicit toolsets, full current Registry coverage (84/84 native
tools), read/write operations, update/uninstall/reinstall, configuration cleanup
with unrelated settings preserved, and workspace data persistence across
uninstall and reinstall. See [the acceptance record](docs/testing/NG621_REAL_TEST.txt).

The **Tool Installation Manager** and **Hermes adapter** are **FEATURE FROZEN**.
Future changes are limited to confirmed defects, security fixes and necessary
compatibility maintenance. The [Integration Lab](docs/testing/HERMES_INTEGRATION_LAB.md)
is **MAINTENANCE ONLY**; no feature expansion is planned.

Implementation and historical local verification:

Profile install/update now synchronize the selected registry-derived Cerebro
names with Hermes CLI selection and plugin enablement. Unrelated entries,
known-plugin bookkeeping, other profile settings and native grants are preserved.
All-selection is retained for future registry groups; explicit subsets stay fixed.
Ownership-aware runtime cleanup accompanies idempotent update/uninstall.
See [root cause and behavior](docs/HERMES_INTEGRATION_NG621.md) and
[verification / VM procedure](docs/testing/NG621_REAL_TEST.txt).
The initial NG6.2.1 candidate passed 139 source and 96 installed-wheel tests.
A subsequent VM finding identified stale references after manual plugin removal.
The correction always verifies profile cleanup, removes exact registry/receipt
identities and both plugin-list entries, and preserves unrelated names and all
workspace data. Updated verification: 140 targeted source tests and 109 offline
installed-wheel tests passed, with focused Ruff/diff/shell checks. The VM procedure
records the tested wheel and exact absent-directory regression.
Real-runtime compatibility correction: supported per-platform list writes fix
the absent-plugin uninstall failure; publishing the dynamic registry selection
before activation fixes the false concurrent-change installation failure.
Focused checks: 150 source tests passed. Essential real-runtime delivery gate:
PASS. The current observed inventory is 84 tools in seven groups,
not a fixed contract. Final selection requires the same hash-verified wheel as
the runtime test. These local checks did not perform model inference or VM
transfer. The owner's subsequent independent VM acceptance above closes the
functional acceptance gate for candidate `825c296` within the reported scope.

## Next integration priority: MCP stdio before NG6.3

Sequence: accepted/frozen NG6.2.1 -> **MCP stdio integration** -> **NG6.3**.
NG9.1.1 minimal local MCP stdio integration is **VERIFIED (local development)**
and takes priority over NG6.3. The managed launcher exposes the existing Engine
and Registry using the official MCP SDK, with dynamic `--module` selection,
READ by default, explicit `--allow-write`, one bound workspace, serialized worker
calls and unchanged Engine result envelopes. See [the MCP guide](docs/MCP_STDIO_NG911.md).

Local verification: 24 focused MCP tests passed, including real SDK stdio clients,
stdout/stderr separation, EOF shutdown, unauthorized and uncertain writes,
workspace isolation, and a fresh hash-verified offline installed launcher.
Another 81 focused Next CLI/native tools/Hermes native-tools tests passed.
Focused Ruff and diff checks passed. AnyIO's pytest plugin emits one existing
pytest deprecation warning per test run; it is not suppressed.
Those local NG9.1.1 checks did not include full regression, independent review,
external model/client acceptance, or a VM test. Subsequent independent NG9.2
acceptance below closes the VM/client gate within the owner-reported scope.

The owner authorized local offline candidate preparation after focused NG9.1.1
verification. Tester context was updated before sealing; `candidate.json` and
`SHA256SUMS` identify the artifact. The prior accepted candidate
`ng-825c2960b0167bbabe6a9de443b28bdbe2742439` is retained for rollback.
NG6.2.1 remains ACCEPTED / FEATURE FROZEN; NG6.3 follows MCP stdio.

## NG9.2 MCP independent acceptance — ACCEPTED / VERIFIED

The owner confirmed independent VM acceptance of candidate
`ng-0b97ef2fa0f4cb574f062d78f4a91fc4ac643086`: FINAL_ACCEPTANCE PASS,
6 PASS, 0 FAIL, 0 SKIP; disposable cleanup PASS. Hermes functional acceptance
with `gemma4:26b` also passed.

Accepted scope: MCP stdio and discovery (38 read-only / 84 read/write tools),
authorized create/search/get/update, identity and persistence, managed workspace
binding, bidirectional isolation across two private managed installations,
module filtering, direct unauthorized write protection and workspace integrity.
Counts describe this artifact, not a fixed Registry limit.

The initial cwd-based isolation test was an incorrect test assumption, not an
application defect. CLI discovery and onboarding inconsistencies remain
[separate non-blocking usability findings](docs/testing/NG92_USABILITY_FINDINGS.md).
The [acceptance checkpoint](docs/testing/NG92_ACCEPTANCE_CHECKPOINT.md) records
artifact hashes, evidence attribution and limitations. Preserve the sealed
candidate and its selector; its bundled pre-acceptance context remains unchanged.

Remaining roadmap: NG9.3 NOT STARTED, with scope to be authorized separately;
the existing NG6.3 follow-up remains pending; NG11 retains final branding and
repository consolidation. This documentation closure starts none of that work.

## PORT-3 independent Raspberry Pi verification — ACCEPTED / VERIFIED

Owner-confirmed OVERALL PASS on Debian 12 aarch64/glibc 2.36: CPython 3.12.16,
python-build-standalone 20261124, SQLite 3.54.1, OpenSSL 3.5.9. Transfer integrity,
provenance, runtime functionality, offline pip, native dependencies, installation,
uninstallation and disposable cleanup all passed. See the
[acceptance checkpoint](docs/testing/PORT3_ACCEPTANCE_CHECKPOINT.md).

## PORT-4 multi-architecture bundle builder — VERIFIED (focused packaging)

Unified offline packaging supports Linux x86_64 and aarch64 with one shared
application wheel, per-architecture dependency provenance locks, explicit platform
and ABI metadata, deterministic integrity inventories and pre-write rejection of
incompatible hosts. Separate immutable artifacts preserve the accepted `0b97ef2`
candidate and selector. See [build and independent Pi acceptance instructions](docs/testing/PORT4_MULTIARCH.md).
Focused verification passed: 36 tests, Ruff, both offline builds, identical
rebuild manifests, PyPI provenance checks and disposable x86_64 acceptance.
[Verification receipt and exact artifact hashes](docs/testing/PORT4_VERIFICATION.md).
Independent PORT-4 Pi acceptance is pending. Runtime lifecycle and online
bootstrap remain outside this phase.

## PORT-4 and PORT-5 independent Pi acceptance — ACCEPTED / VERIFIED

Owner-confirmed OVERALL PASS; local integrity, transfer, exact PORT-3 runtime,
PORT-4 aarch64 acceptance and disposable cleanup all passed with exit 0. Evidence:
`.artifacts/port4/pi-acceptance/0e7d07baf3af410dbc1cf88b6d92d1d9/`.
[Acceptance checkpoint](docs/testing/PORT45_ACCEPTANCE_CHECKPOINT.md).
The automation task was integrated into `develop` by fast-forward, preserving
history and all accepted artifacts/selectors. This supersedes earlier pending
PORT-4 Pi acceptance notes; sealed pre-acceptance artifacts remain unchanged.

## DIST-1 private runtime lifecycle — ACCEPTED / VERIFIED

Unified Linux x86_64/aarch64 lifecycle implementation adds versioned, verified
offline CPython storage, atomic installation/activation, upgrade/rollback, runtime
references and leases, journaled cleanup/recovery, and workspace-preserving
uninstall. New format-4 bundles are separate from all accepted artifacts and
selectors. [Lifecycle and recovery guide](docs/testing/DIST1_RUNTIME_LIFECYCLE.md).
81 focused tests and Ruff passed. Both architecture candidates were built and
verified; real x86_64 baseline-to-final lifecycle acceptance returned OVERALL PASS
with installed operations independent of Python on PATH and workspace preserved.
[Artifact hashes, evidence and exact Pi acceptance](docs/testing/DIST1_VERIFICATION.md).
Owner-confirmed independent Pi acceptance also returned OVERALL PASS: system
Python 3.11.2 bootstrapped the aarch64 private runtime lifecycle; upgrade,
rollback, recovery, GC, workspace preservation, offline reinstall and cleanup
passed, with acceptance/overall/cleanup exits 0. Evidence:
`.artifacts/dist1/pi-acceptance/16da64185dcb4cc5b4127f49c8953654/`.
[Accepted project checkpoint](docs/testing/DIST1_ACCEPTANCE_CHECKPOINT.md).
`task/dist1-pi-acceptance` was fast-forwarded into `develop`, preserving history,
sealed artifacts and selectors. Earlier pending/network-blocker notes are
superseded. No online bootstrap or later phase was started.

## Full application feature freeze — A6.0 pre-Alpha

Owner-established on 2026-12-01 with authorized TL-2 integration (`2150f1b`,
including implementation `ade6dc8`) into `develop`. TL-2 status is
**IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
The freeze covers the entire application, all modules, CLI, MCP, Native Tools,
Graph, schemas, installation and distribution. Before Alpha, only confirmed
defect fixes, security fixes, compatibility fixes and documentation changes
are permitted. No new features or architectural changes are authorized.
This supersedes the narrower A1–A5 freeze and the completed Timeline exception.
Timeline remains outside the default production module set until independent
acceptance and explicit owner approval. Native Tools remain present and frozen;
Graph Protocol 1.0.0 stays frozen. No NG11 consolidation or GitHub Release
publication is authorized. A6.0 prepares consolidated verification and independent
procedures; it does not establish independent A6 acceptance.
See [A6.0 acceptance procedures](docs/testing/A60_ACCEPTANCE.md).

## NG11 requirements for later owner review

Deferred requirements only; no NG11 implementation is authorized or started by
this local closure. The full application feature freeze remains in force.

- Restore Cerebro as the permanent product name.
- Replace `cerebro-next` public naming with `cerebro`.
- Consolidate installer and management command names.
- Review legacy `cerebro-notes` integration naming.
- Preserve existing workspace identities, bindings, data and Git history.

The owner must review scope and compatibility/migration requirements before any
renaming or consolidation. Current commands, integration names, repositories and
sealed artifacts remain unchanged.
