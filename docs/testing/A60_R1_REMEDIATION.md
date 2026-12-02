# A6.0-R1 regression remediation

Status: **IMPLEMENTED — local regression passed; independent acceptance not started.**

Baseline: `develop` at `b519952`. Work is isolated on
`fix/a60-r1-regression`; integration requires owner authorization. The full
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

Build only after the complete regression succeeds, from the clean committed task
branch using the established `--source-branch` option. Prepare and verify Next VM
and both DIST-1 architecture manifests; select only Next through its expected
SHA-256, then run `copy_to_vm.sh --print`. Do not overwrite sealed predecessors.
Exact artifact identities and checksums are recorded after sealing.

ARM64 hardware execution, VM transfer, actual Hermes/model execution and independent
acceptance are not started. No subagents or external reviewers are used. Hermes
independent review is unavailable. Integration into `develop`, production deployment
and GitHub Release publication are not authorized by this remediation.
