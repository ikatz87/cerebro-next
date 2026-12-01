# TL-2 local implementation evidence

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Branch: `feature/tl2-durable-context`, based on develop `d855b6d` after the
owner-authorized fast-forward integration of A5 `24de832665b3c177071b6ead3e6216c123f98bb5`.
TL-2 integration is not authorized. Independent VM, Hermes and ARM64 hardware
acceptance is deferred to consolidated pre-Alpha acceptance. A6 is not started.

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

Tester context is committed before building. Build a new immutable Next candidate
from this task branch using the existing offline wheelhouse, then verify and
select with its expected SHA-256. Confirm `copy_to_vm.sh --print` locally.
Use `scripts/check_tl2_candidate.py` with the installed candidate interpreter
outside the checkout. It exercises real process exits at four commit boundaries,
CLI creation/discovery/linking, independent workspaces, actual MCP stdio through
persistent writer/reader bindings, restart replay, conflicts and live revocation.
The post-build record will identify the sealed source/candidate and actual result;
these instructions alone are not evidence of installed-candidate verification.

No subagents, independent QA/Security/Hermes reviewers, real VM transfer or ARM64
hardware execution are used. No independent acceptance is claimed. Human/model
routing remains unassessed. Source/Graph databases are not atomically committed;
explicit recovery can be required. Ledger records have no automatic retention
cleanup. Old applications cannot read schema 9; rollback does not downgrade it.
Existing bounded retrieval/pagination and explicit identity selection limitations
remain. No release publication, infrastructure feature expansion, NG11 or A6 work
is included. Owner authorization is still required to integrate TL-2 into develop.
