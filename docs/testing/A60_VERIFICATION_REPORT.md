# A6.0 consolidated pre-Alpha local verification

Current A6.0 status: **LOCAL VERIFIED — READY FOR INDEPENDENT ACCEPTANCE**.
A6.0-R1: **LOCAL VERIFIED / COMPLETED**, integrated into `develop` with explicit
owner authorization on 2026-12-02. Final regression: **2684 passed, 2 skipped
(unavailable historical B5.2 artifacts), 0 failed, 0 errors**. Independent
acceptance has not started. Preserve candidate `ng-86e406b22edcba16a551df4130c72ccaf033c21c`.

Historical baseline report. The follow-up [A6.0-R1 remediation](A60_R1_REMEDIATION.md)
records fixes, new verification and replacement candidate identities. The original
results and sealed candidates below remain unchanged.

**Historical baseline checkpoint: REJECTED — superseded by the completed R1 local checkpoint above.**

TL-2 is **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
The owner authorized fast-forward integration of `feature/tl2-durable-context`
at `2150f1b` (including implementation `ade6dc8`) into `develop` on 2026-12-01.
Consolidated candidate source: `860cf877dc274d25a1373a0e5a65a26e2de59f17`.
The subsequent evidence-only documentation commit does not change application
or installer payloads and does not alter any sealed candidate.

Full application feature freeze is recorded in WORKFLOW.md and ROADMAP.md.
Only confirmed defect, security, compatibility fixes and documentation are
permitted before Alpha. Timeline is excluded from default production modules.
Native Tools remain present; Graph Protocol 1.0.0 remains frozen.
No NG11, new features, architectural changes or GitHub Release publication.

## Sealed consolidated candidates

All candidates use identity `ng-860cf877dc274d25a1373a0e5a65a26e2de59f17` and the source above.
Paths below are relative to the canonical development repository.

| Artifact | Directory | SHA-256 of SHA256SUMS |
| --- | --- | --- |
| Next VM | `.artifacts/next/candidates/ng-860cf877dc274d25a1373a0e5a65a26e2de59f17` | `92f5248d5ff93d19ac16261d0a7cc4109f99cea2e5c31a8367429cb22c15c6d9` |
| DIST-1 Linux x86_64 | `.artifacts/dist1/candidates/ng-860cf877dc274d25a1373a0e5a65a26e2de59f17/linux-x86_64` | `687b8a88e1d361aed6f4ac0e088b9c6e8638f9d579c5953ee4d0f2d39eece26f` |
| DIST-1 Linux ARM64/aarch64 | `.artifacts/dist1/candidates/ng-860cf877dc274d25a1373a0e5a65a26e2de59f17/linux-aarch64` | `85dc80ca2a3dd9a82ca6889c26d28cae1520bb408d19993338ff795ef92f328e` |

Next wheel SHA-256: `f94af1eb2625e5d715d7bac6adff81a68179d87626ed83af345404d98b4a26ee`.
Shared DIST-1 application wheel SHA-256: `312cc5fd6ec768ecfd8bb0cb03f1d665a0a59a66241d64ca7065310d6e91238c`.
Both DIST-1 wheels are byte-identical. All three wheels contain the same 209
application files, each compared byte-for-byte with committed source; wheel
archive hashes may differ between Next and DIST-1 packaging.
All 108 required tester/documentation files per bundle match the committed
snapshot, including the six root documents and full docs tree. The report and
acceptance erratum below were written after sealing; use this repository for
final results. Bundled context remains the original committed build snapshot.

Each bundle includes complete SHA256SUMS, candidate.json, pinned requirements
and wheels; DIST-1 adds runtime/target locks and archives. The pair release.json
records both architecture identities. The existing Next selector was updated
using its expected digest; `next_candidate.py verify` and
`./copy_to_vm.sh --print` passed and selected this consolidated Next candidate.
No VM transfer occurred. All predecessors are retained.

## Offline installation commands

VM receipt workflow (owner transfers with `./copy_to_vm.sh` first):

```sh
(cd /home/ilija/profiles/ilija/cerebro_next/bundle_for_testing && ./cerebro-next-install)
cerebro-next --version
```

DIST-1: copy the matching complete architecture folder, set `bundle` to its
absolute path and `prefix` to a new private test installation. Set `digest`
to the exact platform digest in the table above. Bootstrap Python >= 3.11;
Linux 64-bit glibc >= 2.34. Installed private Python is 3.12.16/PBS 20261124.

