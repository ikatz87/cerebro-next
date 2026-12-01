# ARCH-1 A0 — WS-D1 evidence and decision traceability

Status: **A0 VERIFIED / COMPLETED — documentation evidence ledger**, 2026-12-01.
Architecture: **ARCH-1 FROZEN IMPLEMENTATION BASELINE**.
Repository baseline inspected: `1180e8b` on `develop` before this task branch.
No WS-D1 experiment, regression test, VM run or independent review was performed
for A0. Source inspection supports descriptions of current structure, not new
runtime verification or independent acceptance.

## Evidence availability

The original WS-D1 report, raw observations/transcripts, reproduction commands,
artifact identity and original revised ARCH-1 document were not supplied in the
A0 task or found in tracked documentation/matching local Git history. Their exact
wording, test results and original finding identifiers are **unavailable**.
No WS-D1 PASS/FAIL totals, command failures, root causes or independent acceptance
are reconstructed. The labels below are local evidence references, not invented
original WS-D1 finding numbers. The missing originals do not block A1 under the
owner-approved baseline; add them later with provenance if provided.

| Evidence | Available observation | Limits |
| --- | --- | --- |
| E1 — [PRODUCT workspace rules](../../PRODUCT.md), [README workspace setup](../../README.md) | Standalone CLI selects exact CWD or explicit `-d`; registration is authorized, path/UID/identity bound, shared by modules; selection alone is not consent. | Current documented contract, not a WS-D1 execution transcript. |
| E2 — [Next CLI](../../cerebro/next_cli.py), [Next installer](../../scripts/next_install.py) | Managed launcher validates `-d` against its configured workspace; installer validates/stores an installation-associated workspace and passes it to CLI/MCP. | Structural evidence for installation/workspace coupling; no new runtime test or original WS-D1 root cause claim. |
| E3 — [NG9.2 acceptance](NG92_ACCEPTANCE_CHECKPOINT.md), [MCP guide](../MCP_STDIO_NG911.md) | Owner-confirmed acceptance includes bound-workspace isolation across two managed installations; binding is independent of client CWD. Initial CWD-based test assumption was corrected. | Accepted artifact/scope are identified in that checkpoint; this is not proof of shared-installation multi-workspace support. The unavailable raw report is not re-created. |
| E4 — [NG9.2 usability findings](NG92_USABILITY_FINDINGS.md) | Owner-reported CLI discovery and onboarding inconsistencies remain non-blocking. | Exact commands/transcripts and reproduction steps were unavailable there. Do not infer more specific defects or rename them as original WS-D1 results. |
| E5 — [Profile validation](../../cerebro/core/profiles.py), [module lifecycle](../../cerebro/core/modules.py) | Current code validates canonical registration, ownership/private paths and locks; modules share registration/lifecycle infrastructure. | Inspected code, not a new security or regression certification. |
| E6 — [DIST-1 checkpoint](DIST1_ACCEPTANCE_CHECKPOINT.md), [lifecycle guide](DIST1_RUNTIME_LIFECYCLE.md) | Accepted runtime installation, activation, rollback, recovery and workspace preservation provide the distribution baseline. | Existing accepted scope only; no ARCH-1 delivery or Release authentication acceptance. |
| E7 — [TL-1 report](TL1_IMPLEMENTATION_REPORT.md), [trusted module composition](../../cerebro/modules/registration.py) | Timeline exists with partial implementation and pending independent functional acceptance; production module composition is explicit. | Availability is not default-production acceptance; no new module acceptance is asserted. |
| E8 — Owner A0 instruction, 2026-12-01 | Approves revised contracts, shared installation/multiple workspaces, CLI preservation, persistent authorized MCP bindings, simplified Hermes setup and accepted default modules; preserves Graph/DIST-1 and Native Tools freeze. | Approval of design and documentation closure, not implementation acceptance. Recorded in [ARCH-1](../ARCH1_BASELINE.md); no separate original approval artifact was supplied. |

## Decision traceability

