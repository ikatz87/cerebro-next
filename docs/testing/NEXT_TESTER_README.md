# BTS-SCHEMA-002 internal clean-install candidate

For the first source handoff, compare the reviewed file hashes and run the
focused source tests in an isolated project directory. Record the exact hashes
and results for Ilija. Bundle and VM installation checks belong to the later,
separately authorized phase.

After approval, supply the full reviewed commit SHA and existing locked offline
inputs. The internal build produces a Linux x86_64 bundle with a private runtime.

```sh
python3.12 -I scripts/multiarch_bundle.py build --internal-bts \
  --expected-source-commit REVIEWED_FULL_COMMIT_SHA \
  --wheel-source /path/to/locked-wheelhouse --runtime-source /path/to/locked-runtime
```

Obtain the expected SHA-256 of `SHA256SUMS` separately through a trusted
channel. Verify the bundle and compare the reported source commit to the
reviewed commit before the authorized trial on a clean Linux x86_64 target.

```sh
python3.12 -I scripts/multiarch_bundle.py verify --internal-bts \
  --bundle /path/to/linux-x86_64 --sha256 TRUSTED_BUNDLE_SHA256
/path/to/linux-x86_64/cerebro-install --sha256 TRUSTED_BUNDLE_SHA256 --human
```

Check that `cerebro --version` reports `1.0.0a5.dev1` and
`cerebro-manage status --human` reports the installation. Run as the
installing user and record any existing administrator prompt for system
launchers. Workspace initialization requires a separate user action.

# BTS-PILOT-001 internal CLI candidate

For VM014, follow the BTS-PILOT-001 section of `REAL_TEST.txt`. Verify the
supplied SHA-256 of `SHA256SUMS` and the source commit in `candidate.json`
before and after transfer. Keep the prior installation available. To stop
the trial, stop using the private VM014 launcher and return to the prior
launcher. Preserve VM014 and its evidence for review.

# BTS-DIRECTORY-002 private VM candidate

For a BTS-FORGE-002 task bundle, start with the matching section of
`REAL_TEST.txt` and the [Forge and Workflows guide](docs/modules/FORGE_WORKFLOWS.md).
Use only the x86_64 offline bundle with the independently supplied checksum.
An installed VM trial requires separate owner authorization.

Read the first entry in `REAL_TEST.txt` and the
directory upgrade and retest procedure at `docs/testing/BTS_DIRECTORY_002.md`
in the bundle. In the source tree the same guide is alongside this file.
Candidate identity and architecture are in `candidate.json` and `target.json`.
Obtain the trusted SHA-256 of `SHA256SUMS` from the handoff. Hermes records
independent results only after Ilija authorizes this candidate and VM trial.

# Cerebro 1.0 Alpha

For BTS-QA-FIX-001, use the unpacked `linux-x86_64` directory from the
`feature/bts-dev-001` candidate. Obtain the owner-approved SHA-256 of
`SHA256SUMS` and follow the instructions at the start of `REAL_TEST.txt`.
Record the exact source commit alongside independent VM test results.

# RELEASE-1 — workspace recovery storage management

Use a disposable workspace and isolated XDG state and configuration. Follow
the workspace backup and retention guide in the bundled docs. Confirm the
default settings, disable automatic backup and make a write, then manually
snapshot and restore that write. Re-enable automatic backup and verify a new
baseline followed by a new protected mutation. Move the disposable source
aside and use the installed recovery CLI to list and restore by UUID.

Preview cleanup with small limits, protect a candidate, and confirm the stale
plan is rejected. Re-preview, authorize only that plan, and verify invalid
generations, staging and protected history remain available. Exercise the
separate policy command with cleanup disabled and enabled. Independent VM
acceptance is pending.

# REBRAND-1 — Cerebro public commands

For a rebranded DIST-1 bundle, run `./cerebro-install` with the trusted bundle
digest. Use `cerebro --version`, `cerebro mcp --help`, and
`cerebro-manage status`. Upgrade a disposable existing DIST-1 installation
using the same prefix and confirm both generations of launchers work through
rollback. Existing managed Hermes entries keep their binding and server key.
New MCP entries use `cerebro`. The historical checks below use the launcher
names shipped by their recorded candidates.

