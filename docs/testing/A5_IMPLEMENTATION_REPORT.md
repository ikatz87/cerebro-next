# A5 local implementation evidence

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Branch: `feature/a5-dist1-installation`, based on develop `548d02b` after
owner-authorized A4 integration (`024e208e94aaee6f653e4395f74f5312c7c097b5`).
The owner authorized integration of `24de832665b3c177071b6ead3e6216c123f98bb5`
into develop on 2026-12-01. Post-integration A5/retrieval tests: 28 passed.
Independent VM/Hermes/ARM64 hardware acceptance is deferred
to consolidated pre-Alpha acceptance. No subagents, external reviewers or Hermes
review were used; no unnecessary full regression suite was run. A6 is not implemented.

## Changes and acceptance scope

[Installation contract](../INSTALLATION_A5.md) documents the single DIST-1-based
public workflow, supported platforms, authenticated retrieval, trust and migration.
The existing bundle entry point dispatches format-4 payloads to DIST-1; no separate
installer is introduced. Additions include public command/PATH publication,
explicit known-link migration, immutable controller snapshots, additive human
output, a default previous-application rollback and removal inventories.
Original DIST-1 receipts/controller code and absolute launcher destinations remain.
New fresh installations reserve only an empty compatibility workspace directory;
workspace initialization/registration/activation and AI integration are explicit.

Newly inventoried releases refuse removal if unknown/changed files appear. Legacy
releases without inventories are retained, including runtime references and any
nested user data. Existing leases, runtime integrity, journaling and offline
backup/recovery contracts remain. Installation never opens or migrates databases.
The current snapshot manager survives application uninstall and reinstalls offline.
Application rollback preserves newer management code. Arbitrary legacy installs
are not converted in place; only explicit validated public-link migration is added.

A standalone stdlib retrieval/preparation helper produces deterministic Release
archives and delegates credentials to GitHub CLI. Retrieval requires exact private
repository/tag/source/architecture plus an independently trusted expected archive
digest, verifies before extraction and never installs/executes downloaded content.
Tests simulate transport/authentication; no actual Release is created or fetched.

## Executed local checks before sealing

- A4 authorized integration: `tests/test_hermes_mcp.py` — 45 passed.
- Initial DIST-1/multiarch compatibility — 44 passed.
- New lifecycle/legacy/public-link tests plus DIST-1 — 31 passed before the
  default rollback and post-replace fsync cases were added.
- Retrieval/reproducibility/authentication/archive safety — 10 passed.
- Combined A5 lifecycle, DIST-1, retrieval, multiarch, Next installer and candidate
  tests — 80 passed; subsequently added activation-fsync restoration is covered
  by the focused A5/DIST-1 rerun.
- Final focused A5/DIST-1/Next installer run: 45 passed.
- Final retrieval/multiarch/Next candidate run: 38 passed.
- Ruff on changed Python files, shell syntax and Git diff/whitespace checks passed.
- Reviewed PyPI provenance for both architecture dependency locks: 41 distinct
  cached wheels verified, including the A4 PyYAML wheels. No global packages changed.

Adversarial cases cover unknown public files/prefixes; explicit-only known-link
migration; receipt identity retention; unknown application data blocking removal;
legacy data retention; interrupted controller publication and activation; missing
rollback targets; wrong digests; traversal, symlink/hardlink and duplicate archive
members; sanitized authentication failures. Existing tests cover busy leases,
runtime corruption, architecture/libc rejection and journal recovery.

An initial static failure was an unused import in a new test; it was removed
and Ruff passed. The first installed check exposed an incorrect database fixture
path in the verification harness (not an application schema failure). The harness
now asserts the real module database exists before injecting an unsupported
version. A fresh final candidate is built after this correction. Five bootstrap trust/dispatch
cases also passed; the final A5-specific file has 17 passing tests, including offline recovery dispatch. The same offline entry also dispatches recovery/status/rollback/uninstall, allowing
first-install recovery without knowing internal script layout. The public
bootstrap also verifies the supplied expected manifest digest and all checksums
before executing bundled DIST-1 code; existing Next transfer receipts remain enforced. Pytest reports the existing AnyIO `CallSpec2` deprecation warning.
Legacy Next mutation entry points additionally reject DIST-1 prefixes to prevent
bypassing runtime leases/inventories; focused tests cover this boundary.
No security checks/tests were suppressed. All modeled tests use disposable paths.

## Candidate preparation and installed verification

A distinct previous supported baseline was built from integrated A4/develop:
`ng-548d02bed5edaf6216637b92d0ff87b1717cb252`, both x86_64 and aarch64, using the
existing pinned runtime archives and offline wheelhouse. This preserves source
provenance rather than relabeling an old payload. Final preparation uses the clean
committed A5 task branch via `multiarch_bundle.py build --source-branch ...`.
The supplementary Next candidate preserves the standing local VM development
selection workflow; A5 private-runtime verification uses DIST-1 format-4 artifacts.
All sealed candidates and predecessors are retained, never overwritten.

After committing tester context, run `scripts/check_a5_installation.py` with both
trusted x86_64 bundle paths/digests. It installs the prior supported DIST-1 controller,
creates two workspaces and explicit A4 configuration, upgrades through the new
public workflow and runs CLI/private-manager commands outside the checkout with
system Python absent from PATH. It checks receipt inode/UUID/path and exact registry,
grants, skills and Hermes/Native Tools fixture preservation; default application
rollback/re-upgrade; incompatible schema refusal without migration; bad hashes;
modeled interruption recovery; unknown-file removal refusal; legacy retention;
uninstall/reinstall with the same identities; and a fresh CLI-only installation.
No source Cerebro imports are used. Actual MCP stdio starts through the unchanged
pre-upgrade Hermes configuration and binding after reinstall, using the installed
private interpreter/MCP SDK. An additional MCP/Native Tools compatibility run passed
48 tests. Hermes runtime itself is not started.

Use `release_assets.py prepare` twice into distinct destinations and compare archive
hashes. Verify both sealed architecture inventories and bundled tester context,
retaining exact candidate/source/expected digests in ignored `.artifacts/a5/`
receipts and the task completion report. No post-build changes to sealed context
are permitted. Local delivery results are recorded after sealing; this committed
report describes the checks and pre-sealing evidence without self-referential IDs.

## Limitations and pending acceptance

Local x86_64 execution is distinct from modeled platform/crash tests and static
ARM64 artifact verification. No aarch64 hardware/emulator, live VM/Hermes runtime
or actual private GitHub Release retrieval is claimed. The GitHub transport is
simulated because publication is not authorized. Expected digest/helper trust must
be established independently by the owner; GitHub auth alone is not signing.

There is no cross-resource atomic transaction covering public links, PATH and
application/controller/runtime selections. Partial publication requires status
inspection and explicit retry. Unknown/corrupted controller state fails closed.
Retained controller snapshots and un-inventoried legacy releases consume disk;
they are deliberately not automatically collected. Legacy Next-to-DIST-1 is a
side-by-side installation plus optional public-link migration; old bound integration
entry points remain on the old installation until explicitly reauthorized. User
shells outside bash/zsh/sh need manual PATH setup. No Graph/Native Tools/domain
behavior or Timeline completion is introduced. Owner authorization is required
before A5 integration or any Release publication/visibility change.
