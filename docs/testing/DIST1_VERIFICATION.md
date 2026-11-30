# DIST-1 — ACCEPTED / VERIFIED

Date: 2026-11-30. Implementation, focused failure/recovery tests, both offline
architecture builds and real sealed-candidate x86_64 lifecycle acceptance passed.
The owner subsequently confirmed independent Raspberry Pi OVERALL PASS in
`.artifacts/dist1/pi-acceptance/16da64185dcb4cc5b4127f49c8953654/`.
[Reviewed acceptance and project checkpoint](DIST1_ACCEPTANCE_CHECKPOINT.md).
The local verification below is historical execution evidence; no tests were
rerun for this documentation-only closure. PORT-4/PORT-5 remain separately
[ACCEPTED / VERIFIED](PORT45_ACCEPTANCE_CHECKPOINT.md).

## History and implementation

- `cce0b53d98b785a74c089f1605182b0257974dc2`: accepted PORT-5 automation,
  consolidated from its task branch into develop by fast-forward; history retained.
- `74e198b`: owner-confirmed PORT-4/PORT-5 acceptance closure and evidence hashes.
- `05e627f376350615760bc86e52069b3508c05dac`: unified DIST-1 lifecycle,
  private runtime storage, format-4 builder integration, tests and tester context.
- `9f3cb27d30ef35417123eff97b4dc4375d06e97b`: baseline verification/testing
  context; final sealed candidate source. Implementation code equals the baseline.
- This receipt/roadmap closure is a documentation-only follow-up. Sealed candidate
  contents are unchanged and do not contain this later execution receipt.

Implementation: `scripts/dist_install.py`, `private_runtime.py`,
`dist_acceptance.py`, `next_install.py`, `multiarch_bundle.py`, the two reviewed
runtime locks and `tests/test_dist_lifecycle.py`. Application source, pyproject,
baseline dependency locks, workspace/module behavior and accepted artifacts are
unchanged. New runtime/lifecycle commands use the existing Next installer and
one architecture-independent application wheel. No subagents or independent
code/Hermes review were used; direct diff review and focused adversarial checks
were performed. No full regression, sudo, service/system package changes, push,
publication, production deployment, online bootstrap or later phase was run.

## Immutable artifact locations

Relative to `/home/ilija/codex/projects/cerebro-next`:

```text
.artifacts/dist1/candidates/ng-05e627f376350615760bc86e52069b3508c05dac/
.artifacts/dist1/candidates/ng-9f3cb27d30ef35417123eff97b4dc4375d06e97b/
```

Each has independent `linux-x86_64/` and `linux-aarch64/` bundles and a release
index. Every bundle includes its exact standalone runtime, locked dependency
wheels, installer/verifier/acceptance scripts and committed tester context.

| Candidate | Architecture | SHA-256 of SHA256SUMS |
| --- | --- | --- |
| baseline `05e627f` | x86_64 | `309c45021fd1916b1ac011608f072dd971500033032dfd563cb32c83e77987cd` |
| baseline `05e627f` | aarch64 | `16aed4d16310c9f5efae2f54d0782f7343119c28d60cc8c4b093f53e00951c39` |
| final `9f3cb27` | x86_64 | `6cb98a5267043ff66d6305a44d747242bb30167beb8c6bd2ba8efee8735d7220` |
| final `9f3cb27` | aarch64 | `fdd58492c94134b98ab632995c446c2881163506c5c6c3794f82c308d5b5c962` |

All four use the same application wheel SHA-256:
`ff879f2990cd36a0d4f5d1883f070688f59a528b4ab5e9235057319d74482b49`.
Both architecture runtimes are CPython 3.12.16 / PBS 20261124:

- x86_64 archive SHA-256:
  `7e1adaea26c959d13aa1120be1ae62a1ea1bb52adcb382679fffe9217e22adff`.
- aarch64 archive SHA-256:
  `518e24b37e356775d82d5609cd9d48e27e211381a39ae416381ba696bf76c25c`.

The accepted `0b97ef2` Next candidate/selector and accepted `67a5f80` PORT-4
artifacts are preserved. `copy_to_vm.sh --print` continues to select the accepted
Next artifact. DIST-1 candidates are separate and are not selected through it.

## Executed focused verification

- `pytest -q tests/test_dist_lifecycle.py tests/test_next_install.py tests/test_next_candidate.py tests/test_multiarch_bundle.py tests/test_port4_pi_acceptance.py`:
  **81 PASS** (23 lifecycle/recovery, 58 directly affected compatibility tests).
  One existing non-blocking anyio pytest plugin deprecation warning.
- Ruff on the five affected implementation scripts plus lifecycle tests: **PASS**.
- Diff whitespace and documentation links: **PASS**.
- Both architecture builds, hashes, locked dependency provenance inventory,
  committed tester context and delivered verifier entry points: **PASS**.