# REC-4 — restore from central recovery

Use disposable workspaces with isolated XDG state and configuration. Run
`python -m cerebro.recovery_snapshots list --workspace-id UUID` without the
source directory. Restore to the original path with
`python -m cerebro.recovery_snapshots restore --workspace-id UUID --offline --yes`.
Add `--generation-id UUID` to select a specific valid generation. Latest
selection uses the verified creation time and skips invalid generations.
The original parent directory must exist and allow staging a sibling directory.

Stop all workspace processes. Add `--replace` to authorize replacement of an
existing workspace with the same UUID. The command preserves the previous
directory at the reported `original` path. On Linux, replacement requires
atomic directory exchange on the destination filesystem. If interrupted,
inspect the original workspace location and the private sibling
`.cerebro-restore-*` staging directories before authorizing a new attempt.
The `original` entry in an interrupted stage can hold the staged generation
before the exchange or the prior workspace after it.

Verify that workspace, entities and Graph references retain their IDs and that
a revoked MCP binding remains revoked. The MCP binding store must be outside
the workspace. Restored incomplete generations or Graph outboxes may require
explicit maintenance. The command preserves their recorded data.

Source loss leaves recovery history available. An owner can explicitly delete
published generations and capture staging with
`python -m cerebro.recovery_snapshots delete-history --workspace-id UUID --yes`.
Deletion requires resolved pending recovery and leaves the UUID catalog and any
preserved workspace directories in place.

Keep this task-branch candidate unselected. Independent and VM acceptance are
pending.

# REC-3 — automatic mutation protection

Read [../RECOVERY_MUTATIONS_REC3.md](../RECOVERY_MUTATIONS_REC3.md) for scope, recovery errors and reprotection.
Use disposable workspaces and isolated XDG state. Verify initial generation,
single generation for a bulk write, no generation for a pure read, and inspect
pending state after a simulated post-commit failure. Preserve selectors.
Independent acceptance remains pending.

# REC-2 — consistent full recovery generations, no promotion

Read ../RECOVERY_SNAPSHOTS_REC2.md for the explicit snapshot/list commands,
consistency boundary, supported journal mode, measurements and limitations.
Use only synthetic workspace data with isolated XDG_STATE_HOME. No mutation hooks,
restore orchestration, automatic retention or background worker is enabled.
A fresh local candidate is prepared from the committed REC-2 task branch and
remains unselected. Preserve existing selectors. No transfer, promotion, merge or
deployment is authorized; independent owner acceptance remains pending.

# REC-1 — local storage foundation, no promotion

REC-1 adds explicit central recovery storage primitives only. It does not yet
make ordinary mutations recoverable or change acknowledgment behavior. See
[REC-1 contracts and local verification](../RECOVERY_STORAGE_REC1.md).
Use only synthetic workspaces and isolated XDG_STATE_HOME. Check catalog access
and pending intent after deleting the disposable source, private permissions,
UUID contention and fail-closed metadata handling. No automatic retention,
snapshot generation, restore orchestration, mutation hooks or services exist.
The fresh local task-branch candidate remains unselected. Preserve all existing
selectors and candidates; no VM transfer, promotion, merge or deployment is
approved. Independent owner acceptance remains pending.

# Workspace discovery compatibility follow-up — no candidate promotion

Branch: `feature/local-workspace-discovery-compat`, based on `2da872a`.
Owner decision: historical audit evidence is not a prerequisite; do not investigate
it further. The currently verified state is:

- Installed VM candidate: `ng-545390c68d24a1c33a0a91dfed9cc215f7a64e52`.
- Local selected rollback baseline: `ng-2da872a689ddb313c81d112f5e8e60d1d2b840d5`.
- Historical audit candidate identity: **unverified**.

