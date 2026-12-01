# A3 local implementation evidence

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Branch: `feature/a3-persistent-mcp-bindings`, based on `develop` `4fec855` after
owner-authorized A2 integration (`ee09ab5`). The owner authorized integration of `506f18ba64b364d3699bb32457dd686f0262dbc7`
into `develop` on 2026-12-01. Integration checks: 27 binding tests passed.
Independent VM/model and Hermes acceptance is deferred to consolidated pre-Alpha
acceptance. No subagents or external reviewers were used; no independent or
Hermes acceptance is claimed. No full regression suite was requested or run.

## Scope and acceptance criteria

See [the A3 contract](../WORKSPACES_A3.md) for storage, commands, schema,
sharing, transport narrowing, restart/invalidation semantics and limitations.
The implementation adds a private versioned XDG binding store, trusted explicit
administration and generic configuration output. The managed launcher supplies
installation identity and skips legacy workspace validation only for explicit
persistent MCP/administration entry points. Legacy MCP and Native Tools keep
their existing destinations. No Graph/domain schema or Protocol changes occur.

Acceptance covers independent bindings for two workspaces using one installation;
read-only/read-write/module grants; explicit sharing; disabled modules; UUID,
owner/path/installation mismatch; CLI activation/CWD independence; aliases;
revision/revocation and restart; generic configuration/actual stdio startup;
CLI/integration compatibility and concurrent cooperating CLI/MCP writes.
Security checks also cover malformed/unsafe stores, permission escalation through
transport, cross-module Graph operations, failed publication rollback and request
serialization against concurrent revocation.

## Automated local results

- A2 integration: workspace initialization, registry and CLI: **216 passed**.
- Existing MCP SDK/stdio transport: **25 passed** outside sandbox.
- A3/MCP/Next installer focused selection: **55 passed** before adding the final
  Graph/stdio/rollback/harness cases.
- A3, Next CLI/workspace help/CLI, Native Tools, tool manager, CLI discovery and
  frozen Protocol v1 compatibility: **369 passed**, including the new live stdio,
  Graph policy and publication rollback tests.
- Installed verification harness through the real test managed launcher:
  **1 passed**. It exercises actual generic configuration, three live stdio
  processes and concurrent real CLI/MCP writes using disposable HOME/XDG/data.
- Final A3/MCP/Next installer selection after strict concrete-grant and trusted
  workspace checks: **63 passed** (including **27 A3 tests**).
- Existing Contacts import/export compatibility: **18 passed**.
- Final MCP/candidate/installer/Hermes Native Tools/Contacts skills selection:
  **99 passed** before the final concrete-grant cases, covered by the 63-test rerun.
- Ruff on all changed Python files and Git whitespace checks passed.

Selections overlap and must not be summed as unique tests.

The initial sandboxed async runs timed out/hung because asyncio thread wakeups
were blocked by the environment. They were interrupted; the same focused tests
ran successfully with approved escalation. An initial test harness assertion
mistook a paginated Notes result for a list; it was corrected to assert
`matching_count`. No production check was suppressed or test weakened.
The existing AnyIO PytestRemovedIn10Warning remains unrelated.

## Candidate verification and limits

Build from the clean committed task branch using
`next_candidate.py build --source-branch feature/a3-persistent-mcp-bindings`
and the existing offline wheelhouse. Verify the expected SHA-256, select the
candidate, and check `copy_to_vm.sh --print`. Tester context is committed before
sealing; sealed predecessors remain unchanged. Exact candidate/source/digest and
foreground GitHub push outcome are recorded in the final task report and local
`.artifacts/a3/` receipts, avoiding self-referential candidate metadata.

Install the candidate into disposable local paths. Run the installed candidate
interpreter with `-I` outside the checkout against the repository helper
`scripts/check_mcp_bindings.py --launcher /disposable/install/bin/cerebro-next`.
It imports the SDK from the installed runtime and invokes only the installed CLI;
there are no source Cerebro imports. Verify candidate documentation and import
isolation, then repeat offline install/rollback-preservation checks as applicable.
This is local installed-candidate verification, not independent VM acceptance.

Same-UID processes are trusted cooperating clients, not isolated adversaries.
Binding UUIDs/profile labels are not secrets or client authentication credentials.
Graph-wide tools conservatively require complete effective module grants.
The configuration store serializes binding requests across processes with bounded
locks. Stronger multi-user isolation, power-loss testing, actual Hermes format
compatibility (A4), A5–A6 and production deployment remain outside A3.
