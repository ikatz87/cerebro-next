# PORT-4 and PORT-5 — ACCEPTED / VERIFIED

On 2026-11-30 the owner confirmed independent Raspberry Pi acceptance with
OVERALL PASS. PORT-4 covers multi-architecture offline bundles; PORT-5 covers the
automated transfer-and-run procedure with the disposable verified PORT-3 runtime.
This records owner-supplied execution evidence, not a new agent-run Pi test.

Evidence directory:
`.artifacts/port4/pi-acceptance/0e7d07baf3af410dbc1cf88b6d92d1d9/`.
The actual records were inspected before closure:

- Local integrity PASS; SCP exit 0; SSH exit 0.
- Exact PORT-3 runtime exit 0; acceptance exit 0; remote cleanup true.
- Final overall exit 0; cleanup retry exit 0; no recorded error.
- aarch64 acceptance printed OVERALL PASS, shared application wheel true,
  incompatible platform rejected without writes, disposable cleanup PASS.
- Runtime: CPython 3.12.16 / python-build-standalone 20261124,
  SQLite 3.54.1, OpenSSL 3.5.9.

Evidence SHA-256:

| File | SHA-256 |
| --- | --- |
| `status.json` | `02cbee2308e89acb6df46c793412afd37363919f201a88bae3570b2d7d95f395` |
| `acceptance.stdout.log` | `286b297b24ad778c3d23f0b1727df3fbfab57109297023138788511198e39b4f` |
| `acceptance.stderr.log` | `f4a22173908c8b761d657eb62f047149e2ba979a544f6d8d38fcc890439c85ef` |

Accepted source: `67a5f80c53fe35bf972bf4ed7beebc7b6b67a209`.
Accepted aarch64 manifest digest:
`d5034528015020be9316af23727b059164fd63bb7c09776a397e3b00b935047f`.
Accepted x86_64 manifest digest:
`285ddcaae4e916126bf7d8d5ddf781b6c294fb626d67696a09d895e102dbb8e4`.
Automation commit: `cce0b53d98b785a74c089f1605182b0257974dc2`.

`task/port4-pi-acceptance` was consolidated into `develop` with an authorized
fast-forward from `a41c0a0` to `cce0b53`, with no history rewrite or conflicting
changes. The source task branch and previous commits were retained. No accepted
artifact was rebuilt or edited. The earlier accepted `0b97ef2` candidate and
Next selector remain preserved. DIST-1 has separate artifacts and acceptance.