Both candidates and the current selector must be preserved. Any fresh local
build stays unselected: no candidate selection, VM deployment, Timeline changes
or integration. A new promotion or merge needs
explicit owner approval. Earlier candidate and test results below describe the
baseline only and do not certify this follow-up or the independent CLI audit.

Check conflicting local layouts (including invalid candidates), explicit overrides,
canonical/symlink handling and no fallback on local failure. Check root help,
version and independent commands with resolution disabled; JSON and scripted
formats must remain clean. Check administrative commands and authorized incomplete
initialization retry. Discovery is a routing convenience, not a security boundary.
It cannot restrict an agent with unrestricted terminal or filesystem access.

Local follow-up checks: 314 distinct focused pytest cases passed (42 local
discovery/compatibility, 271 CLI/help/registry/consent/initialization/Next/discovery,
one persistent MCP binding regression outside the sandbox). The first help run
had six failures from Rich wrapping a footer phrase; the corrected footer passed
all help tests. Ruff passed for application code and changed tests; Git diff
whitespace checks passed. No full regression or independent acceptance was run.
The selected baseline payload and the older retained Next candidate both passed
manifest verification; the selector remained byte-for-byte unchanged (SHA-256
`4dced15a762516a78c95a00f6b1cb448ece7ee4c9b3f8e424ec4a17d7d60ea76`).
No additional agents or independent reviewers were used. Historical audit identity
remains unverified; its evidence was not investigated further.

# Baseline local workspace discovery candidate

Task branch: `feature/local-workspace-discovery`; integration is not authorized.
The owner authorized a local pre-integration candidate. Read the leading local
workspace discovery section of REAL_TEST.txt. Use disposable workspace data;
verify all three exact local layouts, global fallback, explicit overrides,
invalid-candidate failure, source display, JSON compatibility and MCP isolation.
Use candidate.json and SHA256SUMS for exact identity. Local verification is
separate from owner-run VM/model acceptance. No independent acceptance is claimed.

Local checks (2026-12-04): 501 focused pytest cases passed, no remaining failures:
305 workspace discovery/registry/consent/initialization/isolation and Next CLI;
76 module inventory; 68 CLI discovery/Graph/recovery/candidate/delivery;
52 MCP binding/server cases. Ruff passed for application code and changed tests;
Git diff whitespace checks passed. Earlier assertions assuming implicit access to
unregistered local metadata were updated to require rejection and verify the
preserved explicit-directory behavior. MCP runs stalled in the sandbox AnyIO
loop and were interrupted; the full 52-case MCP group passed outside the sandbox.
No additional agents or independent reviewers were used. VM/model acceptance
and merge approval remain pending. No schema, Graph Protocol, module architecture,
MCP authorization or installation architecture changes were made.

Historical context follows.

# Current A6-R2 stabilization candidate

Pre-integration branch: `feature/a6-r2-stabilization`. Owner-approved investigation
baseline: `ab8db18`. Integration into develop and release publication remain
unauthorized. **IMPLEMENTED; independent acceptance required.** Read the leading
A6-R2 section in REAL_TEST.txt and [implementation/evidence/acceptance plan](A6_R2_STABILIZATION_IMPLEMENTATION.md).
Use sealed candidate.json/release.json and SHA256SUMS for exact identity; post-build
evidence in the repository can be newer than the bundled context.

F10 endpoint authorization and F14 permission awareness are the first acceptance
gates. Run identical focused Hermes scenarios on GPT-6 Luna and Gemma4:26b; record
actual calls/context rather than inferring savings from tool counts. Test all
production MCP modules, CLI interoperability, read-only/partial grants, live
revocation, no forbidden metadata, contextual uncertain-write recovery, upgrade
and preserved data. Timeline stays independently installed and explicitly granted.
New MCP tools do not expand Native manifests; Graph Protocol remains 1.0.0.
The owner performs VM transfer/installation; no VM or model acceptance is claimed.

Historical context follows and does not override this section.

# Current A6.0-R1 remediation candidate

