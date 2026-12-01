# ARCH-1 — Approved architecture baseline

Status: **A0 VERIFIED / COMPLETED — documentation checkpoint**.
Architecture: **ARCH-1 FROZEN IMPLEMENTATION BASELINE**. Owner approval: 2026-12-01.
Implementation: **A1 IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED** ([usage](WORKSPACES_A1.md), [local evidence](testing/A1_IMPLEMENTATION_REPORT.md)). This document records the decisions approved
in the A0 task; approval of architecture is not independent implementation
acceptance or authorization to implement A1 in this checkpoint.

A2 is **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
The owner authorized integration of `ee09ab507d7e8b8c4b32f1e22acac2a79a8a8892`
into `develop` on 2026-12-01; independent VM and Hermes acceptance remains
deferred until consolidated pre-Alpha acceptance. See [A2 lifecycle](WORKSPACES_A2.md).
A3 is **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
The owner authorized integration of `506f18ba64b364d3699bb32457dd686f0262dbc7`
into `develop` on 2026-12-01; independent VM and Hermes acceptance remains
deferred until consolidated pre-Alpha acceptance.
See [A3 bindings](WORKSPACES_A3.md). A4 is **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**,
integrated into develop with owner authorization (`024e208`) on 2026-12-01.
See [A4 Hermes setup](HERMES_MCP_A4.md).
A5 is **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED** integrated into `develop` with owner authorization on 2026-12-01
(source `24de832665b3c177071b6ead3e6216c123f98bb5`).
See [A5 installation](INSTALLATION_A5.md). The historical A0 phase table below retains its original scope.

## Authority and scope

The owner confirmed the verified A0 checkpoint `19ba4ea` and authorized its
integration into `develop`. ARCH-1 is the frozen implementation baseline for
subsequent phases; changes to its approved contracts or phase boundaries require
explicit owner approval. This freeze records architecture decisions, not acceptance
of an implementation. A1 integration was owner-authorized on 2026-12-01; independent VM and Hermes acceptance is deferred to consolidated pre-Alpha acceptance.

The owner's A0 decisions are the authority for this baseline. The earlier revised
ARCH-1 text and original WS-D1 report were not supplied with the task and were
not located in tracked repository documentation or matching local Git history.
This is a repository specification of the available approved decisions, not a
verbatim recovery of those documents. See [WS-D1 evidence and traceability](testing/ARCH1_WSD1_TRACEABILITY.md)
for available evidence, missing originals and the limits on inferred findings.
No undocumented command spelling, registry schema, naming grammar or Hermes
configuration format is represented as an already approved public API.

ARCH-1 separates one shared application/runtime installation from multiple
independent workspaces and their data. CLI and MCP are interfaces to the same
application/domain contracts. Hermes is an MCP client integration, not the owner
of workspace identity or domain behavior. Existing accepted artifacts and
acceptance records retain their original scope.

## Workspace contracts

| Concept | Contract |
| --- | --- |
| Naming | A workspace name is a human-facing selection label, distinct from its canonical directory and persistent registration identity. Naming must not rename domain identities or silently move data. Invalid or ambiguous names must not select another workspace. Exact syntax and storage are A1 implementation details to document and verify. |
| Registration | Registration establishes the workspace's validated canonical root, owner and persistent identity. It is a write requiring explicit authorization; choosing a directory or name is not authorization. Existing valid registrations and metadata remain usable without identity resets. |
| Selection | Selection resolves a workspace for an operation; it does not register, initialize, activate or repair it. Explicit selection must be honored or rejected, never replaced by another workspace. Read-only discovery must remain free of registration writes. |
| Activation | Activation explicitly persists the selected workspace for subsequent shared-installation CLI use. It is separate from registration and module installation, validates its target, and must not alter another process's already bound workspace. Failure preserves the prior valid activation. |

The managed CLI must no longer require a separate application installation for
each workspace. Resolve explicit selection before any persisted active selection;
preserve standalone CLI exact-CWD/`-d` behavior and document the managed launcher's
resolution separately. Do not add ancestor, sibling, HOME or previous-workspace
search as recovery from an invalid explicit target. Missing, moved, invalid or
unsafe registration must fail closed. There is no cross-workspace Graph or
implicit data sharing. A label or active selection is not an authorization grant.

Registration continues to use the shared authorization gate. For an unregistered
workspace, existing module installation requires `--yes`/`-y` or manual `Y`/`yes`
confirmation; absent input returns `confirmation_required` without filesystem
writes. Directory selection alone never authorizes registration. Apply the same
rule to every module and new initialization entry point. Existing registered
workspaces retain their documented module-installation behavior.

Application upgrade, rollback, uninstall and runtime recovery remain separate
from workspace lifecycle. They must preserve all workspace data and identities.
A shared installation must not turn one active workspace into the only retained
workspace or an uninstall cleanup target. Safe ownership/path validation,
workspace locks and profile isolation remain required; same-UID processes are
not a new security isolation boundary.

## Production module initialization