```sh
cd "$bundle"
printf '%s  SHA256SUMS\n' "$digest" | sha256sum --check --strict
sha256sum --check --strict SHA256SUMS
./cerebro-next-install --prefix "$prefix" --sha256 "$digest" --human
"$prefix/bin/cerebro-next" --version
"$prefix/bin/cerebro-next-manage" verify-runtimes
```

## Portable archives (prepared locally, not published)

Output: `/tmp/cerebro-a60-final-assets-82_kkfes/offline-assets`.
This private output location passed artifact destination safety checks. Initial
preparation under the group-writable repository path was refused as
`Unsafe artifact destination ancestor`; no permissions were changed or bypassed.
Complete archive SHA256SUMS and release-assets.json are present in this output.
`sha256sum --check --strict SHA256SUMS` passed.

- `SHA256SUMS` SHA-256: `94e37dd7896e4380a316f2f7911c865e75530462223819c94579e917745de395`.
- `release-assets.json` SHA-256: `9e7ea18ded4374ed43ad00c7fa1ce5a77ce43c171ea6f8f0da785bc2770f9f47`.
- `cerebro-next-download.py` SHA-256: `39ea5c13d91a1b117354358488074d696733d5de46996f08f02921e83f327077`.

| Architecture | Archive | Archive SHA-256 |
| --- | --- | --- |
| x86_64 | `cerebro-next-860cf877dc274d25a1373a0e5a65a26e2de59f17-linux-x86_64.tar.gz` | `9cd605f1a062e45bb4fd95fbea2affda8d42f0b10a19b91aefce995e4a72dd80` |
| aarch64 | `cerebro-next-860cf877dc274d25a1373a0e5a65a26e2de59f17-linux-aarch64.tar.gz` | `fb732a733305be75514e7d90ffc1af1bea9dee3014f80ad5ae1f859282f28170` |

## Baselines retained for lifecycle acceptance

| Purpose | Source | Architecture | SHA-256 of SHA256SUMS |
| --- | --- | --- | --- |
| A5 upgrade/rollback | `24de832665b3c177071b6ead3e6216c123f98bb5` | x86_64 | `1c3617f0224e791619a712ade96ac619fa209670e62eb5ca8dd9f9338f89ef31` |
| A5 upgrade/rollback | `24de832665b3c177071b6ead3e6216c123f98bb5` | aarch64 | `914603c10dd8a02f4f43489615f88659439238039fdea37bb1acbd2e5aa83f9c` |
| Legacy A5 retention harness | `548d02bed5edaf6216637b92d0ff87b1717cb252` | x86_64 | `32245c032400d713369cc96e001cb07250995133200700109cecbb7b256dd5eb` |
| Legacy A5 retention harness | `548d02bed5edaf6216637b92d0ff87b1717cb252` | aarch64 | `c0d9110c48a2bd03417d54066b8674b3961f529f8e7ebbe6bfd2b373e2bbfd97` |

Resolve baseline folders as `.artifacts/dist1/candidates/ng-SOURCE/linux-ARCH`.
The A5 installed harness needs the pre-A5 baseline because it asserts legacy
non-inventoried release retention. An initial run with the inventoried A5
baseline failed that fixture precondition at check_a5_installation.py:141;
its failure is retained separately from the subsequent correctly seeded run.
No production code or assertions were changed.

## Verification harness correction and retained predecessors

The first consolidated build used `e7bd3d24277f5d9ccd2be01859cf4e84ec3a2f20`.
It is retained and superseded by the final identity above, not overwritten.
Direct private interpreter verification without `-B` created bytecode files;
management then correctly rejected that disposable installation as runtime_corrupt.
No sealed bundle was damaged. The application launcher already uses `-I -B`.
The TL-2 harness worker now also uses `-B`, and documented direct invocations
include it. No assertions were removed or weakened. The contaminated disposable
prefix is retained at `/tmp/cerebro-a60-install-dukn5iqp/private-installation`;
no referenced runtime was deleted or repaired to bypass verification.
Final checks use fresh installations and check runtime integrity after the harness.
Application/installer payloads are byte-identical across both source candidates.

## Automated evidence

The complete existing suite was executed on integrated `develop`:

```sh
.venv/bin/python -m pytest -q --junitxml=.artifacts/a6-0/regression.xml
CEREBRO_TEST_WHEEL_SOURCE="$PWD/.artifacts/next-wheels" .venv/bin/python -m pytest -q \
  tests/test_engine_lifecycle.py tests/test_packaging.py tests/test_simple_install.py \
  --junitxml=.artifacts/a6-0/offline-regression.xml
```