The owner authorized integration of `fix/a60-r1-regression` into `develop` on
2026-12-02, including `86e406b` and `8771472`.
A6.0-R1: **LOCAL VERIFIED / COMPLETED**.
A6.0: **LOCAL VERIFIED — READY FOR INDEPENDENT ACCEPTANCE**.
Independent acceptance has not started. Preserve the verified candidate
`ng-86e406b22edcba16a551df4130c72ccaf033c21c` and source `86e406b`; later
closure documentation does not change or rebuild its sealed payload.
Full local regression: **2684 passed, 2 historical B5.2 skips, 0 failures/errors**.
The full application freeze is preserved. Only directory-selection and schema-8
recovery defects are fixed; Native Tools runtime/assets and MCP authorization
remain intact. Timeline remains outside default production modules.

Read [R1 classifications and evidence](A60_R1_REMEDIATION.md), the leading R1
section of REAL_TEST.txt and [recovery boundaries](WORKSPACE_RECOVERY.md).
Use sealed manifests for exact candidate/source/hash identities. Repository
post-build evidence can be newer than bundled context. Old A6.0 candidates retain
their original known defects and are preserved for comparison and rollback.
No VM transfer, actual Hermes/model or ARM64 hardware acceptance is claimed.
The original B5.2 artifact remains unavailable; its two explicit skips remain.

Historical contexts follow and do not override this R1 section.

# Current A6.0 consolidated pre-Alpha context

TL-2 (`ade6dc8`, `2150f1b`) is integrated into develop with owner authorization.
Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
A full application feature freeze permits only confirmed defect, security,
compatibility fixes and documentation before Alpha. Timeline stays outside the
default production modules; Native Tools and Graph Protocol remain frozen.
Start with [A6.0 procedures](A60_ACCEPTANCE.md) and REAL_TEST.txt. Use sealed
candidate.json/release.json and SHA256SUMS for exact source/artifact identity.
Local results and post-build identities are recorded separately in the repository's
A60_VERIFICATION_REPORT.md. No actual Hermes/VM/ARM64 acceptance is asserted.

Direct private-runtime verification must use -I -B; use the updated source
TL-2 checker, which also disables bytecode in child workers. Initial full
regression found a confirmed interactive module directory-selection defect;
this candidate is for defect verification, not independent acceptance.

Historical context follows; old phase authorizations do not override A6.0.

# Current TL-2 pre-integration candidate context

TL-2 is IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED on
`feature/tl2-durable-context`. Integration into develop is not authorized.
Read [the contract](../TIMELINE_TL2.md), [local evidence](TL2_IMPLEMENTATION_REPORT.md)
and the leading TL-2 section in REAL_TEST.txt. Use sealed candidate.json for exact
source identity. The new Next candidate is a local installable compatibility/VM
payload, not independent VM/Hermes/ARM64 acceptance. A1–A5 infrastructure is frozen;
A6 and NG11 are excluded. Timeline remains outside default production modules.
Contacts schema 9 requires a backup before first use; old applications fail closed.

# Current A5 candidate context

A1–A5 are integrated into develop with owner authorization. A5 source is
`24de832665b3c177071b6ead3e6216c123f98bb5`, status
IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED. Start with [A5 installation](../INSTALLATION_A5.md),
[local evidence](A5_IMPLEMENTATION_REPORT.md) and REAL_TEST.txt's A5 section.
DIST-1 format-4 artifacts are the A5 installation candidates; the Next development
candidate remains a compatibility/VM payload, not proof of private-runtime setup.
Record actual source/candidate identity from their sealed manifests. Fixture Hermes
checks, local x86_64 execution and aarch64 artifact preparation are not independent
VM/Hermes/ARM64 hardware acceptance. A6 remains excluded; Native Tools stays frozen.

# Current A4 candidate context

A3 is integrated into develop with owner authorization (`506f18b`). A4 is
IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED, integrated
into develop with owner authorization (`024e208`) on 2026-12-01. Independent VM/model and
Hermes runtime acceptance is deferred until consolidated pre-Alpha acceptance.
Start with [A4 setup](../HERMES_MCP_A4.md), [local evidence](A4_IMPLEMENTATION_REPORT.md)
and the A4 section in bundled REAL_TEST.txt. Use candidate.json for exact identity.
Fixture-based Hermes YAML verification is not actual Hermes runtime acceptance.
A5–A6 are excluded. Native Tools remains frozen.

