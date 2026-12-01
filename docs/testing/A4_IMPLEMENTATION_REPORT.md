# A4 local implementation evidence

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Branch: `feature/a4-hermes-mcp-setup`, descending from authorized A3 integration
on develop (`be77ce3`, including `506f18ba64b364d3699bb32457dd686f0262dbc7`).
A4 integration of `024e208e94aaee6f653e4395f74f5312c7c097b5` into develop
was owner-authorized on 2026-12-01; integration check: 45 A4 tests passed. Independent VM/model and Hermes acceptance
remain deferred until consolidated pre-Alpha acceptance. No subagents, Hermes
reviewer or external reviewers were used. No full regression suite was run.

## Delivered scope

[Setup contract](../HERMES_MCP_A4.md) documents supported formats, commands,
permissions, sharing and recovery. Additive `mcp install/status/update/uninstall`
use A3's persistent binding store and managed absolute launcher. The only A3
API addition is an optional expected workspace UUID checked under its persistence
lock, preventing a changed identity from replacing the displayed plan's target.
A3 administration and generic client output remain available.

Tests cover fresh/existing Hermes YAML fixtures; two independent profiles and
workspaces; read-only/read-write and concrete module grants; explicit sharing;
repeated installation; exact-byte backups; interruption before/after replacement,
including a simulated fsync failure; stale transport recovery; external edits;
unsafe paths/files; malformed/ambiguous/unsupported formats; missing profile or
workspace; status/update/uninstall; consent/expansion and identity changes.
Unrelated MCP entries/root settings and a Native Tools fixture are preserved.
The real managed launcher/MCP SDK is exercised, independently of CLI activation.
Existing Native Tools tests additionally check the frozen integration contracts.

PyYAML 6.0.3 is pinned and hash-locked for offline parsing; both existing x86_64
and aarch64 provenance locks include the matching PyPI wheel. The native wheel
inventory expectations were updated for this added dependency. No installer
consolidation, A5/A6, Timeline/domain redesign, Graph or Native Tools changes occur.

## Executed focused checks before sealing

- `tests/test_mcp_bindings.py`: 27 passed for A3 integration; also passed after
  the optional expected-workspace check was added.
- `tests/test_hermes_mcp.py tests/test_mcp_bindings.py`: 63 passed.
- Three subsequently added targeted cases (permission expansion, duplicate active
  bindings and default-profile/custom-root/unknown-workspace selection): 3 passed.
- MCP server and Native Tools compatibility: 46 passed in the combined
  MCP/bindings/Native Tools/multiarch run.
- `tests/test_multiarch_bundle.py tests/test_hermes_mcp.py`: 56 passed before
  the four additional identity/authorization cases above.
- `tests/test_next_candidate.py`: 6 passed.
- Ruff on changed Python files and `git diff --check`: passed.

An initial multiarch run correctly failed because the fixed native-wheel inventory
omitted the new PyYAML wheel; both inventory expectations were updated and the
focused suite passed afterward. Initial new tests also exposed fixture directory
permissions inherited from umask; fixtures now explicitly use private directories.
No production security check or test was weakened. Pytest reports the existing
AnyIO `CallSpec2` deprecation warning; no application failure is attributed to it.

Additional upstream inspection identified alternate backend/managed overlay selectors.
These are now rejected before binding/configuration writes, including root/profile
dotenv references without executing or logging secrets. Targeted backend tests
passed; fresh installed-candidate verification uses the final source.
The final A4 test file contains 45 passing cases. The installed harness also
rejects process/dotenv backend selectors. An earlier local candidate passed
A3/A4 installed checks but was superseded by this backend compatibility correction.

## Installed candidate delivery

After committing tester context, build with the existing offline wheelhouse:

```sh
.venv/bin/python -I scripts/next_candidate.py build \
  --source-branch feature/a4-hermes-mcp-setup --wheel-source .artifacts/next-wheels
```

Use build JSON's `candidate` and `sha256` to select/verify the sealed candidate;
check `./copy_to_vm.sh --print`. Preserve predecessor candidates. Install into
private disposable local paths with the bundled installer and expected SHA-256.
Run outside the checkout using its installed interpreter and launcher:

```sh
/path/to/installed/venv/bin/python -I scripts/check_hermes_mcp.py \
  --launcher /disposable/install/bin/cerebro-next
```

The harness isolates HOME/XDG, uses YAML profile fixtures, executes the primary
workflow, preserves settings and Native Tools fixture bytes, exercises grants,
sharing, backup/recovery/retry, update/uninstall and actual MCP stdio startup.
No source Cerebro imports or live Hermes services are used. Source commit and
candidate identity come from sealed `candidate.json`, avoiding self-referential
metadata. Post-sealing delivery results/receipts are recorded under ignored
`.artifacts/a4/` and reported at task completion, without modifying sealed files.

## Limits and pending independent work

Upstream Hermes YAML/profile documentation/source were inspected. This establishes
format grounding, not a certified Hermes version range. No real Hermes executable,
model/provider, profile, Native Tools plugin or VM was modified or started.
Fixture-based configuration verification and actual Cerebro MCP stdio verification
are distinct from actual Hermes runtime verification, which remains deferred.
No independent acceptance is claimed. The owner authorized A4 integration into develop on 2026-12-01. A5 and A6 remain unimplemented.

There is no atomic transaction spanning grants and Hermes config. Profile-directory
locks serialize cooperating A4 processes; external editors/Hermes do not honor them.
Byte comparisons detect many conflicts, but cannot eliminate a final external-writer
race. Stop external writers for setup. Unsupported backends/formats fail closed.
Recovery intentionally retains authorized orphan grants or revoked stale entries
for inspection and explicit retry. Workspace data is never removed or repaired.
