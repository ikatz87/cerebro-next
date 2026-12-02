# A6.0-R1 regression remediation

Status: **LOCAL VERIFIED / COMPLETED** (owner-authorized local checkpoint).
A6.0: **LOCAL VERIFIED — READY FOR INDEPENDENT ACCEPTANCE**.
Independent acceptance has not started; this is not independent acceptance.

Baseline: `develop` at `b519952`. On 2026-12-02 the owner explicitly authorized
fast-forward integration of `fix/a60-r1-regression`, including `86e406b` and
`8771472`, into `develop`. Integration completed at `8771472` before the
subsequent documentation-only closure commit. The full
application feature freeze remains in force. No Native Tools asset, public
operation schema, Graph contract, module default, database migration or MCP
authorization implementation is changed.

## Classifications and evidence

| Finding | Classification | Root cause and resolution |
| --- | --- | --- |
| A60-D4: valid Contacts schema-8 backup rejected | Compatibility regression; confirmed application defect | `workspace_recovery._check_contacts` enumerated versions 1–7 and current 9, omitting the existing `contacts.SCHEMA_V8`. Add version 8 to the exact-schema validation map. Structural, foreign-key, ownership, original-path, profile and archive checks remain mandatory. Recovery neither migrates nor downgrades databases. |
| A60-D1: interactive directory selection, six domain tests | Compatibility regression; confirmed application defect | `main_router.install_module` passed the newly selected directory back through the CLI argument collector while the original `-d` remained in Click context. The conflict exception also shared the prompt's stderr line. Resolve the explicit replacement through the existing workspace selector, after validating initial CLI selectors; terminate the prompt line. Selection still requires separate registration consent. |
| A60-D2: Contacts pending-sync result | Obsolete test expectation | The integrated frozen [TL-2 contract](../TIMELINE_TL2.md#source-transaction-and-graph-recovery) explicitly states that Contacts create exposes its safe committed identity on pending Graph sync. The baseline already includes both this behavior and `test_pending_sync_identity_is_published_for_existing_contacts_create`. Replace the contradictory no-data assertion with exact safe keys, canonical reference and equality to the single persisted record. Keep pending status, privacy and no-duplicate assertions. No runtime behavior or Native Tools assets change. |
| A60-D3: write-authorization inventory | Test infrastructure defect | The fixture's exact inventory omitted the existing `cerebro_context_contacts` write operation, so it failed before checking denial. Add its arguments, retaining exact inventory equality, the workspace-access failure sentinel, authorization-stage checks and no-files assertions. Dedicated contextual partial-grant/replay/revocation tests remain intact. |
| A60-D6: remaining MCP mock | Test infrastructure defect | The two-argument mock rejected the supported keyword-only `install_prefix` supplied by `next_install._launch`. Match the real signature and additionally assert both forwarded prefixes. Preserve all managed-destination assertions across changing CWD and active workspace. |
| Two historical B5.2 skips | Unavailable historical dependency | The original immutable release bundle is absent from `dist/` and `dist/history/`. The test intentionally skips rather than substituting a different release. See the coverage boundary below. |

The nine original pytest failures reproduce before edits: **9 failed, 66 passed**
in `.artifacts/a6-0-r1/baseline.xml` and `baseline.log`. A60-D4 was a separate
installed finding, outside those nine. Original A6.0 evidence is preserved in
[A60_VERIFICATION_REPORT.md](A60_VERIFICATION_REPORT.md).

## Verification and recovery evidence

Complete regression command (existing offline dependency cache, no network):

```sh
CEREBRO_TEST_WHEEL_SOURCE="$PWD/.artifacts/next-wheels" .venv/bin/python -m pytest -q \
  --junitxml=.artifacts/a6-0-r1/regression.xml
.venv/bin/python -m ruff check
bash -n copy_to_vm.sh scripts/cerebro-next-install
git diff --check
```

The complete automated suite finished with **2684 passed, 0 failed, 0 errors,
2 skipped** (2686 collected cases), in **1516.42 seconds**. Only the two B5.2
parameterizations below were skipped. JUnit: `.artifacts/a6-0-r1/regression.xml`;
full output: `regression.log`; exact accounting: `regression-summary.json`.
No overlapping reruns are added to this total. One external AnyIO pytest-plugin
`PytestRemovedIn10Warning` remains; no dependency versions were changed.

| Run | Passed | Failed | Errors | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Before edits, affected baseline | 66 | 9 | 0 | 0 |
| After edits, affected selections | 116 | 0 | 0 | 0 |
| Complete regression | 2684 | 0 | 0 | 2 |

Repository Ruff, shell syntax, Python parsing, local documentation link targets
and Git whitespace checks passed. All nine original failure IDs are matched to
passing results in `affected-summary.json`.

Affected selections run first after changes: **116 passed**, no failures/errors
or skips (`.artifacts/a6-0-r1/affected.xml`, `affected.log`). This includes all nine
failed cases, complete recovery/registry/Native Contacts/Companies selections,
TL-2 creation and contextual operations. Twelve new cases cover directory consent
at three argument levels and schema-8 recovery/invalid schema rejection.

The schema-8 regression fixture checks exact v8 schema validity, Unicode,
byte-preserving backup/restore, retention of the replaced workspace, unchanged
profile and Contact identities, unchanged Graph relationship, explicit migration
to 9, migration backup and SQLite integrity/foreign keys. A mislabeled v9 database
and a future version remain rejected without modifying source data.

`scripts/check_contacts_recovery_candidate.py` exercises installed
executables outside the source checkout, using a trusted real A5 DIST-1 baseline.
It is a local verification harness, not an independent review or acceptance.
It creates schema 8 through A5, includes Unicode/notes/Trash and a Graph edge,
backs up with A5, upgrades explicitly to schema 9, and checks that A5 rejects
schema 9 without writes. The new recovery implementation must restore the old
backup byte-for-byte, retain the replaced v9 workspace, leave the backup unchanged,
support A5 again, and preserve records/edge identity through another explicit
upgrade. It also checks current-version backup of schema 8 and private runtime
integrity. Use `-I -B` for direct private interpreter execution.

Running that harness against the original A6.0 installed candidate reproduces
the exact unsupported-schema failure at restore, after the actual A5 fixture,
migration and old-app rejection checks pass:
`.artifacts/a6-0-r1/schema8-baseline-corrected.log`. The initial harness run
(`schema8-baseline.log`) instead stopped at an incorrect byte-identity assumption
for SQLite's online migration backup. SQLite can change database header counters
during that copy. The corrected verifier compares every schema object and every
table's rows plus integrity/foreign keys for migration backups; workspace
backup/restore still requires byte identity. Neither runtime validation nor an
existing assertion was relaxed to hide an application failure.

Before building, the working-tree recovery API was also tested against a valid
backup produced by the actual installed A5 candidate
`ng-24de832665b3c177071b6ead3e6216c123f98bb5`. Result: **PASS**;
`.artifacts/a6-0-r1/source-schema8.json` and the retained reproduction script
`check_source_schema8.py` record the fixture and checks. This checks all historical
schema/data, SQLite integrity, byte-preserving restore, retention of the displaced
workspace, stable Graph relationship, A5 reading the restored data and current
recovery backing up schema 8 without source writes. It is source verification;
the installed R1 candidate is checked separately after building.

Application compatibility boundary: recovery accepting schema 8 does not make
the old application support schema 9. Application rollback cannot downgrade
data. Only an explicit verified pre-migration backup restore returns schema 8;
replacement preserves the displaced workspace. Current application operations
may explicitly migrate to 9 with the existing migration backup mechanism.

## Installed local verification results

All checks below ran on the new sealed candidate with disposable local data;
no independent acceptance was started.

| Check | Result | Local evidence under `.artifacts/a6-0-r1/` |
| --- | --- | --- |
| New Next offline install and directory selection; no input rejects without writes, explicit Y installs only the replacement directory | PASS | `next-installed.json` |
| Installed Next CLI and actual MCP stdio, durable replay after process exits, restart/conflict/revocation/partial-grant checks, workspace isolation | PASS | `next-installed.json` |
| Actual A5 schema-8 backup restored through new installed DIST-1 recovery; Unicode, Trash, Graph identity, exact bytes and retained replacement | PASS | `schema-installed.json` |
| Explicit schema 8→9 migration with complete migration-backup schema/data validation; old A5 rejection without writes; explicit restore supports A5 again; re-upgrade retains rows/edge | PASS | `schema-installed.json` |
| Private runtime inventory after schema/recovery checks | PASS | `schema-installed.json` |
| DIST-1 x86_64 install/upgrade/rollback, interruption recovery, cleanup, uninstall/reinstall and data retention, without system Python on PATH | OVERALL PASS | `lifecycle-installed.json`, `lifecycle-installed.stderr` |
| Both archive checksums and extracted complete manifests; all three source/documentation inventories | PASS | `archive-integrity.json`, `archive-checksums.log`, `source-integrity.json` |
| New Next expected-digest selection and local transfer preview | PASS | `next-select.json`, `next-verify.json`, `copy-preview.txt` |

Representative installed fixture's backup SHA-256:
`031c624e5b911162f0a79c6564281520d5b27404645b121180dd29d5652cb869`.
Schema-8 Contacts database SHA-256:
`817079df9ef4d225322fbec2ad03c7dc41deb43591726229a109680a264ad49c`.
These identify this disposable verification fixture, not a user backup or a
published artifact. The verifier deletes its temporary test installation/data
on completion; reproduction uses the pinned A5 baseline and committed harness.

## Historical B5.2 coverage boundary

The unchanged parametrized test is
`tests/test_engine_lifecycle.py::test_original_b52_bundle_transition_rollback_and_removal`
for `engine` and `engine with spaces`. It requires
`cerebro-0.4.12-b5.2-bundle-20261122-01` with application wheel SHA-256
`758887f4282f253039f7e644feaf9ea5343772e8fc827aea07a1cdc3d63596c5`.
No replacement artifact is fabricated and neither skip nor hash assertion is removed.

| Recovery guarantee | Available equivalent coverage | Remaining boundary |
| --- | --- | --- |
| Upgrade/downgrade with two isolated profile snapshots | `test_fresh_repeated_upgrade_and_downgrade_preserve_two_profiles` | Does not execute the original 0.4.12 installer. |
| Original legacy tree and unknown-file preservation | `test_historical_release_upgrade_preserves_uninventoried_engine_files`, built from committed `c09bee581fe9d775c4c4d52e7a06f98e77dcc721` | Actual committed 0.1.0 layout is covered, not byte-identical B5.2 packaging. |
| Interrupted upgrade, rollback target integrity and concurrent installer recovery | `test_interrupted_upgrade`, `test_parallel_installers_fail_fast_and_release_crashed_lock`, `test_rollback_rejects_incomplete_target_and_preserves_selection` | The B5.2-specific `legacy_prepare` SIGKILL scenario remains unexecuted without that artifact. |
| Original workspace backup/restore, identities and retained displaced data | `test_restore_complete_workspace_at_isolated_original_path`, new schema-8 test and actual A5 installed recovery harness | The original B5.2 bundled auxiliary wrapper's exact bytes/behavior remain unavailable. |
| Current private-runtime upgrade/rollback/recovery/uninstall and data preservation | `tests/test_dist_lifecycle.py`, installed DIST-1 lifecycle harness | No claim of historical B5.2 shell-entry-point or inode compatibility. |

Equivalent recovery guarantees have substantial current and committed historical
coverage. Exact B5.2 artifact compatibility does **not** have a complete substitute;
the two explicit skips must remain visible until the authenticated original bundle
becomes available. No historical dependency download or release publication is needed
for this remediation.

## Delivery and remaining limits

After the successful complete regression, reviewed changes were committed as
`86e406b22edcba16a551df4130c72ccaf033c21c` on `fix/a60-r1-regression`. All three
candidates have identity `ng-86e406b22edcba16a551df4130c72ccaf033c21c`. Build commands:

```sh
.venv/bin/python -I -B scripts/next_candidate.py build \
  --source-branch fix/a60-r1-regression --wheel-source "$PWD/.artifacts/next-wheels"
.venv/bin/python -I -B scripts/multiarch_bundle.py build \
  --source-branch fix/a60-r1-regression --wheel-source .artifacts/port4/wheels \
  --runtime-source .artifacts/dist1/runtimes
```

| Artifact | Directory relative to the repository | SHA-256 of SHA256SUMS |
| --- | --- | --- |
| Next VM | `.artifacts/next/candidates/ng-86e406b22edcba16a551df4130c72ccaf033c21c` | `48c0244f398097ffa7e02cf08c7cff03debab551aa1aec37fb07fb0e22baf07f` |
| DIST-1 Linux x86_64 | `.artifacts/dist1/candidates/ng-86e406b22edcba16a551df4130c72ccaf033c21c/linux-x86_64` | `a0c8676c7e4809b93a6165394eaba6a38d4ea80f3e802de61e5a60495b53b7d7` |
| DIST-1 Linux ARM64/aarch64 | `.artifacts/dist1/candidates/ng-86e406b22edcba16a551df4130c72ccaf033c21c/linux-aarch64` | `8f285f7a214b431c9309f7cd0865d6ef61158a141c9a2e60000cf034ed714ffb` |

All three application wheels are byte-identical, SHA-256
`b574e0387a526c5a42f4920cde2184f92863c40f08b868f646a54eb41ae554fe`.
Each bundle's 209 application files and 110 required documentation/tester files
match the committed snapshot byte-for-byte (`source-integrity.json`). Complete
SHA256SUMS verify 161 files for Next and 174 for each DIST-1 architecture.
Both DIST-1 platform/runtime/dependency locks and manifests passed verification.
Next was selected with its expected digest; `next_candidate.py verify` and
`copy_to_vm.sh --print` passed and select this exact R1 candidate. No transfer
occurred. Every predecessor is retained. Full candidate records are in
`next-build.json` and `dist-build.json`; both DIST-1 targets are bound by their
pair `release.json`.

Portable archives are prepared locally at
`/tmp/cerebro-a60-r1-assets-wimv171b/offline-assets`; nothing was published.
The archive SHA256SUMS check passed. Each archive was safely extracted into a
new disposable directory and its complete bundle manifest was
rechecked by the local verifier (`archive-integrity.json`); no ARM64 execution
is implied.

| Architecture | Archive | Archive SHA-256 |
| --- | --- | --- |
| x86_64 | `cerebro-next-86e406b22edcba16a551df4130c72ccaf033c21c-linux-x86_64.tar.gz` | `391df5350115a747443bfab4d523da94a7ad8d67ecf31437b51667ffb03f573f` |
| aarch64 | `cerebro-next-86e406b22edcba16a551df4130c72ccaf033c21c-linux-aarch64.tar.gz` | `d9eded602caf6368120407b21467ebe39a24c538c70ecd7b509d790bad13ce0b` |

Archive `SHA256SUMS` SHA-256: `a2af36b30b7ca6749c7ca1362640b029770a13adfc65405a5b5080db9247dd8e`.
`release-assets.json` SHA-256: `7408936083a1b6d19bc262c52d9beb19e3575e886be7276e9ffde62bc428d6ba`.
The latter descriptor and pinned download helper are included in the archive
output. `delivery-summary.json` records all paths/digests.

This section is post-build evidence. Sealed tester context remains the committed
source snapshot and is never refreshed in place. An evidence-only documentation
commit does not change the candidate source or application/installer payload.


ARM64 hardware execution, VM transfer, actual Hermes/model execution and independent
acceptance are not started. No subagents or external reviewers are used. Hermes
independent review is unavailable. Production deployment
and GitHub Release publication remain outside this remediation. Integration into
`develop` was separately authorized by the owner on 2026-12-02.

## Changed files and review boundary

- Application: `cerebro/workspace_recovery.py`, `cerebro/core/main_router.py`.
- Regression tests: `tests/test_workspace_recovery.py`,
  `tests/test_workspace_registry.py`, `tests/test_native_contacts_companies.py`.
- Installed verifier: `scripts/check_contacts_recovery_candidate.py`.
- Tester/status/navigation documentation: `REAL_TEST.txt`, `ROADMAP.md`,
  `docs/README.md`, `docs/testing/NEXT_TESTER_README.md`,
  `docs/testing/WORKSPACE_RECOVERY.md`, `docs/testing/A60_ACCEPTANCE.md`,
  `docs/testing/A60_VERIFICATION_REPORT.md`, this report.

The primary agent implemented and reviewed the diff and executed these local
checks. No subagents, QA/Security/Hermes reviewers or independent acceptance
were invoked. Local review/test success is not an independent ACCEPTED/VERIFIED
checkpoint. No confirmed application defect remains from the reported A6.0
failures; the exact B5.2 artifact checks and external execution boundaries
remain explicitly unavailable/deferred as described above.

## Owner-authorized integration and local closure — 2026-12-02

The owner authorized integration and the status labels above after reviewing
R1's local evidence. `develop` was fast-forwarded from `b519952` to
`8771472df091f3cb6391a1021a951934564b14eb`, preserving implementation commit
`86e406b22edcba16a551df4130c72ccaf033c21c` and the full Git history.
Subsequent changes in this closure are documentation only. Application code,
installation code and regression tests remain identical to the verified source.

Final full regression remains **2684 passed, 2 skipped, 0 failed, 0 errors**.
Both skipped parameterizations require unavailable original historical B5.2
artifacts; their exact coverage boundary remains documented above. These are
retained results from the full 1516.42-second R1 run, not a newly executed suite.
The integration checks verify the original JUnit totals and unchanged application,
installer and test trees, rather than repeating the same full regression.

Candidate selection, source identity and artifact integrity are rechecked under
`.artifacts/a6-0-r1-integration/`. The selected candidate remains
`ng-86e406b22edcba16a551df4130c72ccaf033c21c`, sourced from implementation commit
`86e406b22edcba16a551df4130c72ccaf033c21c`. Later evidence and closure commits
are not new candidate sources. Both DIST-1 artifacts, portable archives and the
Next selector are preserved; no unchanged artifact is rebuilt or refreshed.
Current repository tester/status documentation supersedes bundled pre-integration
context without editing any sealed artifact.

Integration verification passed: Next selection and local transfer preview match
the exact candidate/source/digest above; all three checksum manifests and both
DIST-1 platform/runtime/dependency locks pass. The 209 application files and 110
bundled tester/documentation files still match source commit `86e406b` in every
bundle. Both portable archives were checksum-checked, extracted safely and their
complete bundle manifests revalidated. The original local evidence SHA256SUMS
also passes; `verification.json` records the retained JUnit totals and confirms
that application, installer and tests are unchanged. Closure content/link and
Git whitespace checks pass. No application tests or unchanged builds are rerun
for this documentation-only closure.


The full application feature freeze remains in force. Independent acceptance,
actual VM/Hermes/model and ARM64 hardware checks have not started. No main push,
production deployment or GitHub Release publication is authorized or performed.
NG11 requirements are recorded for later owner review in
[ROADMAP.md](../../ROADMAP.md#ng11-requirements-for-later-owner-review); no NG11
branding, command or integration rename is implemented.

Closure commits and the foreground `develop` push are reported in the task's
final response. No subagents or independent reviewers are used.