# Cerebro Next candidate testing

A1 and A2 are integrated with owner authorization. A3 persistent MCP bindings are
IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED, integrated into
develop with owner authorization (`506f18b`). Independent VM/model and Hermes
acceptance is deferred to consolidated pre-Alpha acceptance. Start with the A3
section in REAL_TEST.txt, [binding contract](../WORKSPACES_A3.md) and
[local evidence](A3_IMPLEMENTATION_REPORT.md). Use candidate.json for exact identity.
This historical A3 context predates A4; A5–A6 remain excluded. Native Tools and existing integration destinations remain frozen.

TL-1 has a partial implementation boundary awaiting independent acceptance.
Start with [Timeline scope and usage](../TIMELINE_TL1.md) and the new first section
of bundled REAL_TEST.txt. Contextual Contacts CREATE/FIND-OR-CREATE are unavailable;
LINK and discovery with explicit selection are the delivered reference integration.
Do not interpret an earlier accepted candidate as containing these changes.

NG9.2 is ACCEPTED / VERIFIED after owner-confirmed independent VM and Hermes
functional acceptance with `gemma4:26b`. Current checkpoint:
`docs/testing/NG92_ACCEPTANCE_CHECKPOINT.md`; usage: `docs/MCP_STDIO_NG911.md`.
The accepted sealed candidate is `ng-0b97ef2fa0f4cb574f062d78f4a91fc4ac643086`.
Its bundled pre-acceptance tester context remains unchanged; the later checkpoint
in the development repository supersedes that context. NG9.3 is NOT STARTED.
NG6.2.1 acceptance remains frozen in `docs/testing/NG621_REAL_TEST.txt`; its
root-cause and configuration contract are in `docs/HERMES_INTEGRATION_NG621.md`.

Start with `REAL_TEST.txt` in the bundle for the acceptance checklist and
`candidate.json` for the exact build identity. For transfer, offline
installation and rollback, follow `docs/testing/NEXT_DELIVERY.md`.

Run application checks with the isolated Next launcher and interpreter under
`/home/ilija/profiles/ilija/cerebro_next/testing/install`. Use the workspace
reported by `cerebro-next workspace` for native Notes, Learning, Projects, Contacts, Companies, Tasks and Calendar tests. Record the
candidate ID, commands, exit codes and PASS, FAIL or BLOCKED with evidence.

Use `cerebro-next` for commands in the frozen CLI help and bundled skills
that show the original `cerebro` executable. For Hermes plugin configuration
and the remaining independent checks, see `docs/TOOL_MANAGER_NG51.md` and `docs/testing/NG54_REAL_TEST.txt`. NG6.2 acceptance and inventory: `docs/testing/NG62_REAL_TEST.txt` and
`docs/NATIVE_TOOLS_NG62.md`. NG6.1.1 accepted scope is in
`docs/testing/NG611_REAL_TEST.txt`; prior domain acceptance: `docs/testing/NG61_REAL_TEST.txt`; inventory: `docs/NATIVE_TOOLS_NG61.md`.

## PORT-4 architecture bundles

PORT-4 artifacts use a separate delivery path and preserve the selected accepted
Next candidate. Follow [PORT-4 acceptance](PORT4_MULTIARCH.md), included at
`docs/testing/PORT4_MULTIARCH.md` in the bundle, for the exact disposable Pi
checks. Runtime lifecycle management and online bootstrap are outside scope.

## DIST-1 runtime lifecycle

Use `docs/testing/DIST1_RUNTIME_LIFECYCLE.md` inside format-4 bundles for offline
installation, runtime integrity, upgrades, rollback, cleanup and recovery.
PORT-4/PORT-5 are independently ACCEPTED / VERIFIED; the extracted PORT-3 runtime
was disposable and need not remain installed. DIST-1 bundles contain their own
architecture-specific runtime and retain the shared application wheel.
