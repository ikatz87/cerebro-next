# DIST-1 baseline candidate for independent upgrade acceptance

The first sealed DIST-1 source candidate is
`ng-05e627f376350615760bc86e52069b3508c05dac` under
`.artifacts/dist1/candidates/`.

| Architecture | SHA-256 of SHA256SUMS |
| --- | --- |
| x86_64 | `309c45021fd1916b1ac011608f072dd971500033032dfd563cb32c83e77987cd` |
| aarch64 | `16aed4d16310c9f5efae2f54d0782f7343119c28d60cc8c4b093f53e00951c39` |

Both bundles include their verified CPython 3.12.16 / PBS 20261124 archives.
The baseline is intentionally retained as a separate source identity so the
independent acceptance can exercise installation, upgrade to the final candidate,
rollback, uninstall and recovery. It does not replace an accepted artifact or
selector. The final candidate uses a later source commit with updated testing
context; application code and the shared application wheel remain unchanged.

Executed local baseline checks: both offline architecture builds and inventory
verification passed. Real x86_64 standalone runtime extraction, venv/pip offline
installation, native import probe, installed application launch, management
status/integrity verification, uninstall and post-uninstall management passed.
Installed commands were run with `PATH=/nonexistent`, proving they do not resolve
system Python. The runtime inventory remained unchanged after pip/venv work.
Disposable local roots were removed. Evidence:
`.artifacts/dist1/baseline-build.{json,log}`,
`.artifacts/dist1/baseline-install.log`, and
`.artifacts/dist1/pre-build-install.log`.

81 focused tests passed (23 lifecycle/recovery tests plus 58 directly affected
installer, packaging, candidate and transport tests); focused Ruff/diff checks
passed. Tests for changing Python patch versions use modeled runtime archives.
The shipped baseline/final pair both use the verified 3.12.16 runtime and test
real application-release upgrade/rollback and shared-runtime reuse. Independent
Pi acceptance was pending when this baseline record was prepared.
The subsequent owner-confirmed OVERALL PASS closes DIST-1 as ACCEPTED / VERIFIED;
see [the reviewed checkpoint](DIST1_ACCEPTANCE_CHECKPOINT.md).

Follow [the lifecycle guide](DIST1_RUNTIME_LIFECYCLE.md). On the Pi, use its system
Python 3.11 only to start the independent disposable acceptance script; the
script installs its own private runtime and all installed operations use it.