- Exact x86_64 runtime publisher attestation verified with the trusted root,
  repository, release workflow and source commit: **PASS**. Evidence:
  `.artifacts/dist1/x86_64-provenance.{json,log}`. ARM archive is the exact
  independently accepted PORT-3 runtime, reverified by SHA-256 locally.
- Actual private-runtime venv/pip/native install and unchanged runtime inventory:
  **PASS** (`.artifacts/dist1/pre-build-install.log`).
- Sealed baseline install/private launch/manager/verify/uninstall/status with
  `PATH=/nonexistent`: **PASS** (`.artifacts/dist1/baseline-install.log`).
- Full sealed baseline-to-final x86_64 lifecycle: **OVERALL PASS**, exit 0.
  Native functionality, rejected bad-hash upgrade with unchanged active release,
  successful upgrade, rollback, marked interrupted-install recovery, rollback
  retention during GC, inactive-release removal, uninstall with workspace and
  controller preservation, installed offline reinstall and disposable cleanup
  all passed. All installed commands ran with `PATH=/nonexistent`.
  Evidence: `.artifacts/dist1/lifecycle-acceptance.stdout.log`,
  `lifecycle-acceptance.stderr.log`, `lifecycle-acceptance.status.json`.
  Expected structured errors for deliberately rejected bad hashes and an
  uninstalled application appear in stderr; overall acceptance exit is 0.
- Modeled tests additionally cover changed Python patch-version identities,
  first-controller recovery, runtime corruption, failed runtime probe, failed
  activation/retry, journaled interrupted deletion, active process leases,
  escaping archive paths/links, wrong architecture and unrelated user data.

The actual delivered pair shares runtime 3.12.16; changing runtime patch versions
was tested with modeled archives, not two independently executed upstream patch
versions. The local checks did not execute on the Pi. The subsequent
owner-supplied Pi execution is reviewed in [the acceptance checkpoint](DIST1_ACCEPTANCE_CHECKPOINT.md).
No new execution was performed for closure, and no remaining acceptance blocker
is recorded within the tested scope.

## Exact independent Raspberry Pi acceptance

For a single command from the development computer, use the
[automated transfer and evidence procedure](DIST1_PI_AUTOMATION.md). It reuses the
PORT-4 transport and executes this existing sealed acceptance script with system
Python. The manual procedure below remains available.

Transfer the two new candidate directories above to a separate user-owned
location on the Pi. Enter their common parent directory; leave their directory
names intact. The old disposable PORT-3 interpreter is not needed: both bundles
include the runtime. Debian 12's `/usr/bin/python3` (3.11) starts the test only.
Then run:

```sh
DIST1_LOG_DIR=$(mktemp -d "$PWD/dist1-evidence.XXXXXXXX")
/usr/bin/python3 -I -B \
  "$PWD/ng-9f3cb27d30ef35417123eff97b4dc4375d06e97b/linux-aarch64/dist_acceptance.py" \
  --bundle "$PWD/ng-05e627f376350615760bc86e52069b3508c05dac/linux-aarch64" \
  --sha256 16aed4d16310c9f5efae2f54d0782f7343119c28d60cc8c4b093f53e00951c39 \
  --upgrade-bundle "$PWD/ng-9f3cb27d30ef35417123eff97b4dc4375d06e97b/linux-aarch64" \
  --upgrade-sha256 fdd58492c94134b98ab632995c446c2881163506c5c6c3794f82c308d5b5c962 \
  > "$DIST1_LOG_DIR/stdout.log" 2> "$DIST1_LOG_DIR/stderr.log"
DIST1_EXIT=$?
printf '%s\n' "$DIST1_EXIT" > "$DIST1_LOG_DIR/exit-status.txt"
printf 'DIST1_EXIT=%s\nEVIDENCE=%s\n' "$DIST1_EXIT" "$DIST1_LOG_DIR"
tail -n 1 "$DIST1_LOG_DIR/stdout.log"
```

Expected: `DIST1_EXIT=0` and final JSON with `status: OVERALL PASS`, `scope: DIST-1`,
`architecture: aarch64`, `cleanup: PASS`, `workspace_preserved: true`, and
`system_python_removed_from_path: true`. The script uses one disposable private
prefix, cleans only its own test root and preserves the captured evidence.
It touches no accepted installations, profiles, system packages or services.
The transferred bundle copies and evidence remain available for inspection.

For independent x86_64 execution, use the same command with both paths changed
to `linux-x86_64`, baseline digest `309c45021fd1916b1ac011608f072dd971500033032dfd563cb32c83e77987cd`
and final digest `6cb98a5267043ff66d6305a44d747242bb30167beb8c6bd2ba8efee8735d7220`.
Installation/recovery semantics and retained-controller behavior are documented
in [the lifecycle guide](DIST1_RUNTIME_LIFECYCLE.md). No additional approval or
subsequent phase is required for the requested independent disposable check.
