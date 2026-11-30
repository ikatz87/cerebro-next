# DIST-1 — ACCEPTED / VERIFIED

The owner confirmed independent Raspberry Pi acceptance with OVERALL PASS.
The supplied evidence was reviewed for this documentation-only closure:

`.artifacts/dist1/pi-acceptance/16da64185dcb4cc5b4127f49c8953654/`.

This is owner-supplied independent execution evidence, not a new agent-run Pi
test. No application execution, rebuild or regression suite was run for closure.

## Accepted candidates and runtime

| Role | Candidate source | aarch64 SHA256SUMS SHA-256 |
| --- | --- | --- |
| Baseline | `05e627f376350615760bc86e52069b3508c05dac` | `16aed4d16310c9f5efae2f54d0782f7343119c28d60cc8c4b093f53e00951c39` |
| Final | `9f3cb27d30ef35417123eff97b4dc4375d06e97b` | `fdd58492c94134b98ab632995c446c2881163506c5c6c3794f82c308d5b5c962` |

Sealed artifacts remain under `.artifacts/dist1/candidates/ng-<source>/` with
separate x86_64 and aarch64 bundles. All architecture artifact identities and
prior local x86_64 verification are in [the verification record](DIST1_VERIFICATION.md).
This independent run accepts the aarch64 lifecycle; it does not claim a new
independent x86_64 execution.

Reviewed host record: Raspberry Pi 5 Model B Rev 1.0, Linux aarch64, glibc 2.36,
ordinary user uid 1000. System CPython 3.11.2 started acceptance. Installed
operations used the private CPython 3.12.16 / python-build-standalone 20261124
runtime, identified by archive SHA-256
`518e24b37e356775d82d5609cd9d48e27e211381a39ae416381ba696bf76c25c`.
No surviving extracted PORT-3 interpreter was required.

## Reviewed outcome

- Scope `DIST-1`; `check_only: false`; local integrity true.
- SCP exit 0; SSH exit 0; raw acceptance exit 0; overall exit 0; no recorded error.
- Final acceptance JSON: `OVERALL PASS`, architecture `aarch64`, bootstrap Python
  `3.11.2`, `system_python_removed_from_path: true`, `workspace_preserved: true`,
  and disposable cleanup `PASS`.
- Reviewed active-release progression includes baseline installation, final
  upgrade, baseline rollback, uninstallation, baseline offline reinstall and
  final uninstallation.
- Private runtime integrity verification and native dependency probe passed.
  Recovery removed the marked interrupted `ng-ffffffffffffffffffffffffffffffff`
  release. Rollback retention/GC and inactive-release removal completed.
- Application uninstall preserved the workspace and controller as designed;
  the enclosing disposable acceptance root was subsequently removed.
- Receiver cleanup true; separate cleanup exit 0 and
  `PASS remote disposable cleanup`; cleanup stderr empty.
- Receiver `runtime_exit: null` is expected: DIST-1 verifies its own bundled
  runtime inside acceptance, without a separate PORT-3 extraction/probe stage.
- stderr contains expected `bundle_integrity_failed` and `not_installed`
  negative-case errors. No Python traceback was present. These deliberately
  rejected operations are part of the passing acceptance, not unresolved defects.

Evidence SHA-256:

| File | SHA-256 |
| --- | --- |
| `status.json` | `60ad8b8ac4d65a0a2987df174d3f83ee3851bd92ee392ea9ce7f7654b0e18368` |
| `acceptance.stdout.log` | `edc49358ca6428bdfcbe834e6657fd5feb55edc76c4e250bc2be2fab30d46169` |
| `acceptance.stderr.log` | `e05b15441b4498ea3f924590d92b6e428de959c5a17dd4510dce99b10ed9661d` |
| `cleanup.stdout.log` | `1e9c450d1b0c77658949ef17996fc8d2544a85887236a6410b246c7c38042945` |
| `cleanup.stderr.log` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |

Transport archive SHA-256:
`639da990922364ba8ab84ce5406b4238f1d658a32cf500ddb652588c24381076`.

## Consolidation and project checkpoint

`task/dist1-pi-acceptance` was consolidated into `develop` by authorized
fast-forward from `6aca31b9bdcc6c982425178fa5239e53466892eb` to
`55bfd84891af5ab8120cdc3766f3307e3372b8bf`. The task branch and all original
commits were retained; no history was rewritten. The closure commit changes
only documentation and records this accepted project checkpoint.

All sealed candidates and selectors remain unchanged. In particular the
selected Next artifact is still
`ng-0b97ef2fa0f4cb574f062d78f4a91fc4ac643086`; DIST-1 acceptance does not select
another delivery or refresh sealed tester context. Pre-acceptance statements
inside sealed candidates remain part of their original committed snapshots.

DIST-1 is closed as ACCEPTED / VERIFIED, following already accepted PORT-3,
PORT-4 and PORT-5. Earlier pending Pi notes and the preparation-time `No route to
host` limitation are superseded by this successful independent run. Both actual
DIST-1 candidates use runtime 3.12.16; changes between Python patch versions
remain covered by the previously recorded modeled tests. No new runtime patch
version or independent code/Hermes review is claimed.

No remaining acceptance blocker is recorded within the tested DIST-1 scope.
Online bootstrap and subsequent implementation phases were not started or
approved by this closure. No rebuild, regression tests, subagents, remote
execution, push, publication, deployment or service changes were performed.