| Approved decision / requirement | Evidence and preserved constraint | Delivery boundary |
| --- | --- | --- |
| Workspace naming, registration, selection and activation | E1/E2/E5 show current constraints and coupling; E8 approves separation. A label does not replace identity or grant registration. | A1 |
| One shared installation, multiple independent workspaces | E2/E3 distinguish the current managed binding from the approved target. Preserve workspace-local data, Graph and ownership rules. | A1; integrated acceptance A6 |
| Public CLI commands, arguments, capabilities, JSON and skills preserved | E1 plus [CLI discovery](../CLI_DISCOVERY.md), [Next output](../CLI_OUTPUT.md) and [Application Skill](../skills/cerebro-application/SKILL.md). Distinguish legacy and Next presentation. | All phases; focused comparison A1 |
| Standalone CLI remains fully functional | E1/E8; no model, MCP client or Hermes prerequisite for domain usage. | A1–A6 |
| Persistent explicitly authorized MCP bindings | E3 supplies existing single-process isolation/effects constraints; E8 approves persistence independent of CLI activation. | A3 |
| Simplified Hermes MCP installation | E2/E4 provide context, not a complete reproduction; E8 approves simplified shared-installation setup. | A4 |
| Accepted production modules initialized by default after consent | E5/E7/E8; use trusted composition/shared gate, preserve data/skills and exclude test-only modules. | A2 |
| Timeline available but excluded from default set | E7/E8; implementation and acceptance remain incomplete. | Deferred; does not block A1 |
| Graph Protocol 1.0.0 preserved | [Frozen public protocol](../graph/PROTOCOL_V1.md), E8. No domain-specific Graph Core changes. | All phases |
| DIST-1 installation and recovery guarantees preserved | E6/E8; workspace preservation extends to all shared-installation workspaces. | A1 where affected; A5/A6 |
| Hermes Native Tools remains frozen | [NG6.2.1 acceptance](NG621_REAL_TEST.txt), E8. Existing NG9.2 acceptance is not ARCH-1 replacement acceptance. | Freeze through independent A6 acceptance; deprecation requires separate later owner decision |
| Hermes format compatibility | E8 explicitly defers exact supported configuration format/version decisions. | A4; not an A1 blocker |
| GitHub Release authentication and trust mechanisms | E6 does not establish online trust/authentication; E8 defers that design. | A5; not an A1 blocker |

## Closure and follow-up

The [ARCH-1 specification and focused A1 gate](../ARCH1_BASELINE.md) and
[roadmap](../../ROADMAP.md#arch-1-architecture-baseline--a0-complete) are the
implementation entry points. Historical usability findings and accepted artifacts
are preserved rather than relabeled or edited into new evidence. A0 records the
owner-approved design; A1 implementation remains not started. Missing originals
remain an evidence limitation, not an invented failure or a new A1 prerequisite.

## A0 documentation verification

Local content review checked all approved/deferred decisions, legacy versus Next
CLI contracts, A1 criteria and matching roadmap/workflow entry points. The relative
link/anchor check passed for 37 references introduced in six Markdown files;
documentation-only scope, trailing whitespace and final newline checks passed.
Git diff whitespace checks passed. These are documentation checks, not application
or independent implementation acceptance. No regression tests, release candidate
builds, subagents or external Hermes review were run. The original checkpoint did
not integrate into `develop`; the owner subsequently
authorized integration of verified commit `19ba4ea` and the ARCH-1 baseline freeze.
That authorization does not start A1 or accept new application behavior.

## Owner-authorized integration closure

Source checkpoint: `19ba4ea9479f33827ed86485c64a96e1b90c3323` from
`task/arch1-a0-baseline`; integration target: `develop`. Preserve the original
checkpoint and task branch history through fast-forward integration, with a
follow-up documentation commit recording A0 VERIFIED / COMPLETED and ARCH-1 as
the frozen implementation baseline. Future changes to approved architecture
contracts or phase boundaries require explicit owner approval.

Documentation consistency, 37 introduced relative links/anchors, whitespace and
Markdown-only scope checks passed across six files. No tracked application or
installation content changed relative to pre-A0 `develop` (`1180e8b`). Repeat
these checks after integration, then verify foreground push, remote commit
equality and a clean working tree.
Existing candidates/selectors are left untouched. No A1 implementation, candidate
build, regression test, subagent or external Hermes review is part of this closure.
Original WS-D1 evidence remains unavailable as recorded above; integration does
not change that limitation or make it an A1 blocker.
