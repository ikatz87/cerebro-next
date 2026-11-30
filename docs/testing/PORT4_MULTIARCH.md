# PORT-4 — Multi-architecture Bundle Builder

PORT-4 builds separate offline Linux x86_64 and Linux aarch64 bundles from the
same committed source. Target: CPython 3.12, cp312 (plus compatible abi3 wheels),
glibc >= 2.34. Debian 12 aarch64/glibc 2.36 meets this contract. musl, other OSes,
other architectures and Python minor versions are rejected before installation
writes. Inventory verification can run on either supported architecture without
trying to execute foreign native code.

## Build and provenance

Use the existing Python 3.12 development venv with the pinned setuptools build
backend (`82.0.1` in pyproject.toml). No architecture-specific application source
is maintained. Both bundles contain the exact same `cerebro_next` py3-none-any
wheel, built once from the Git snapshot with the existing Next packager.

`scripts/locks/linux-{x86_64,aarch64}.json` lock all 35 dependencies to exact
versions, canonical upstream wheel filenames, SHA-256 values and HTTPS PyPI
index/download URLs. Four dependencies have native wheels: cffi, cryptography,
pydantic-core and rpds-py. The other 31 wheels are shared. Versions equal the
existing runtime requirements; neither an application upgrade nor dependency
upgrade is part of this phase. Shellingham uses its canonical upstream
`py2.py3-none-any` filename rather than the old local renamed copy.

Run from the canonical checkout:

```sh
.venv/bin/python -I scripts/multiarch_bundle.py fetch --wheel-source .artifacts/port4/wheels
.venv/bin/python -I scripts/multiarch_bundle.py audit-provenance --wheel-source .artifacts/port4/wheels
# Commit reviewed source and tester context on develop before building.
.venv/bin/python -I scripts/multiarch_bundle.py build --wheel-source .artifacts/port4/wheels
```

`fetch` checks each exact asset URL and hash against its PyPI version index,
rejects yanked assets, downloads missing wheels, and verifies cached bytes.
`audit-provenance` repeats the index and byte checks without downloading wheels.
This is HTTPS index provenance plus hash verification; it does not claim signed
publisher attestations for dependency wheels. The reviewed Git lock is the
trust anchor for offline builds. Deliberate lock updates require inspecting
upstream metadata and verifying the new content; build never resolves newer
versions or silently rewrites locks.

`build` is offline, requires clean committed `develop`, and reuses
`next_candidate._package` and the existing offline installer. Targeted pip
resolution checks dependency closure and wheel compatibility independently of
builder CPU. It publishes both verified bundles atomically under:

```text
.artifacts/port4/releases/ng-<full-source-commit>/
  release.json
  linux-x86_64/
  linux-aarch64/
```

Each architecture has its own requirements hashes, `candidate.json` (format 3),
`target.json`, `dependency-lock.json`, sorted `SHA256SUMS`, installer, verifier,
acceptance probe and complete tester documentation. The two `wheel_sha256`
values must match. Format 3 cryptographically binds target metadata; existing
formats 1/2 remain supported. The installer checks architecture, Python and glibc
before creating installation paths. SHA256SUMS covers every payload file and
its digest must be supplied independently. Existing release directories are
never overwritten; failed builds never publish a partial release. SHA256SUMS
is deterministic for identical payload bytes. No claim of bitwise-reproducible
external upstream wheels or runtime builds is made.

No Next selector is written. Candidate `0b97ef2` stays selected, and
`./copy_to_vm.sh --print` continues to verify that accepted candidate. PORT-4
artifacts are transferred separately; do not use the Next selector to deliver
them. The existing candidate identity is retained within each architecture
bundle; use separate disposable installation prefixes for architecture tests.

## Independent Raspberry Pi acceptance

After PORT-3 disposable cleanup, the runtime does not need to remain installed.
Use [automated transfer and acceptance](PORT4_PI_AUTOMATION.md) to restore the
exact verified archive temporarily, transfer the sealed bundles, run acceptance
and capture evidence with one workstation command. The manual steps below apply
when a suitable runtime is already present.

Use a user-owned disposable location on the Pi and the already verified PORT-3
CPython 3.12.16 interpreter. No sudo, system Python changes, services, public
launcher, shell configuration changes or production profile access are needed.
The runtime is a prerequisite; PORT-4 does not install/manage that runtime.

1. Transfer the entire new `ng-<commit>` directory (both architecture
   subdirectories). Keep it separate from accepted bundles and installations.
   Record each SHA256SUMS digest from the trusted local build output/report,
   independently of the transferred files. `release.json` is a convenience
   index, not an independent trust anchor.
2. Set the three absolute paths and both trusted digests below. The interpreter
   path is the existing PORT-3 runtime's `python/bin/python3.12`.
3. Run offline (disconnect networking if desired):

```sh
PORT4_RELEASE=/absolute/disposable/path/ng-FULL_SOURCE_COMMIT
PORT4_PYTHON=/absolute/path/to/verified/port3/python/bin/python3.12
PORT4_ARM_SHA=TRUSTED_AARCH64_SHA256SUMS_DIGEST
PORT4_X86_SHA=TRUSTED_X86_64_SHA256SUMS_DIGEST

"$PORT4_PYTHON" -I -B "$PORT4_RELEASE/linux-aarch64/multiarch_bundle.py" verify \
  --bundle "$PORT4_RELEASE/linux-aarch64" --sha256 "$PORT4_ARM_SHA"
"$PORT4_PYTHON" -I -B "$PORT4_RELEASE/linux-aarch64/port4_acceptance.py" \
  --bundle "$PORT4_RELEASE/linux-aarch64" --sha256 "$PORT4_ARM_SHA" \
  --other-bundle "$PORT4_RELEASE/linux-x86_64" --other-sha256 "$PORT4_X86_SHA"
```

Expected: exit 0 and final JSON `"status": "OVERALL PASS"`,
`"architecture": "aarch64"`, `"disposable_cleanup": "PASS"`.
The probe verifies every transferred byte and dependency-lock digest; verifies
shared application-wheel identity; rejects x86_64 installation without writes;
installs entirely offline into a unique temporary prefix; runs native imports,
pydantic validation, cryptographic hashing, rpds, SQLite and TLS checks;
runs pip check and the installed CLI; uninstalls while preserving its disposable
workspace; and cleans only its own temporary directory. Capture stdout/stderr
and exit status as independent evidence. Temporary data are also cleaned on
failure; transferred bundles and the PORT-3 runtime remain available.

For an x86_64 repeat, reverse the bundle/digest arguments and use its CPython
3.12 interpreter. Independent Pi execution of the new PORT-4 bundles remains
pending until reported; PORT-3 acceptance does not substitute for it.

Production runtime lifecycle management, online bootstrap, deployment, release
publication, later portability phases and application changes are outside scope.
