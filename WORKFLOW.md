# Development and release workflow

Use the smallest applicable mode; RELEASE requires an explicit request. Commands:
README.md. Requirements: PRODUCT.md. Pending verification: ROADMAP.md.

## QUICK

For isolated fixes: inspect relevant files/Git state, define acceptance criteria,
make the smallest change on a task branch, preserve existing work, and review
the diff with focused checks. Documentation needs content/link/consistency and
whitespace checks, not application tests.

## STANDARD

For normal development, follow QUICK plus:

- Add/update behavior tests where logic changes. Start with affected functions,
  modules, and direct dependencies; broaden for shared components, integrations,
  critical behavior, or unresolved failures. Avoid rerunning unchanged checks.
- Run relevant pytest, Ruff, and shell checks (README.md). No coverage threshold
  is defined; expand output only to diagnose failures.
- Installation checks use disposable directories, offline wheelhouses, mocked
  services, and installed CLI execution outside checkout. Never test real service
  cleanup or use personal profiles/data/system destinations.
- Security-sensitive changes always require adversarial verification. Obtain
  QA/Security/DevOps review when requested or genuinely needed for risk/complexity,
  not automatically. Review actual changes/evidence without silently editing
  production code. Confirmed HIGH/CRITICAL findings block acceptance.

## ARCH-1 checkpoint boundaries

The owner-approved [ARCH-1 baseline](docs/ARCH1_BASELINE.md) defines workspace
architecture, preserved CLI contracts, phase boundaries and focused A1 acceptance.
ARCH-1 is the **FROZEN IMPLEMENTATION BASELINE**; modifications to its approved
contracts or phase boundaries require explicit owner approval. A0 is
**VERIFIED / COMPLETED**, with owner-authorized integration of checkpoint
`19ba4ea` into `develop`. A1 implementation status and local evidence are recorded
[separately](docs/testing/A1_IMPLEMENTATION_REPORT.md); A0 acceptance does not cover A1.
A0 is documentation only: use QUICK content/link/consistency and diff checks;
do not implement A1, run regression tests or build candidates for that checkpoint.
The earlier application freeze section below records the historical interface
workflow. Future separately scoped ARCH-1 work follows the approved phase
boundaries while preserving public domain CLI behavior, Graph Protocol 1.0.0,
DIST-1 guarantees and the Hermes Native Tools freeze. A0 does not itself authorize
implementation, integration, release publication or deployment. Future application
changes retain the standing candidate-delivery and independent-acceptance gates.

## Application freeze and AI interface

Engine 0.4.28 application source is frozen at the annotated tag
`cerebro-cli-frozen-v1`. The freeze covers Core, existing modules, the public
CLI, Graph Protocol, database schemas, the installer, and application
packaging. Keep these surfaces unchanged on `feature/ai-interface` and route
interface operations through existing application contracts.

Develop the MCP adapter and native structured tools as optional, local-first
entry points. Keep tool schemas, descriptions, response formats, and operational
instructions within the AI interface. Require an explicitly selected workspace
and preserve existing authorization, module availability, and visibility rules.
Keep the interface independent of Hermes and any specific AI agent. Use
Training Lab to evaluate and optimize the interface with reproducible
workspace fixtures and the existing CLI as a comparison point.