Explicitly authorized initialization of a new workspace initializes all accepted
production modules by default, using the shared lifecycle and trusted module
composition. The baseline set is Assets, Bills, Calendar, Companies, Contacts,
Learning, Links, Notes, Projects, Shopping and Tasks. Inclusion means their
accepted functionality, not acceptance of every deferred module feature.
Graph infrastructure is initialized through existing module contracts; it is not
a new domain module. Test-only modules are excluded.

Timeline remains available through its existing explicit interfaces. It is
excluded from default production initialization until its implementation and
independent acceptance are complete and its inclusion is approved. Its current
partial TL-1 implementation is neither removed nor newly accepted by ARCH-1.
Discovering a module in the catalog/Registry alone does not make it accepted or
a default. Initialization must preserve existing data and customized skills;
reads, MCP startup and application upgrades must not silently initialize modules.

## CLI compatibility requirements

The CLI remains a complete standalone interface without Hermes, MCP, an AI model,
a network service or a background daemon. Existing public domain behavior is a
compatibility constraint throughout A1–A6:

- Preserve all existing public domain commands, subcommands, positional arguments,
  options, aliases, defaults and validation, including direct module routing and
  supported legacy routing. Workspace administration may gain additive commands;
  it cannot require domain commands to be rewritten for MCP.
- Preserve capabilities, module/entity discovery, search/retrieval metadata,
  canonical references and supported operations. Root help may reflect the
  selected workspace; filtering remains presentation, not authorization.
- Preserve JSON keys, values, result envelopes, error codes, stdout/stderr routing
  and exit statuses. Keep the legacy CLI's existing output behavior distinct from
  Next human output and explicit `--json`; do not normalize their differences.
- Preserve application, Graph and module skills, their discovery/read commands,
  existing output formats and workspace-local customizations. No global fallback
  or replacement by Hermes-only instructions is introduced.
- Preserve authorization and availability checks, read-only discovery before
  registration, incomplete/invalid diagnostics, and no implicit installation from
  a domain data command. Keep backup/restore and uncertain-write recovery semantics.

The reference surfaces are [README](../README.md),
[CLI discovery](CLI_DISCOVERY.md), [Next CLI output](CLI_OUTPUT.md), and the
[Application Skill](skills/cerebro-application/SKILL.md), together with the existing
module command help, skills and focused compatibility tests. They document
current behavior; this baseline describes future architecture. A1 must capture
the affected pre-change contracts before editing them, rather than invent a new
inventory or reduce compatibility to a few example commands.

## MCP and Hermes contracts

MCP workspace bindings are persistent and explicitly authorized. A binding
identifies one validated workspace independently of client CWD and independently
of later CLI activation. Creation, replacement or removal of a binding is a
trusted management action, not a model/tool argument or a discovery side effect.
Revalidate workspace identity on use; a missing, moved, unsafe or invalid target
must fail without fallback or automatic repair. Restarting the client retains
the authorized binding. Separate bindings may use separate workspaces through
the same installation; each server process remains bound to one workspace.

Workspace binding and write permission are separate. Preserve read-only defaults,
explicit write grants, module/effect filtering on discovery and direct calls,
Engine result meanings, serialized operations, stdout protocol purity and no
automatic retries of uncertain writes. CLI activation cannot rebind a running
MCP process or expand grants.

The simplified Hermes workflow is: use the shared Cerebro installation, select
or explicitly initialize the intended workspace, authorize its persistent MCP
binding and desired access, then configure/verify Hermes against that managed
MCP entry point. A separate Cerebro installation per workspace, source checkout,
hand-edited internal receipts or Native Tools setup must not be prerequisites.
The exact Hermes configuration format and supported-version compatibility are
A4 work; existing example client JSON is not proof of Hermes compatibility.

The accepted Hermes Native Tools integration and Tool Installation Manager remain
**FEATURE FROZEN** during MCP replacement development. Do not expand, remove or
deprecate them as part of this baseline. Existing NG9.2 MCP acceptance does not
constitute acceptance of the ARCH-1 replacement. Independent replacement
acceptance is A6; Native Tools deprecation needs a separate owner decision after
A6 and is not an automatic consequence of passing it.

## Preserved platform contracts

[Graph Protocol 1.0.0](graph/PROTOCOL_V1.md) stays frozen: public SDK contracts,
identity, lifecycle/soft deletion, canonical references and workspace-local Graph
semantics are unchanged. Do not modify Graph Core for workspace management or
individual module onboarding.

Preserve the accepted [DIST-1 installation and recovery guarantees](testing/DIST1_RUNTIME_LIFECYCLE.md):
hash-verified offline architecture-specific runtimes, private execution independent
of system Python after bootstrap, atomic verified activation, retained rollback
releases, runtime references/leases, journaled cleanup/recovery, fail-closed
ownership checks, and workspace-preserving uninstall/offline reinstall. Shared
workspace support must not weaken these guarantees or overwrite sealed artifacts.
A5 authentication/trust design cannot be treated as already implemented by
existing integrity checks.

## Implementation phase boundaries