| Run / counting scope | PASS | FAIL | SKIPPED | BLOCKED |
| --- | ---: | ---: | ---: | ---: |
| Initial complete run | 2608 | 13 | 0 | 53 |
| Offline wheelhouse rerun (overlapping subset) | 62 | 0 | 2 | 0 |
| Source builder rerun (overlapping subset) | 2 | 0 | 0 | 0 |
| Final unique existing test cases | 2663 | 9 | 2 | 0 |

BLOCKED in the initial run denotes pytest setup ERROR, not a passing/skipped
case. The default `.artifacts/wheels` lacked locked `annotated-types==0.8.0`
and other MCP dependencies. The supported environment override uses the existing
complete offline cache. Source installation uses a fixed cache path; 27 missing
wheels were copied from the complete Next cache with hash records and without
overwriting any existing wheel, then tests/test_source_install.py was rerun.
No dependency versions, production code, assertions or tests were changed.
The rerun replaces only the same test IDs in the final unique-case accounting;
counts are not added. The raw initial errors/failures remain in their original
log/XML. Both SKIPPED cases require the absent original B5.2 release bundle.

All application and installer sources remained identical throughout verification
to TL-2 integration `2150f1b`; later changes were documentation and the installed
verification harness. The corrected harness was exercised on the final installed
Next and DIST-1 source candidate separately.

| Existing automated coverage group | PASS | FAIL | SKIPPED | BLOCKED |
| --- | ---: | ---: | ---: | ---: |
| Domain: Assets | 63 | 1 | 0 | 0 |
| Domain: Bills | 204 | 1 | 0 | 0 |
| Domain: Calendar | 45 | 1 | 0 | 0 |
| Domain: Companies | 10 | 1 | 0 | 0 |
| Domain: Contacts | 399 | 0 | 0 | 0 |
| Domain: Learning | 174 | 0 | 0 | 0 |
| Domain: Links | 48 | 1 | 0 | 0 |
| Domain: Notes | 47 | 0 | 0 | 0 |
| Domain: Projects | 98 | 0 | 0 | 0 |
| Domain: Shopping | 27 | 0 | 0 | 0 |
| Domain: Tasks | 38 | 1 | 0 | 0 |
| Graph Core, migrations, integrity and traversal | 184 | 0 | 0 | 0 |
| Graph Protocol 1.0.0 | 48 | 0 | 0 | 0 |
| Installation, distribution, upgrade/rollback/recovery | 290 | 0 | 2 | 0 |
| Native Tools and retrieval | 68 | 2 | 0 | 0 |
| Other CLI and shared compatibility | 312 | 0 | 0 | 0 |
| Persistent MCP, authorization and Hermes fixtures | 149 | 0 | 0 | 0 |
| Timeline and durable contextual operations | 38 | 0 | 0 | 0 |
| Workspace backup and restore | 19 | 0 | 0 | 0 |
| Workspace management, isolation and module lifecycle | 402 | 1 | 0 | 0 |

Exact unresolved existing test IDs:

- `tests/test_assets.py::test_install_discovery_authorization_and_repeat_initialization`.
- `tests/test_bills_cli.py::test_shared_authorization_and_workspace_selection`.
- `tests/test_calendar.py::test_discovery_install_gate_and_schema`.
- `tests/test_companies.py::test_install_authorization_schema_reinstall_and_data_preservation`.
- `tests/test_links.py::test_registration_install_schema_reinitialization_and_uninstall`.
- `tests/test_native_contacts_companies.py::test_committed_graph_pending_does_not_invite_retries[contacts-sync_contacts]`.
- `tests/test_native_contacts_companies.py::test_all_new_writes_require_grant_before_workspace_access`.
- `tests/test_tasks.py::test_discovery_install_authorization_and_fresh_schema`.
- `tests/test_workspace_registry.py::test_existing_integrations_keep_managed_destination`.

Exact skipped IDs:

- `tests/test_engine_lifecycle.py::test_original_b52_bundle_transition_rollback_and_removal[engine]`: The original B5.2 release bundle is unavailable.
- `tests/test_engine_lifecycle.py::test_original_b52_bundle_transition_rollback_and_removal[engine with spaces]`: The original B5.2 release bundle is unavailable.

Local machine-readable evidence is retained under `.artifacts/a6-0/`:
`regression.log`, `regression.xml`, `offline-regression.log`,
`offline-regression.xml`, `source-install-regression.xml`,
`regression-summary.json`, `collection.log` (2674 IDs).
Source builder rerun: .venv/bin/python -m pytest -q tests/test_source_install.py
--junitxml=.artifacts/a6-0/source-install-regression.xml.
Raw logs, fixtures, databases and installed artifacts are not committed.

