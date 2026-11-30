# PORT-4 focused verification — VERIFIED

Date: 2026-11-30. Scope: local build and packaging verification. Independent
Raspberry Pi acceptance of these new bundles remains pending; PORT-3 is separately
ACCEPTED / VERIFIED. No later phase was started.

## Commits and implementation

- `69c9bb180f41267131831d6b45c3143053917ae9`: PORT-3 acceptance record, unified
  multi-architecture builder, provenance locks, format-3 platform metadata,
  installer compatibility gate, focused tests and independent acceptance tool.
- `67a5f80c53fe35bf972bf4ed7beebc7b6b67a209`: explicit rejection of 32-bit
  interpreters before installation writes. This is the final artifact source.
- This verification receipt and roadmap closure are documentation-only follow-up;
  they do not modify the sealed artifacts or require rebuilding their payloads.

Implementation files: `scripts/multiarch_bundle.py`, `scripts/next_candidate.py`,
`scripts/next_install.py`, `scripts/port4_acceptance.py`, both
`scripts/locks/linux-*.json`, and `tests/test_multiarch_bundle.py`.
Documentation: PORT-3 checkpoint, PORT-4 build/acceptance guide, this receipt,
ROADMAP.md, WORKFLOW.md, REAL_TEST.txt, docs/README.md and NEXT_TESTER_README.md.
Application source, pyproject.toml and baseline runtime requirements are unchanged.

## Sealed artifacts

Root relative to the canonical repository:

```text
.artifacts/port4/releases/ng-67a5f80c53fe35bf972bf4ed7beebc7b6b67a209/
```

| Architecture directory | SHA-256 of SHA256SUMS |
| --- | --- |
| `linux-x86_64` | `285ddcaae4e916126bf7d8d5ddf781b6c294fb626d67696a09d895e102dbb8e4` |
| `linux-aarch64` | `d5034528015020be9316af23727b059164fd63bb7c09776a397e3b00b935047f` |

Shared wheel: `cerebro_next-0.4.28-py3-none-any.whl`.
SHA-256: `ff879f2990cd36a0d4f5d1883f070688f59a528b4ab5e9235057319d74482b49`.
Each bundle contains 35 dependency wheels plus that application wheel.
Each has its own platform metadata, dependency lock, hash-pinned requirements,
complete integrity inventory and committed tester context. No post-seal edits.

## Executed checks and evidence

- `.venv/bin/python -m pytest -q tests/test_multiarch_bundle.py tests/test_next_candidate.py tests/test_next_install.py`:
  **36 passed**. One non-blocking existing anyio pytest plugin deprecation warning.
- Ruff on all four affected scripts and the new test file: **PASS**.
- `git diff --check`: **PASS**.
- PyPI index provenance and byte verification: **39 unique upstream wheels PASS**
  (31 shared, four native wheels per architecture). Evidence:
  `.artifacts/port4-fetch.json`, `.artifacts/port4-provenance-audit.json`.
- Offline builds for both targets: **PASS**, including targeted pip dependency
  resolution, locked hashes and application-wheel/source comparison. Evidence:
  `.artifacts/port4/build-67a5f80.{json,log}`.
- Rebuild from the same commit into a separate immutable artifact root:
  **identical SHA256SUMS digests for both architectures** and identical shared
  application wheel. Evidence: `.artifacts/port4/rebuild-67a5f80.{json,log}`;
  comparison artifacts remain under `.artifacts/port4/reproducibility/`.
- Both delivered verifier entry points: **PASS**, including use without `-B`;
  no bytecode cache or other writes contaminated the sealed bundles.
- Delivered x86_64 acceptance probe: **OVERALL PASS**. Actual offline installation,
  native runtime functionality, pip check, installed CLI, pre-write rejection of
  aarch64 on x86_64, uninstallation and disposable cleanup all passed. Host:
  CPython 3.12.3, SQLite 3.45.1, OpenSSL 3.0.13. This is local x86_64 evidence,
  not a new Pi or VM runtime claim. Log:
  `.artifacts/port4/acceptance-67a5f80.log`.
- Actual attempted rebuild into the existing initial `69c9bb1` destination:
  rejected with `never overwrite`; that guard is unchanged in `67a5f80`.
  All original and final sealed artifacts still verify.
- `./copy_to_vm.sh --print`: **PASS**, still selecting
  `ng-0b97ef2fa0f4cb574f062d78f4a91fc4ac643086` with manifest digest
  `e29bd2f817245bf791ae40ac47378c35fe7ff5c8d42725f25d9231d0bed470cf`.
  Accepted candidate and selector were preserved.

No full regression suite, subagents, remote transfer, independent reviewer,
Hermes review, push, publication, deployment, sudo or service changes were run.
Review was a focused direct diff review plus the automated/adversarial checks
above. No confirmed blocking findings remain in this implementation scope.
Dependency provenance is authenticated PyPI HTTPS metadata plus reviewed hashes;
no signed publisher attestation is claimed for these wheels.

## Exact independent Pi acceptance

Transfer the entire final artifact root above, including both architecture
subdirectories, to a separate user-owned disposable location on the Pi.
Enter that transferred `ng-67a5f80c53fe35bf972bf4ed7beebc7b6b67a209` directory.
Set `PORT4_PYTHON` to the absolute existing PORT-3 CPython 3.12.16 executable
(`python/bin/python3.12` inside that runtime), then run:

```sh
"$PORT4_PYTHON" -I -B linux-aarch64/port4_acceptance.py \
  --bundle "$PWD/linux-aarch64" \
  --sha256 d5034528015020be9316af23727b059164fd63bb7c09776a397e3b00b935047f \
  --other-bundle "$PWD/linux-x86_64" \
  --other-sha256 285ddcaae4e916126bf7d8d5ddf781b6c294fb626d67696a09d895e102dbb8e4
```

Expected: exit 0 and final JSON containing `"status": "OVERALL PASS"`,
`"architecture": "aarch64"`, `"disposable_cleanup": "PASS"`. Preserve stdout,
stderr and exit status as independent evidence. This verifies both transferred
inventories, application-wheel identity, target rejection, installation and
native functionality offline, uninstallation and cleanup without touching
production profiles or public launcher configuration. Full procedure and limits:
[PORT-4 acceptance guide](PORT4_MULTIARCH.md).

There is no remaining local build blocker. Independent Pi acceptance is pending.
The existing verified PORT-3 runtime must be available on the Pi; PORT-4 does not
implement online bootstrap or production runtime lifecycle management. No further
phase, remote operation or production deployment is authorized by this closure.