These boundaries allocate the approved decisions to focused delivery checkpoints;
they do not claim recovery of an unavailable earlier phase document.

| Phase | Deliverable and boundary | State at A0 closure |
| --- | --- | --- |
| A0 | Persist architecture, evidence/compatibility constraints and focused A1 gate; documentation only. | VERIFIED / COMPLETED |
| A1 | Workspace foundation: naming, authorized registration, deterministic selection and explicit activation with one shared installation; preserve legacy selection and domain behavior. No MCP/Hermes redesign, default-module rollout or distribution bootstrap. | NOT STARTED; eligible for separate implementation task |
| A2 | Authorized default initialization of the accepted production set, safe repeat/partial-failure behavior and existing-workspace preservation. Timeline excluded. | NOT STARTED |
| A3 | Persistent authorized MCP bindings on A1 workspace contracts, isolation from CLI activation, effect/module grants and restart behavior. | NOT STARTED |
| A4 | Simplified Hermes MCP setup and actual configuration-format/version compatibility verification using A3. Native Tools remain frozen. | NOT STARTED |
| A5 | Distribution/installation delivery over preserved DIST-1 guarantees, including explicit GitHub Release authentication and trust mechanisms. No release publication without owner authorization. | NOT STARTED |
| A6 | Independent end-to-end replacement acceptance with artifact/commit evidence: shared installation, multiple workspaces, standalone CLI, MCP/Hermes and lifecycle/recovery. | NOT STARTED |

A2 and A3 depend on A1; A4 depends on A3; A5 uses the established workspace and
installation contracts; A6 evaluates the integrated result. A4 format choices,
A5 authentication/trust, Timeline completion/default inclusion and post-A6 Native
Tools deprecation are deferred decisions and **do not block A1**. No phase may
claim independent acceptance from its own local checks. Delivery preparation,
integration and production/release approvals continue to follow
[WORKFLOW](../WORKFLOW.md); A0 requires no candidate build or regression run.

## Focused A1 acceptance criteria

A1 must demonstrate the following using disposable paths and existing local
dependencies; record actual results and affected contracts with the source commit:

1. **Shared installation:** two independent registered workspaces are usable via
   the same installed application outside the checkout. Selecting/activating each
   reaches only its own data; neither requires another runtime/application copy.
2. **Names and identity:** document naming validation, uniqueness/ambiguity rules,
   lookup and canonical-root/identity mapping. Reject invalid/ambiguous targets
   without writes or fallback. Preserve valid legacy registrations, UUID/UID,
   compatible `root` metadata, extra metadata and existing module data/skills.
3. **Consent:** registration occurs only after explicit consent through the shared
   gate. Test directory/name selection alone, declined confirmation and EOF;
   return the documented failure without creating registration, databases or
   activation state. Discovery remains read-only.
4. **Selection and activation:** document precedence for each launcher. Explicit
   target wins; managed persisted activation is deterministic across invocations;
   legacy exact-CWD/`-d` remains functional. Activation is explicit and survives
   restart; invalid/moved/unsafe targets fail closed, preserve prior activation
   on failed change and never redirect to another workspace. Nested directories
   do not inherit registration.
5. **Isolation and failure:** verify sequential and concurrent use of two
   workspaces, safe paths/ownership, cooperating locks and interrupted/failed
   registration or activation. Preserve unrelated data and valid prior state;
   no automatic repair/installation or unrelated workspace data access via reads.
6. **CLI compatibility:** compare the affected pre-change command/help/argument,
   capability, JSON/error/exit and skill contracts. Exercise representative domain
   read/write and discovery through the standalone CLI, with no MCP/Hermes running,
   including existing aliases and recovery routing. No public domain removals or
   changed semantics are permitted.
7. **Existing integrations:** existing managed MCP startup retains its single
   process workspace and grants; CLI selection changes do not rebind it. Preserve
   Native Tools freeze and Graph Protocol 1.0.0. New persistent bindings belong
   to A3, not an A1 requirement.
8. **Verification and delivery:** run focused workspace/registration/help/Next CLI,
   affected installation and compatibility tests plus relevant static checks;
   expand only for shared/critical changes or failures. Check impacted DIST-1
   preservation paths if installation wiring changes. Follow the standing fresh
   local candidate procedure for application changes in the future A1 task;
   separate local evidence from owner-confirmed independent acceptance.

A1 does not need Timeline completion, Hermes format decisions, GitHub Release
credentials/trust decisions, Native Tools deprecation, new module/domain behavior,
full regression by default, or production deployment to satisfy this boundary.

## A0 completion record

A0 is VERIFIED / COMPLETED: this specification, the evidence ledger, roadmap and
document entry points agree on the approved decisions, deferred work, CLI
preservation and A1 boundary. The owner authorized integration of the verified
checkpoint into `develop` and freezing ARCH-1 as the implementation baseline.
This checkpoint changes documentation only. It makes no application,
installation, artifact/selector or live Hermes changes and starts no A1 work.
Content, relative-link, consistency and Git diff/whitespace checks are the A0
verification gates. No regression tests, candidate builds or subagents are used.