## Findings and reproducible boundaries

1. **A60-D1 — MEDIUM, confirmed CLI compatibility defect, unresolved.**
   `modules install MODULE -d FIRST`, input `D\nSECOND\n`, with two empty
   private directories returns workspace_selector_conflict instead of requesting
   confirmation for SECOND. Both directories remain empty. The prompt prefix and
   JSON share a stderr line, causing legacy JSON parsing assertions to fail.
   Affected shared path: `cerebro/core/main_router.py` calls the CLI selector
   resolver for the new directory while the original Click directory remains in
   context (`cerebro/core/cli_common.py`). Both files are unchanged from pre-TL-2
   develop. Workaround: issue a new command with SECOND explicitly selected and
   confirm installation. Evidence: `consent-reproduction.json`,
   `first-failure.log` and the unresolved domain test IDs above.
2. **A60-D2 — MEDIUM, unresolved Native Tools contract/test discrepancy.**
   Contacts committed_pending_sync now includes safe `id` and `entity_ref`
   metadata; the frozen existing test expects no data. It still reports pending
   sync and redacts sensitive error text. Reproduce with
   `pytest -q tests/test_native_contacts_companies.py::test_committed_graph_pending_does_not_invite_retries`.
   This additive TL-2 behavior requires explicit compatibility adjudication;
   the existing assertion was preserved, not relaxed to produce a pass.
3. **A60-D3 — LOW, unresolved authorization inventory test coverage drift.**
   `test_all_new_writes_require_grant_before_workspace_access` fails its exact
   inventory assertion because context_contacts is missing from its fixture map.
   It fails before its denial loop; this is not evidence of an authorization
   bypass. Dedicated context denial/re-authorization tests and actual installed
   MCP read-only/partial-grant/revocation checks passed. Evidence:
   `native-failures.log`. The missing authorization case was not silently ignored.
4. **A60-D4 — MEDIUM, confirmed Contacts backup compatibility defect, unresolved.**
   Create schema 8 using installed A5; back it up offline. Upgrade to this
   candidate and explicitly migrate Contacts: schema 9, same Contact identity,
   migration backup present. Current `cerebro.workspace_recovery` rejects the valid
   pre-migration schema-8 backup with `Contacts uses an unsupported schema.`.
   `_check_contacts` in `cerebro/workspace_recovery.py` maps versions 1–7 and
   current version 9 but omits SCHEMA_V8. The original workspace remains unchanged.
   This additional installed finding is outside the existing pytest case count.
   Old A5 correctly rejects schema 9 after application rollback without changing
   its bytes. Use the retained A5 recovery interpreter to restore the verified
   schema-8 backup after rollback; the workaround does not fix current recovery.
   Evidence: `final/schema8-restore-reproduction.stderr`,
   `final/check_schema_boundary.py`, `final/schema-boundary.json`.
5. **A60-D5 — verification harness defect, corrected.** Direct private-runtime
   verification and workers require -B. See the preceding correction section.
   No production code, authorization boundary or test assertion was changed.

6. **A60-D6 — LOW, unresolved workspace integration fixture signature drift.**
   `tests/test_workspace_registry.py:300` replaces `mcp_server.serve` with a
   two-argument lambda. `_launch` now supplies `install_prefix=prefix`, which the
   actual `serve` interface supports, so the fixture raises TypeError before its
   managed-destination assertions. Reproduce with
   `pytest -q tests/test_workspace_registry.py::test_existing_integrations_keep_managed_destination`.
   This is a test-double mismatch, not evidence that CLI activation redirects an
   actual binding. Installed persistent-binding and isolation checks passed.
   The original test and its assertions remain unchanged.

No confirmed high/critical security finding is established by these results.
The required regression gate remains failed; no independent acceptance follows.

## Installed execution and artifact checks

