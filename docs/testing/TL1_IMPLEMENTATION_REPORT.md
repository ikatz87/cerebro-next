# TL-1 first-boundary implementation report

Status: **IMPLEMENTED — partial TL-1, independent functional acceptance pending**.
Implementation branch: `task/tl1-timeline`, fast-forward integrated into `develop`
with explicit owner approval. Baseline: `5546e567cf3ce0436abff35c3d759dceecf3395f`.
Implementation commit: `1503914ea502cceda9fa7d495e825a5352011b28`
(`Implement Timeline and shared contextual Contact linking`).

## Delivered components

- `cerebro/modules/timeline/`: private schema-1 SQLite storage, profile binding,
  shared workspace locking, Timeline/Branch/Event CRUD, stable UUIDs, safe
  hierarchy moves, historical date precision, recoverable lifecycle, source
  Graph outbox, protocol adapter and repair backups, bounded retrieval and CLI.
- `cerebro/modules/catalog/timeline/` and `modules/registration.py`: explicit
  trusted registration, installation through the existing authorization gate,
  canonical readers/search providers and workspace instructions.
- `cerebro/application/context.py`: reusable contextual LINK and conservative
  FIND-OR-LINK discovery, composed with existing Contacts get/search operations.
- `cerebro/application/timeline.py`, `native_tools.py` and `operations.py`:
  nine Timeline and two contextual operations, schema enums and combined-effect
  authorization. Contextual tools belong to Contacts, preserving the existing
  module/tool-group contract. The registry now contains 95 tools.
- `core/main_router.py`: explicit CLI composition; existing JSON Bridge and MCP
  expose the registered operations without transport-specific domain handlers.
- Focused integration tests, updated explicit catalog/tool censuses, architecture
  and usage documentation, roadmap and pending tester context.

Graph Core, Graph Protocol 1.0.0, external domain schemas and CRUD, installers,
distribution infrastructure, and previously sealed candidates are unchanged.

## Verification evidence

Actual local runs, with overlapping cases; do not sum these counts:

| Checks | Result |
| --- | --- |
| Timeline, contextual operations, Native schema census and Engine tests | 53 passed |
| Existing Contacts/Companies integration and protocol declarations | 41 passed |
| Complete `tests/protocol_v1/` directory within a focused combined run | 48 cases passed |
| Module inventory, CLI discovery, Graph foundation, Learning discovery, Next CLI, cross-module search | 72 passed in the broader routing run |
| Follow-up Tool Manager integration, all contextual cases and standalone Timeline identity/reconciliation | 8 passed |
| Post-integration Timeline, contextual operations and Native discovery | 19 passed |
| New real MCP stdio flow plus existing unauthorized-write baseline outside sandbox | 2 passed; new MCP case passed again after tool-group correction |
| Ruff on all changed Python files; Git whitespace checks | passed |

The broader routing run initially also failed its single Tool Manager case.
Investigation found a synthetic context tool group incompatible with module
installation, then an eager CLI import in the provider-independent Native path.
Both were corrected; the same Tool Manager case passed in the eight-case follow-up.
Catalog/tool count expectation failures were updated for the explicit new module
and operations; assertions remain exact.

MCP initialize timed out inside the sandbox for both the new test and an existing
baseline. The same cases passed outside the sandbox with approval, using only
disposable installations/workspaces. No real agent profile or VM was used.
The installed pytest dependency emits an existing AnyIO deprecation warning.
No unnecessary full application regression suite was run.

Tests cover standalone/no-date/no-branch Timelines, nested branches and paths,
rename/move identity, cycle/cross-owner rejection, retrospective/date-only events,
chronology and filters, safe deletion/restore, preserved Graph edges, concurrent
cycle attempts, read-only snapshots, authorization, workspace isolation, unsafe
paths, unavailable modules, Graph failure before/after commit, idempotent LINK
retry, missing Graph recovery without reinitialization, output budgets, explicit
truncation, direct/descendant provenance, deduplicated authorized summaries,
connected Tasks/Calendar reads, CLI/bridge dispatch, MCP discovery/execution and
write denial. Existing non-contextual Contacts semantics remain tested.

## Decisions and remaining work

The complete contract and limitations are in [TL-1 architecture](../TIMELINE_TL1.md).
Contextual CREATE/FIND-OR-CREATE and automatic field-based identity selection are
not implemented. Contacts lacks source-transaction request replay and a safely
returned identity on post-commit synchronization failures. An outer journal alone
cannot provide reliable recovery across that crash window. The next boundary
requires an optional source-atomic request/result ledger in the existing Contacts
creation operation and a protected application intent journal with reauthorization
and explicit recovery. Names must never substitute for identity or replay.

Context scan limits are explicit (100 origins, 100 edges/origin); larger contexts
need smaller selection or Graph pagination. Offset pages are current snapshots.
No source-scan cursor, persistent AI summary, scheduler or background worker exists.

No subagents were used. No independent QA/Security/Hermes review or functional
acceptance is claimed. These tests do not mark TL-1 ACCEPTED or VERIFIED.

## Delivery gate

The owner explicitly approved fast-forward integration and a fresh local Next VM
candidate. Integration into `develop` and all local delivery gates are complete.
The existing offline `.artifacts/next-wheels` wheelhouse and committed tester
context were used without changing distribution infrastructure.

- Candidate/source: `ng-3334218e83c481d2cebc761ff8a24ac8e7163a2e` /
  `3334218e83c481d2cebc761ff8a24ac8e7163a2e`.
- Location: `.artifacts/next/candidates/ng-3334218e83c481d2cebc761ff8a24ac8e7163a2e/`.
- SHA256SUMS SHA-256:
  `ea05051758421576c0ed89d18a91ab946ebfade201f30d0b8780caafeeee9269`.
- Application wheel SHA-256:
  `86881348a8ab37b30a05d0dddbd651efc479222d6d57cd9128b07025c6c64d25`.
- `next_candidate.py build`, selection with the expected digest, `verify`, and
  `./copy_to_vm.sh --print`: passed. The current Next selector names this candidate;
  predecessor bundles are retained. PORT/DIST candidates/selectors are unchanged.
- Six required root documents and all 87 bundled docs files matched the candidate
  source snapshot byte-for-byte. No sealed candidate was modified.
- Offline candidate installation and CLI workflow outside the checkout passed in
  `/tmp/cerebro-tl1-candidate-he12srsa/install`: explicit module installation,
  Timeline/Branch/date-only Event creation, Contact creation through its existing
  CLI, contextual LINK and identical retry, overview and descendant chronology.
  Installation was run outside the sandbox after its virtualized `/` ownership
  triggered the installer's existing ancestor guard; that guard was preserved.

This later documentation-only report does not alter or rebuild the sealed
candidate. Its bundled tester instructions remain the committed pre-acceptance
context. Independent functional acceptance and the remaining TL-1 creation modes
are still pending; local delivery does not mark TL-1 ACCEPTED or VERIFIED.

An offline application wheel was already built and installed into a disposable
`/tmp` target. All nine Timeline source/catalog files matched the wheel bytes;
installed CLI installation/create and Native retrieval/discovery outside the
checkout passed with 95 tools. This smoke check does not replace candidate
verification or independent acceptance. No transfer, VM installation, push or
production release is authorized by local candidate preparation.
