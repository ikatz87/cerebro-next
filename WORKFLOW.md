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

## VM candidate delivery (standing user authorization)

After each change affecting application behavior, installation, or delivered bundle
contents, prepare the latest local VM candidate as part of the task. No separate
user reminder or RELEASE request is needed for this local preparation. Workflow-only
documentation changes do not require rebuilding unchanged payloads.

Codex owns local implementation, bundle preparation and verification in this
repository. The user manually transfers, installs and tests the bundle on the VM
with their local model. VM installation/profile paths are not local development
resources. Do not probe them or request old installed-CLI diagnostics as a gate
for local delivery. Record user-reported VM results separately from local checks.

- Build offline from the current reviewed source into a new, unique directory using
  `scripts/build_bundle.py` and `.artifacts/wheels`. Never overwrite any candidate.
- Verify included scripts and application wheel against the current source, check
  pinned wheel hashes, and run relevant checks plus disposable installation smoke
  checks. Report environment blockers and distinguish modeled checks from actual
  shell/VM acceptance; do not weaken ownership validation to obtain a pass.
- Only after a successful build and applicable verification, archive the previous
  top-level bundle into `dist/history/` without overwriting. Keep one current bundle
  and history directly under dist/. A failed build must leave the prior selection.
- Every build must include root REAL_TEST.txt, TESTER_README.md, README.md,
  PRODUCT.md, ROADMAP.md, WORKFLOW.md and the complete docs/ tree. TESTER_README.md
  comes from docs/testing/TESTER_README.md and tells the tester model what to read.
- Update REAL_TEST.txt with this candidate, user-run acceptance commands
  and outstanding local verification. Confirm `bash copy_to_vm.sh --print`
  selects the new candidate and check SSH/SCP arguments using local stubs when
  transfer behavior changes. A stale candidate is not a completed delivery.
- Report the selected bundle and limitations. Local preparation does not authorize
  SSH/SCP, VM destination deletion/overwrite, merge, push, publication, or deployment.
  Before final local verification, refresh the newly prepared candidate's tester
  documents after the report is finalized:
  `.venv/bin/python scripts/build_bundle.py --output dist/<candidate> --refresh-test-docs`.
  Verify bundled documents against source. The refresh updates documentation only,
  never application wheels, hashes or installers. Current delivery documentation
  is refreshed again automatically by copy_to_vm.sh before real SSH/SCP; --print
  remains read-only. This documentation refresh is authorized for the selected
  current candidate; archived bundles remain untouched.
  Give the user the producing worktree's script path and candidate name.
  Use `copy_to_vm.sh --print --expect-bundle NAME` for preview and keep
  `--expect-bundle NAME` for transfer. An existing VM destination causes refusal.

## RELEASE (explicit request only)

1. Complete applicable reviews, full-suite, lint, shell, and installation checks.
   Report failures/environment blockers; never weaken tests or security checks.
2. Build a fresh bundle in a new directory with `scripts/build_bundle.py`.
   Include CLI `install.sh`, `install_cli.py`, application/runtime wheels,
   hash-checked requirements, and the standalone pull helper. After successful
   build/local verification, move previous top-level dist entries to dist/history,
   keeping only the new bundle and history directly in dist. Move whole directories;
   never move history into itself, delete old bundles, or overwrite archive names.
   Stop on collisions. A failed build must not replace the current delivery.
3. Verify shell installation in disposable destinations and affected commands
   outside checkout. Record artifact/results; wheel-only checks do not verify
   shell installation.
4. Only when preparing this new delivery, update REAL_TEST.txt with its exact
   artifact/acceptance commands. copy_to_vm.sh automatically selects the single
   top-level bundle, excluding history; zero/multiple bundles or incomplete inputs
   fail before SCP. No script path edits or mtime selection are needed. Keep
   the [VM transfer notes](docs/testing/kopiranje-vm.txt) generic. Preserve the
   user-configured transfer destination in copy_to_vm.sh unless the user changes it.
   Syntax-check copy_to_vm.sh and verify SCP arguments
   using a local stub. It is the sole user transfer entry point, run on the
   development computer. SSH/SCP execution requires an explicit request; stop if
   the bundle already exists on the VM. Do not change PATH or personal installs.
5. Obtain actual user VM/Hermes acceptance results using REAL_TEST.txt; fix and
   retest affected behavior. Local checks, transfer, and direct wheel installation
   are distinct from VM acceptance. Never invent Hermes review results.
6. After successful acceptance, obtain explicit approval for merging the identified
   branch. Integrate only complete, reviewed, committed changes; resolve conflicts
   manually and repeat relevant checks. Push/publication/deployment need separate
   approval. Documentation-only integration needs no bundle or VM test, but still
   requires merge approval.

## Commits and reporting

Use Git throughout work. Reuse a branch for related work; use a new branch for
independent work. Autonomously commit coherent, checked milestones, including
small fixes. Before risky refactoring, commit a verified baseline only if all
included changes belong to the task. Review full/staged diffs before each commit;
stage explicit task paths/hunks, never `git add .` or `git add -A`. If existing
changes cannot be separated reliably, preserve them and explain the deferred
commit. Use imperative English subjects. Keep incomplete work on task branches;
main/master is the accepted version. Never discard work or rewrite shared history.

PRs describe problem, behavior, checks, limitations, issues, and screenshots for
visible UI changes. Report scope, branch/commits, actual checks/reviews, agents
(if any), risks, and pending approvals. Completion statuses:

- **IMPLEMENTED**: change exists; required verification is incomplete.
- **VERIFIED**: task-specific checks and applicable blocking reviews passed.
- **BLOCKED**: dependency, environment, permission, or decision prevents completion.
- **REJECTED**: verification found unresolved blocking defects.

A documentation VERIFIED status does not certify the application or VM delivery.
Hermes is a future external reviewer; no integration or review may be assumed.