Keep owner-confirmed acceptance in Git and archive the independent report
separately from the sealed package. See
[the freeze record](ROADMAP.md#application-freeze-and-ai-interface-development).

## Next development VM delivery

Normally commit on `develop`, then build and designate a fresh Next bundle
using [the Next delivery guide](docs/testing/NEXT_DELIVERY.md). The builder
includes the tester context from the committed Git snapshot. Prior Next bundles
remain available under `.artifacts/next/candidates/` and the private
`.artifacts/next/current.json` designates a single current bundle. Verify it
using `./copy_to_vm.sh --legacy-next --print`. Exercise transfer and installation
with disposable local paths before the owner runs the actual VM commands.

For an explicitly requested pre-integration candidate, use a clean committed task
branch and `scripts/next_candidate.py build --source-branch BRANCH --wheel-source PATH`.
The builder checks the exact branch, clean tree, develop ancestry and original
source provenance. This prepares independent acceptance without integrating into
develop; owner authorization is still required for integration. The default build
continues to require develop. Sealing, selection and verification are unchanged.

## Multi-architecture offline packaging (PORT-4)

Use [PORT-4 build and acceptance](docs/testing/PORT4_MULTIARCH.md) for separate
x86_64/aarch64 artifacts. This workflow deliberately preserves the accepted Next
candidate and selector. Commit on `develop`, build offline from the committed
snapshot, verify both architecture manifests and perform focused disposable
installation checks. Do not select these bundles through `next_candidate.py`.

## DIST-1 private-runtime candidates

Use [the DIST-1 lifecycle guide](docs/testing/DIST1_RUNTIME_LIFECYCLE.md) for
format-4 offline bundles containing standalone CPython. Build with
`multiarch_bundle.py build --runtime-source ...` after committing on `develop`.
An owner-requested pre-integration build may add `--source-branch BRANCH`
on that clean committed task branch; it must descend from develop and does not
authorize integration. The A5 distribution procedure is in
[the installation guide](docs/INSTALLATION_A5.md).
Candidates live separately under `.artifacts/dist1/candidates/`; preserve accepted
Next/PORT artifacts and selectors. Include committed tester context before
sealing and run focused lifecycle/recovery acceptance with two source candidates.

`./copy_to_vm.sh --print` verifies the selected Next identity and its matching
DIST-1 `linux-x86_64` bundle using the sealed `release.json` digest. Running
`./copy_to_vm.sh` transfers it to the existing VM destination with remote integrity
verification, a transfer receipt and atomic publication retaining previous bundles.
Missing DIST-1 artifacts fail closed. Use `--legacy-next` (also with `--print`)
for the original Next testing delivery. Delivery never rebuilds or changes selection.

## Authoritative legacy VM release

Develop and prepare candidates in the separate `codex-cli` checkout on `release/cerebro`.
Integrate completed task commits into that line when authorized. The designated
candidate is selected by `dist/current.json`, independent of version sorting,
directory timestamps, or the presence of stray bundles. Other worktrees and
branches cannot transfer a candidate.

1. Commit the reviewed runtime and transfer changes. Build an offline candidate
   for that full commit SHA in a new, uniquely named directory using
   `scripts/build_bundle.py` and `.artifacts/wheels`. Never overwrite a bundle.
2. Run the applicable regression, integrity, and disposable installed-package
   checks. Distinguish modeled system ownership checks from VM acceptance.
   Finalize and commit `REAL_TEST.txt`. Refresh the new bundle with
   `scripts/build_bundle.py --output PATH --refresh-test-docs` before sealing it.
   The bundle includes REAL_TEST.txt, TESTER_README.md, README.md, PRODUCT.md,
   ROADMAP.md, WORKFLOW.md and the complete docs/ tree.
3. Run `python3 -I scripts/release_candidate.py publish BUNDLE_NAME SOURCE_COMMIT`
   from the primary checkout. The verifier checks the reviewed source,
   provenance, and the whole package. Publication seals the candidate and
   atomically records its designation. Archive predecessors under
   `dist/history/` without overwriting an existing entry. Keep only the designated
   bundle at the top level alongside its designation and archive. A failed
   build or check cannot designate a fallback.
4. In the legacy checkout, verify `./copy_to_vm.sh --print` and dry transfer with local stubs after
   transfer changes. The default root command shows the candidate metadata,
   verifies the package, stages it privately on the VM, and validates it there
   before activating the fixed directory. Its predecessor is retained for
   explicit rollback. Committed release documentation updates can coexist
   with a sealed candidate. Transfer verifies its payload and documentation
   against the original source. A final report committed after the build is
   checked against its eligible Git commit. The sealed files and designation
   are read-only during transfer.
5. The owner manually runs `./copy_to_vm.sh` and the VM commands
   `cerebro_uninstall`, `cerebro_install`, and `cerebro --version`.
   Local delivery authorizes no live SSH/SCP, VM changes, or release publication.
   Development pushes follow the Git rules below and do not authorize delivery.
   Record actual independent results separately. Run the complete suite and
   applicable independent review for an explicitly requested release.

VM workspaces and installations are independent of bundle transfer. See
[REAL_TEST.txt](REAL_TEST.txt) for the candidate, per-workspace acceptance,
and source and package fingerprints. Keep approved module data and Graph
identities in place. An archived package is used only for explicit rollback,
following [the installation and recovery guide](docs/testing/INSTALLATION.md).

## Commits and reporting

Use Git throughout work. Reuse a branch for related work; use a new branch for
independent work. Autonomously commit coherent, checked milestones, including
small fixes. Before risky refactoring, commit a verified baseline only if all
included changes belong to the task. Review full/staged diffs before each commit;
stage explicit task paths/hunks, never `git add .` or `git add -A`. If existing
changes cannot be separated reliably, preserve them and explain the deferred
commit. Use imperative English subjects. Keep incomplete work on task branches;
main/master is the accepted version. Integration/merge requires explicit owner
authorization; the automatic push policy does not authorize integration. Never
discard work, force-push, or rewrite published/shared history.

### Private GitHub remote and foreground pushes

The canonical repository is connected to the private GitHub repository
`https://github.com/ikatz87/cerebro-next` as `origin`. Preserve the existing task
branch, authorized `develop` integration, local candidate delivery, and independent
acceptance workflow. Apply these rules during each development task:

- After successful targeted verification and diff review, commit completed work
  and automatically push it to the corresponding branch on `origin`. For a new
  task branch, use `git push --set-upstream origin <branch>`; for an existing
  branch, use `git push origin <branch>`. Check the branch and destination first.
  Never push uncommitted or unverified work; incomplete milestones remain local
  until completed and checked. Documentation-only work uses the QUICK content,
  link/consistency, and whitespace checks rather than application tests.
- After an explicitly authorized integration into `develop`, run the applicable
  integration checks and automatically push `develop` with
  `git push origin develop`. Explicit task authorization may also permit direct
  documentation commits on `develop`. Neither push nor local verification
  establishes independent acceptance.
- Never merge into or push `main` without explicit owner authorization. Never
  force-push, rewrite published history, or automatically delete remote branches.
  Never publish GitHub releases without explicit owner authorization, and never
  change repository visibility. Release and production deployment authorization
  remain separate from development push authorization.
- Never commit secrets (including credentials and private keys), personal workspace
  data, SQLite or other databases, personal profiles, venvs, bundles, or local
  installation artifacts.
  Inspect the staged diff and paths before committing; ignored files are not
  permission to include private data.
- If a push fails, report the failure and retain the local commit. Do not bypass
  authentication, repository protections, or resolve divergence by force-pushing
  or rewriting published history. Report any required owner action.
- Pushes are foreground steps of the current task. Do not introduce automatic
  background synchronization.

### Reporting and independent acceptance

PRs describe problem, behavior, checks, limitations, issues, and screenshots for
visible UI changes. At the end of each development task, report scope, commit
hash, branch, push outcome (including failures or why no push was attempted),
actual checks/reviews, agents (if any), risks, and pending approvals. Distinguish
local verification from independent acceptance. Completion statuses:

- **IMPLEMENTED**: implementation exists; report local checks separately and keep
  independent acceptance pending until owner-confirmed independent results exist.
- **VERIFIED**: for documentation-only tasks, the required content/diff checks
  passed; for implementation acceptance, only record owner-confirmed independent
  verification with its evidence and scope. Never independently certify your own
  implementation as ACCEPTED or VERIFIED.
- **BLOCKED**: dependency, environment, permission, or decision prevents completion.
- **REJECTED**: verification found unresolved blocking defects.

A documentation VERIFIED status does not certify the application or VM delivery.
Record external test or review results only when they have been confirmed.
Successful local tests, candidate checks, commits, pushes, and authorized
integrations do not replace independent acceptance. Preserve accepted
checkpoints and record new acceptance only from owner-confirmed independent
results, with the tested commit/candidate, evidence, and limitations.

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

## A6.0-R1 local closure and A6.0 readiness — 2026-12-02

The owner explicitly authorized fast-forward integration of
`fix/a60-r1-regression` (`86e406b`, `8771472`) into `develop` and recording:

- A6.0-R1: **LOCAL VERIFIED / COMPLETED**.
- A6.0: **LOCAL VERIFIED — READY FOR INDEPENDENT ACCEPTANCE**.
- Final regression: **2684 passed, 2 skipped, 0 failed, 0 errors**. Both skips
  require unavailable original historical B5.2 artifacts.

These are local checkpoint labels, not independent acceptance. Independent
acceptance has not started. Preserve the verified candidate
`ng-86e406b22edcba16a551df4130c72ccaf033c21c` and its existing selection/digests;
closure documentation does not require rebuilding unchanged artifacts or editing
sealed tester context. Recheck provenance, manifests, remote synchronization
and clean Git state for integration. See [R1 evidence](docs/testing/A60_R1_REMEDIATION.md).

The full application feature freeze remains unchanged. Record
[NG11 requirements](ROADMAP.md#ng11-requirements-for-later-owner-review) for later
owner review only; no naming, command consolidation, production deployment or
GitHub Release publication is authorized by this closure.

## DIST-1 VM delivery integration — 2026-12-02

The owner authorized fast-forward integration of `fix/dist1-vm-delivery`
(`101754345bee0e5d805a442a1a3c6e89d18fd1ce`) into `develop`. Delivery defaults to
the selected candidate's DIST-1 x86_64 installation bundle; `--legacy-next`
retains the explicit Next testing delivery. Status: **IMPLEMENTED / LOCAL VERIFIED**;
this records delivery checks and an actual transfer, not independent acceptance.

After integration, the following checks passed:

- `.venv/bin/python -m pytest -q tests/test_vm_delivery.py tests/test_next_candidate.py tests/test_multiarch_bundle.py tests/test_release_candidate.py`:
  **45 passed**, one existing AnyIO/pytest deprecation warning.
- `.venv/bin/python -m ruff check scripts/vm_delivery.py scripts/publish_vm_bundle.py tests/test_vm_delivery.py`.
- `sh -n copy_to_vm.sh` and `git diff --check`.
- `./copy_to_vm.sh --print` and `./copy_to_vm.sh --legacy-next --print`:
  both verified the preserved selected identity, respectively format 4 and format 2.

The actual owner-authorized transfer was executed before integration with
`./copy_to_vm.sh` and completed with exit 0. SSH/SCP delivered candidate
`ng-86e406b22edcba16a551df4130c72ccaf033c21c`, `linux-x86_64`, format 4, to
`ilija@192.168.122.86:/home/ilija/profiles/ilija/cerebro_next/bundle_for_testing`.
The VM publisher verified `SHA256SUMS` and every payload file, wrote the transfer
receipt and atomically published the bundle. Its expected manifest SHA-256 is
`a0c8676c7e4809b93a6165394eaba6a38d4ea80f3e802de61e5a60495b53b7d7`.
The previous published bundle was retained at
`/home/ilija/profiles/ilija/cerebro_next/bundle_for_testing_history/previous-kwjd8yfk/bundle_for_testing`.
An initial transfer attempt was safely rejected because the legacy publisher
did not allow `+` in the runtime archive name; `1017543` fixes that compatibility
issue, with regression coverage. The successful transfer used the corrected publisher.

The Next selector remains unchanged: candidate
`ng-86e406b22edcba16a551df4130c72ccaf033c21c`, manifest SHA-256
`48c0244f398097ffa7e02cf08c7cff03debab551aa1aec37fb07fb0e22baf07f`.
No candidate was rebuilt or reselected, no installation was run, and no sealed
tester context or application code was changed for this integration. No additional
agents or independent reviewers were invoked. Independent acceptance has not
started. The full application feature freeze and A6.0 readiness status above
remain unchanged.