| Local check | Result | Evidence |
| --- | --- | --- |
| Final Next offline install, CLI and actual MCP stdio; restart/replay, denial, revocation, isolation | PASS | `final/next-installed.json` |
| Final DIST-1 x86_64 installed CLI/MCP, interruption replay and post-harness runtime inventory | PASS | `final/schema-boundary.json` |
| Actual schema 8→9 migration, old-app rejection and old recovery workaround | PASS (current recovery defect reported separately) | `final/schema-boundary.json` |
| Current-version recovery of a valid schema-8 backup | FAIL | `final/schema8-restore-reproduction.stderr` |
| Installed schema-9 backup/replace-restore, Unicode and JSON/CSV export/JSON import | PASS | `installed-recovery.json` |
| DIST-1 lifecycle from A5, upgrade/rollback, recovery, GC, uninstall/reinstall without system Python on PATH | PASS | `lifecycle.stdout`, `lifecycle.exit=0`, OVERALL PASS |
| Legacy pre-A5 upgrade, public commands, receipt/grant/config/custom skill retention, installed MCP | PASS | `a5-legacy-installed.json`, exit 0 |
| Final Next selector/transfer preview, both DIST-1 manifests, 108 docs and 209 application source files per bundle, archive checksums | PASS | `final/*verify*.json`, `final/source-integrity.json`, `final/archive-integrity.json` |
| Repository Ruff, shell syntax and Git whitespace | PASS | `final/ruff.log`; bash -n copy_to_vm.sh scripts/cerebro-next-install; git diff --check |
| Final ARM64 hardware execution | BLOCKED / not run locally | x86_64 host; requires independent Pi procedure |

Lifecycle and schema-9 transfer checks initially used the superseded e7bd3d2
build; their complete application/installer payloads match the final build.
Final Next and DIST-1 installed execution was repeated against the final identity.
The separate concurrency reproduction also passed (1 case; not added to suite counts).

Initial additional harness failures are retained: wrong A5 baseline for the legacy
retention assertion (`a5-installed.stderr`), missing bytecode suppression
(`schema-boundary.stderr`), and invalid wrapper backup arguments
(`final/schema-boundary-first-attempt.stderr`). Corrected fixture setup and use of
the documented standalone installed recovery module did not weaken assertions.
A5 legacy rerun passed. Current recovery rejection of schema 8 remains a real FAIL.
The pre-Alpha package is a verification candidate with known defects, not an
accepted production or Alpha delivery.

## Independent acceptance

No independent checks were executed or claimed. The seven procedure groups in
[A60_ACCEPTANCE.md](A60_ACCEPTANCE.md) remain pending: VM CLI/workspace, actual
Hermes/model integration, independent profiles/isolation, Timeline function,
Raspberry Pi ARM64 execution, lifecycle/data recovery, and real-life production
module workflows. Local SDK stdio is actual protocol execution but not Hermes
runtime/model verification. No subagents, QA/Security/Hermes reviewers were used.
Hermes independent review is unavailable; no external review result is invented.

Timeline default inclusion requires independent acceptance and owner approval.
Application rollback cannot downgrade Contacts schema 9; old applications must
reject it. Use an explicit verified pre-migration data backup for old-schema
recovery. Source and Graph commits are separate; explicit TL-2 replay/recovery
may be required. The schema ledger has no automatic retention cleanup.

## Files changed in this checkpoint

- `WORKFLOW.md`, `ROADMAP.md`: authorized integration, full application freeze
  and final local checkpoint status.
- `REAL_TEST.txt`, `docs/testing/NEXT_TESTER_README.md`: consolidated tester context.
- `docs/README.md`, `docs/testing/TL2_IMPLEMENTATION_REPORT.md`: navigation and
  recorded integration authorization.
- `docs/testing/A60_ACCEPTANCE.md`, `docs/testing/A60_VERIFICATION_REPORT.md`:
  independent procedures, exact identities, local evidence and recovery erratum.
- `scripts/check_tl2_candidate.py`: add -B to installed worker invocation and usage.

No application implementation, default production module set, original automated
tests, Native Tools assets or Graph Protocol contracts were edited in A6.0.
The integrated TL-2 implementation remains in its original commits.

## Git outcome and remaining gates

Local branch: `develop`. Integration is a fast-forward to `2150f1b`; checkpoint
and freeze documentation commit: `e7bd3d2`; verifier correction/final candidate
source: `860cf87`. This report and the recovery procedure erratum form a subsequent
evidence-only documentation commit (retrieve its exact hash with
`git log -1 --format=%H -- docs/testing/A60_VERIFICATION_REPORT.md`).

**Push was not attempted.** WORKFLOW.md requires successful integration checks
before pushing develop. The explicitly required full regression has 9 unresolved
failures, plus the separately reproduced installed schema-8 recovery defect.
Local integration/evidence commits are retained; no force-push, history rewrite,
Release publication, production deployment or remote branch deletion occurred.

Resolve the confirmed application defects and adjudicate the preserved test
contract/fixture discrepancies, then rerun the affected checks and required
integration gate before pushing. Independent VM, actual Hermes/model, separate
agent profiles and ARM64 hardware acceptance remain owner-run gates. No
independent acceptance or Timeline default inclusion is authorized by this report.
