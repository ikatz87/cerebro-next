# TL-2 local implementation evidence

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Branch: `feature/tl2-durable-context`, based on develop `d855b6d` after the
owner-authorized fast-forward integration of A5 `24de832665b3c177071b6ead3e6216c123f98bb5`.
The owner authorized integration into develop on 2026-12-01 at `2150f1b`. Independent VM, Hermes and ARM64 hardware
acceptance is deferred to consolidated pre-Alpha acceptance. A6.0 consolidated verification is authorized; independent acceptance remains deferred.

## Delivered boundary

[The contract](../TIMELINE_TL2.md) defines contextual CREATE/FIND-OR-CREATE,
explicit candidate selection and recovery. The existing dispatcher delegates to
Contacts' source-owned ledger and existing Graph operations. Contacts schema 9
reserves intent fingerprints before execution; Contact/result/outbox commit
in one source transaction. Graph commits independently. Explicit identical replay
reads the original domain result before discovery, reauthorizes, synchronizes and
links idempotently. No uncertain write is repeated automatically.

The small shared SQL helper operates on a domain-owned transaction and creates no
new service or storage boundary. Its protected ledger resides in Contacts storage;
a second application journal would add no recovery guarantee to this boundary.
No other domain is expanded. Timeline storage, hierarchy/events, IDs, public CLI,
Graph identities and relationships are preserved. Graph Protocol 1.0.0 and Hermes
Native Tools assets remain frozen. Timeline stays outside default production modules.

Incomplete/uncertain results use error envelopes with request/identity/recovery
metadata; MCP marks them as errors. Conflict mapping, CLI `name` dispatch, mode
requirements and next-action guidance are corrected. Existing fuzzy Contacts
query behavior is explicitly described, not replaced by identity inference.
Compact retrieval already retained relationship source/type/direction/provenance;
regression checks confirm it. No model-specific workaround or independent model
behavior/acceptance finding is asserted.

## Executed focused checks

Runs overlap; do not sum counts:

- A5 integration: `test_a5_installation.py test_release_assets.py`: **28 passed**.
- Contacts existing CRUD/PKM/lifecycle, Timeline, context and full Graph Protocol
  directory combined: **242 passed, 1 failed**. The sole failure was a new test
  using unregistered `CONTAINS`; corrected to registered `PART_OF` and passed in
  follow-up contextual runs. No production defect was hidden or test weakened.
- Context creation/linking, Timeline, actual MCP stdio and unauthorized baseline,
  full `tests/protocol_v1/`: **85 passed** before the final added CLI/disabled cases.
- Expanded context/Timeline and the two actual MCP stdio cases: **40 passed**.
- Native Engine/schema/error-contract checks: **34 passed**.
- Context creation plus persistent binding tests: **44 passed, 1 deselected**
  (the existing concurrent generic CLI case was outside this focused selection).
- Changed Python files: Ruff and Git whitespace checks passed.

Coverage includes replay/conflicts (including discovery-only requests), duplicate
policy, concurrent replays, no name identity inference, ambiguous selection,
source transaction rollback, lost source response, post-commit synchronization
identity, failures before/after Graph commit, disabled/unavailable modules,
authorization/recovery reauthorization, independent workspaces, Contacts v8
migration/backups, stable Contact/Graph identity, Trash preservation, error-text
redaction, literal versus fuzzy discovery, CLI field controls, compact provenance
and actual MCP restart replay. Native implementation and mapping defects found
while adding tests were fixed and rerun. The installed AnyIO pytest plugin emits
its pre-existing pytest deprecation warning. No unnecessary full suite was run.

## Candidate gate and independent limitations

Tester context was committed before the build; no sealed artifact was modified.

- Source/implementation commit: `ade6dc8467a4094ba98c721a710015daf7a19253`.
- Candidate: `ng-ade6dc8467a4094ba98c721a710015daf7a19253`.
- Path: `.artifacts/next/candidates/ng-ade6dc8467a4094ba98c721a710015daf7a19253/`.
- SHA256SUMS SHA-256:
  `899c2a0813f0ee85121e46f3e29b475e5671a06bf6bb719a91873cd877a9fdfa`.
- Application wheel SHA-256:
  `f94af1eb2625e5d715d7bac6adff81a68179d87626ed83af345404d98b4a26ee`.
- Offline build with `.artifacts/next-wheels`, selection with the expected digest,
  `next_candidate.py verify` and `copy_to_vm.sh --print`: **passed**. Prior
  candidates remain available. DIST-1/PORT selectors/artifacts are unchanged.
- Required six root documents plus the docs tree: **107 files** matched the
  committed source byte-for-byte. **11 application/Timeline wheel files** matched.
- Offline installation outside the checkout:
  `/tmp/cerebro-tl2-candidate-t8eph5q3/install`: **passed**.
- Installed interpreter invocation of `scripts/check_tl2_candidate.py`: **passed**.
  Four real process exits exercised source rollback, committed source/lost response,
  and interruption before/after Graph relationship commit. Explicit identical
  replays preserved entities/edges and exact Contact counts; conflicts rejected.
  Installed CLI CREATE/FIND-OR-CREATE/discovery/LINK and compact Timeline retrieval
  passed. Independent initialized workspaces remained isolated.
- Actual installed MCP stdio through persistent bindings: **passed**, including
  creation, process restart replay, request conflicts, live revocation, read-only
  denial and partial-module-grant denial from an unrelated current directory.
  The existing A3 Graph-wide authorization policy remains unchanged.
- Final dispatcher/schema reuse follow-up: **29 contextual cases passed**.

The first installed harness attempts exposed two harness assumptions: MCP
administration does not accept `--json`, and a partial Contacts/Timeline binding
cannot authorize this Graph-wide tool when other modules are active. The checker
was corrected to use the existing contracts, explicitly grant all current modules
in disposable fixtures and verify partial-grant denial separately. No authorization
boundary or production code was changed. The final full installed harness passed.
The post-build checker/docs commit changes verification and records evidence only;
application/installer payloads remain identical to the sealed source. Bundled
pre-build tester context is intentionally preserved.

No subagents, independent QA/Security/Hermes reviewers, real VM transfer or ARM64
hardware execution are used. No independent acceptance is claimed. Human/model
routing remains unassessed. Source/Graph databases are not atomically committed;
explicit recovery can be required. Ledger records have no automatic retention
cleanup. Old applications cannot read schema 9; rollback does not downgrade it.
Existing bounded retrieval/pagination and explicit identity selection limitations
remain. No release publication, infrastructure feature expansion, NG11 or A6 work
is included. TL-2 was integrated into develop with owner authorization; see A60_ACCEPTANCE.md.
