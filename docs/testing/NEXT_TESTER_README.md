# TASKS-001 — internal 1.0.0a5

Pair with `REAL_TEST.txt`. Hermes Coder reviews and runs VM checks against
the exact reviewed snapshot, including unstaged and new files. Record source
fingerprints and results privately. Use isolated HOME, XDG, registry and
Recovery state. No real data, installation, access changes or agent activation.

1. Replay `docs/user-guide/README.sr.md` (Rokovi za zadatke) in a fresh
   synthetic workspace. Compare `tasks` command help, `workspace migrate --help`,
   `cerebro skill`, `cerebro tasks skill` and the catalog with `docs/tasks/CLI.md`.
   Existing editable skills can predate the package. Review authorized
   application schemas and read-only denials separately from transport tests.
2. Use `tests/test_tasks.py` for precision, review and linked Timeline records.
   Check that only explicit zones add JSON `overdue` and that human review
   skips an unresolved UTC fallback. Check for no scheduled reminders.
3. Use `tests/test_tasks_workspace_migration.py` and `docs/WORKSPACES_A2.md`
   with genuine synthetic schema 1 storage. Compare pre-change archive digest,
   rows, Graph and outbox. Distinguish source rollback, Tasks 2 / Graph 1
   resume and failed Recovery publication. Verify pending protection before
   any resume. Preserve all evidence and stop on drift or shared blockers.

## Earlier UX011 Contacts migration and v2 continuation — internal 1.0.0a5

Use this section with the UX011 checklist in `REAL_TEST.txt`. Earlier trial
instructions are historical. This handoff records progress and scope.
It grants no additional access or approval.

**Current position.** Source implementation and focused synthetic checks
are available. Hermes reported 3 passes in `green019-result.json` for the
refusal route, 57 in `green020-result.json` for the real narrow preview and
readability suite, and 4 in `control021-result.json` for the two plans at
36 and 160 columns. Earlier focused runs cover protected conversion,
preservation, no-op, denial, races, rollback and pending publication.
Keep results tied to their reviewed snapshots. Final review, guide replay,
delivery and installed acceptance are outstanding. No real v2 data was
converted. V2-FULL001 T1–T6 have not started.

### Roles and isolation

Ilija owns product decisions, relationship semantics and final local
approval. Hermes Coder maintains the plan, reviews changes, runs all VM
checks, records evidence and independently verifies effects. Codex edits
the approved files and later builds the authorized package on the host.
Codex does not execute tests or install Cerebro. The existing v2 assistant
performs business tasks only after the migration and preservation gates.
Keep its model, active instructions, profile, bindings and grants unchanged.

Compare the complete unstaged inventory, file modes and SHA-256 values,
including new files, against `feature/bts-schema-core` at
`c42f9d05bbd219a00ef74b8bcd60d6fa12a22fd0`. Keep private evidence in
`review-tests/runs/1.0.0a5-c42f9d05/UX011/`. Use the existing dependency-only
Python 3.12 runner and isolated source snapshots. Verify effective HOME,
XDG, registry, Recovery and temporary paths in the private
`~/.cerebro-ux011` lab. Use fresh, separate fixtures. Do not install the
source into the runner or copy real workspaces into it.

### Source checks still required before delivery

1. Screen fixtures, helper calls and child processes before selection.
   Normal public initialization may prepare all built-ins only in new
   synthetic workspaces. For historical tests use actual `SCHEMA_V9`
   storage with synthetic records. Changing a version marker is only a
   negative metadata probe. Preserve failed fixtures and exact diagnostics.
2. Review `tests/test_contacts_workspace_migration.py` and affected
   regressions. Recheck independent command inventories. The root command
   set stays fixed and only `migrate` joins `workspace`. Check help, skills,
   discoverability, ordinary and detailed output, JSON precedence and
   no-color wrapping. Verify all-built-in init, individual built-in refusal
   even with consent, and no Contacts conversion through init or enable.
   Include typed vocabulary, history, revision, Graph, user link, bindings,
   owner decisions and Recovery controls. A transport-scope test is not a
   live MCP trial. Separate prior failures using equivalent clean evidence.
3. Replay the [Serbian walkthrough](../user-guide/WORKSPACE_MIGRATION.sr.md)
   on a disposable historical fixture. Substitute actual fixture IDs and
   preview fields. Compare the unmapped source fingerprint with the mapped
   plan's `source_fingerprint`, then compare its effect fingerprint with the
   displayed plan. Verify the all-safe case still requires the complete
   proposal with empty arrays. Use only the existing synthetic terminal
   boundary for simulated approval. Record it as fixture evidence.
4. Verify the original schema 9 Recovery generation and archive digest
   before writes. Compare reopened profile, full rows, UIDs, timestamps,
   memberships, native IDs, exact orientation, unknown event dates, explicit
   Graph IDs and references, audit, request ledger and pending outbox.
   Verify source rollback separately from a committed conversion awaiting
   publication. Preserve `source_committed` evidence. Never replay the
   write, deliver pending effects, restore or clear the catalog to obtain
   a pass. Recheck actual readiness and the unchanged schema 10 result.
5. Review the [technical contract](../WORKSPACES_A2.md#migration-requirements),
   all named docs, packaged skills and links. Check Ruff, whitespace and
   exact public examples. Report exact selections, failures and gaps to
   the same thread. Stop before staging for review of the whole change.

### Separate delivery and real-workspace gates

1. After source approval, stage only reviewed files and stop for independent
   index, blob, mode and diff checks. Verify the separate commit, parent
   and contents, then the ordinary same-branch push and exact live SHA.
2. A fresh build session uses that verified commit and the existing offline
   wheels and runtime from the c42f9d05 candidate. Produce a previously
   absent internal Linux x86_64 BTS candidate. Preserve the old candidate
   and selectors. Verify integrity before transfer. Hermes independently
   verifies the transferred package and expected digest against the source.
3. Before removal verify all replacement inputs and preservation of existing
   workspaces and backups. Only Hermes may replace the sole VM application
   under `~/.cerebro/app` and its four aliases under `~/.local/bin`. Follow
   app-only uninstall, independent `installed=[]` verification and one
   existing installation script with the verified digest. Check the sole
   result. No parallel version, PATH change or data deletion.
4. Match the approved `cerebro-testing-v2` root, UUID and unchanged native
   backup against the private record. Keep real data, identifiers and
   mappings out of source and shared logs. On the verified application
   use the read-only owner preview in that same workspace. Present only
   the outstanding decisions privately to Ilija. Stop for their meaning
   and direction. Review the bound proposal and leave the genuine local
   confirmation to the owner. No automated answer, substitute terminal
   or assumed approval is permitted.
5. Independently compare the retained data, identities, access, Recovery
   receipts and readiness after reopening. If publication is uncertain,
   stop writes and inspect native status with the owner. Only after these
   checks continue the existing V2-FULL001 plan in the same profile.
   Give the assistant the business tasks without CLI recipes or seed
   replay. Report unrelated defects separately. Keep source, Git, package,
   installation, migration, T1–T6 results and owner acceptance distinct.

## Earlier UX010 Timeline source and internal BTS handoff — 1.0.0a5

At the UX010 handoff the following checks were pending. They belonged to
the UX010 source and package review only.

1. Compare all unstaged paths, modes and raw SHA-256 values, including
   untracked files, against `feature/bts-schema-core` at
   `9e819899f87acc4f01e1ef3f1c7325a159c69ce2`. S1 adds only
   `descendants=False` to the direct call in
   `test_context_links_all_kinds_idempotency_and_provenance`.
2. Keep source, logs and reports in the new VM project run
   `review-tests/runs/1.0.0a5-9e819899/UX010/`. Check absence and safe
   ancestors before creating `/home/ilija/.cerebro-ux010` privately (0700,
   umask 077) for synthetic HOME, XDG, registry, Recovery, workspaces and
   pytest basetemp only. Verify effective paths. Keep other profiles,
   installed workspaces and permissions untouched. Only fresh empty fixtures
   may initialize schemas through normal application entry points.
3. Screen fixtures and subprocesses before collection. Use the existing
   source interpreter, closed stdin and a fresh private basetemp. Review
   `tests/test_timeline_ux010.py`, `tests/test_timeline.py`, affected
   `tests/test_context_operations.py` cases, Timeline authorization and
   discovery, decision, Contacts table and Calendar display regressions.
   Record exact selections, failures, unavailable checks and prior evidence
   separately. Do not repeat all TL-AS001 or unchanged Assets tests.
4. Compare default, explicit, direct and Event scopes including empty pages.
   Follow actual operation descriptors in order. Compare concatenated event,
   edge and branch IDs with full reads, including Branch subtrees, normalized
   filters, newest-first previews, long UTF-8 values and zero-row previews.
   Check context offsets independently of repeated history. Confirm future
   bounds, reversed ranges, whole UTC days, exact instants and future write
   rejection. Check 100 and 101 selected sources, edge caps, unknown totals,
   unavailable peers and propagation of unrelated errors.
5. Exercise noninteractive subtree movement, clearing and reassignment.
   Check revisions, inactive ancestors, cycles, wrong kinds, foreign roots,
   mixed invalid edits, old and new paths, content, identity and Graph edges.
   Use isolated synthetic grants for denied effects and live revocation.
   In-process MCP calls with an inert receipt cover source behavior only.
   Confirm sensitive CLI decisions, fresh-process reads, outbox recovery,
   Graph integrity and individual Trash/restore with the original ID.
6. Execute the Serbian walkthrough in `docs/user-guide/TIMELINE.sr.md` on
   fresh fixtures. Check skills, help, schemas, namesakes, local timezones,
   UTC fallback, date-only precision, no-color narrow and wide output,
   details and machine JSON. Run Ruff, link and whitespace checks including
   new files. Return specific deltas to the same thread and retain failures.
7. Stop for independent source approval before staging and verify the
   reviewed index separately before commit. Check the parent, contents and
   exact remote branch SHA after ordinary push. Only then may a fresh build
   session produce the internal offline Linux x86_64 BTS package. Hermes
   independently checks the transferred payload under `review-tests/artifacts/`
   against the reviewed source and inputs. Stop before installation.

## Earlier UX009 source and internal BTS handoff — 1.0.0a5

Only this section and the UX009 checklist in `REAL_TEST.txt` apply. All
checks are pending. Ilija owns decisions. Hermes owns independent review,
all testing on the VM, evidence and package checks. No installation,
activation of skills, real workspace access, data upgrade or repair.

## Source boundary and evidence

Match every unstaged file, including new files, to the host SHA-256
inventory on `feature/bts-schema-core`, base
`494919d853f4baa6eec50f87f9e2d0f7b7724025`. Keep reviewed source and reports
in a fresh VM project folder under `review-tests/runs/1.0.0a5-494919d8/UX009/`.
Recheck that `/home/ilija/.cerebro-ux009` is absent and ancestors are safe.
Create it privately (0700, umask 077) for synthetic HOME, XDG, registry,
Recovery, workspaces and pytest scratch only. Never change pre-existing
permissions. Verify effective paths. Use the existing source interpreter and
dependencies. Keep stdin closed except when explicitly testing input.

Freeze exact test IDs after screening fixtures and subprocesses **before
collection**. Inspect `tests/test_contacts_relations*.py`, affected Contacts,
transfer, search, help, discovery, skill, MCP and Recovery regressions.
Use fresh basetemp and normal initialization of empty synthetic workspaces.
Omit incompatible installation and foreign-path fixtures. Record those
omissions and all failures, harness mistakes and unavailable checks.
Include changed-file Ruff and documentation checks. Return corrections to
the same implementation thread and retest the affected paths.

Proposed source calls after screening and freezing the selected test IDs
on the VM. Use the existing interpreter, an isolated environment and a
fresh absent basetemp under the private lab root for each invocation.
The CLI and guide files reuse the in-process helpers from `test_next_cli`.
The binding test uses an inert synthetic receipt and in-process MCP calls.

```sh
"$UX009_PYTHON" -m pytest -q --basetemp "$UX009_BASETEMP" \
  tests/test_contacts_relations.py tests/test_contacts_relations_cli.py \
  tests/test_contacts_relations_application.py tests/test_contacts_relations_recovery.py \
  tests/test_contacts_relations_guides.py tests/test_contacts_transfer.py </dev/null
"$UX009_PYTHON" -m ruff check "${reviewed_python_paths[@]}"
```

For regression selection, inspect the affected tests in `test_contacts.py`,
`test_contacts_pkm.py`, `test_contacts_new_features.py`,
`test_contacts_safe_delete.py`, `test_native_contacts_companies.py` and
`test_workspace_help.py`. Include the applicable schema and editable-guide
tests in `test_capabilities_schema.py`, contact listing in `test_next_cli.py`,
legacy operation shapes and the Native discovery census. Use only screened
source fixtures, without an installation or external profiles.

The CT-01 skill validator and `contract.json` pin the historical directory
registry (145 tools, 67 reads). UX009 adds three reads and nine writes to
MCP only and updates descriptions. Record the actual registry fingerprint
and review against `docs/skills/cerebro-agent/references/tool-inventory.md`.
The historical equality gate is expected to report drift. It cannot
certify UX009. Return the evidence for review before updating the pin.

## Functional checks

- Confirm exactly 20 defaults, two independent workspaces and persistence
  across reopen and repeated initialization. Reject unknown types before
  registration without contact, vocabulary, history or outbox changes.
  Register an original type, use it, rename, alias and retire it in use.
- Check normalized aliases, reverse writes, duplicate requests, self-links,
  collisions and ambiguous partner/student inputs. Use a higher-ID parent
  and check both directions. Check candidate-role search and spouses
  included once in romantic partner results.
- Preserve a colleague role across friendship to romantic partnership to
  marriage. Reject conflicting additions in both directions. Check rollback
  on injected failure, stale expected IDs, replay, end, known and unknown
  event dates and recorded timestamps. Ordinary reads omit ended intervals.
  Keep active rules while a proposal conflicts. Explicitly resolve and
  preview again. Reject stale activation after a state or revision change.
- Compare domain, CLI, bulk operations, import and application/MCP source
  routes. Verify atomic rejected imports, ID and direction round trips,
  incompatible definitions, disabled Contacts, wrong workspace, minimum
  grants, revocation and denial without disclosure or effects. Source
  checks cannot establish installed MCP behavior.
- For CSV and JSON, inspect `symmetric:ID`, `forward:ID` and `inverse:ID`
  selectors. A missing or incompatible ID must fail even when it matches
  a destination alias. Transfer covers current roles between exported
  contacts. Definitions, dates and history are outside the portable format.
- Verify confirmed synthetic Recovery generations contain records,
  vocabulary, history and rules together. Check restart integrity without
  historical restore. Use a **synthetic** pre-v10 database as a negative
  control. Confirm refusal without changes. No real upgrade is in scope.
  Typed operations require Contacts v10 and return
  `contacts_preparation_required` on older storage. An initialized workspace
  can reject earlier with `workspace_initialization_incomplete`. The separate
  legacy compatibility path still stops at v9. It never seeds or converts
  those free-text links into intervals.
- Check help and schema discovery without writes or relationship disclosure,
  exact root commands, narrow human and JSON output and the unchanged
  ID/Name/Surname list. Follow the manual at
  `docs/user-guide/CONTACT_RELATIONS.sr.md` (relative to the repository or
  bundle root)
  with actual returned IDs and revision. Inspect `cerebro skill` and the
  fresh Contacts seed. In a separate controlled trial, observe a clear
  transition without a repeated question and ambiguous intent without a
  write. Report observations separately from enforced behavior.

## Subsequent gates

Only after green source review and exact fingerprints, stop for a separate
index check after staging. Verify committed content and parent, ordinary
same-branch push and remote SHA. A fresh host session builds the internal
offline Linux x86_64 BTS package from the verified commit. Independently
check the transferred package under a new `review-tests/artifacts/` directory.
Compare manifest, digests, wheel contents, guides and tester context with
reviewed source. Preserve previous candidates. Stop before installation.

# Earlier UX008 source and internal BTS handoff — 1.0.0a5

Only this section and the UX008 checklist in `REAL_TEST.txt` apply. All checks
are pending. Ilija owns decisions. Hermes plans and records independent VM
evidence. Stop on drift or unexpected effects. Do not install, replace or
remove Cerebro, touch personal data, activate guidance or use an existing
profile. Keep evidence outside the source and sealed candidate.

## Source boundary

Compare the host inventory, including untracked files, and each SHA-256 digest
against the unstaged changes on `feature/bts-schema-core` from
`655c44811c567b739769af622b477f819e6c742c`. Review the complete diff.
Use the VM project directory and existing interpreter and dependencies.
Create a **new** private `/home/ilija/.cerebro-ux008` (0700, umask 077).
Keep synthetic HOME, XDG directories, registry, temporary files, pytest
scratch space, workspaces and Recovery there. Check effective paths first.
Use fresh empty workspaces and normal `init` only. For init, use that exact
directory as CWD with the reviewed source on PYTHONPATH and no selector.
For other calls from the source project, use an explicit selection, for example

```sh
python -c 'import sys; from cerebro.next_cli import main; main(None, sys.argv[1:])' -d "$LAB_WORKSPACE" capabilities --module contacts --schema --json
```

Review fixtures before choosing tests. Start with
`tests/test_capabilities_schema.py`, the discovery and grant cases in
`tests/test_dynamic_module_cli.py`, public discovery in
`tests/test_cli_discoverability.py`, public and alias guide coverage in
`tests/test_companies.py::test_cli_help_and_workspace_skill`, help in `tests/test_workspace_help.py`
and skill parity in `tests/test_next_cli.py`. Inspect
`tests/test_contacts_skill.py` and the MCP discovery, binding and denial
checks for impact. Use only cases compatible with this boundary. Some older
fixtures install modules directly, alter schemas or install a runtime. Keep
those out of this trial. Check the equivalent behavior on normally initialized
fixtures and identify omissions. Include Ruff on the changed Python files.

## CLI evidence

- Capture actual human and JSON output for `skill`, `graph skill`, applicable
  module skills and help. Compare fresh seeds with the package resources.
  Contacts uses `skillInit.md`. Check that discovery never reads customized
  instructions or changes them. Confirm root inventory and default, module
  and `--details` output remain compatible, including existing JSON shapes.
- Compare `cerebro capabilities --module MODULE --schema --json` with public
  parsers, command help and representative real calls. Check nested commands,
  positional order, aliases, required and optional flags, types, choices,
  ranges, JSON support, conditional inputs, request schemas and exact readers.
  Include Organizations and its stable owner key, Calendar's independent clock,
  a disabled module, missing skill, unavailable dependency, unknown module,
  both workspace selectors, selection conflicts and a second isolated workspace.
  Check option errors. Discovery describes registration and availability.
  Full database health, record validation and approvals remain execution checks.
- Verify built-in discovery opens no domain database or operation. Compare
  workspace, registry and Recovery inventories, modes and hashes before/after.
  Dynamic discovery may inspect protected definition metadata. Verify no row,
  page, receipt or handler invocation. Vary live rights including no read,
  disabled definitions and revoked access. Check for denied commands, hints,
  private values or hidden IDs in all outputs. Verify the local command schema
  is denied in transport scope and MCP's existing tool list, schemas, effects
  and grants remain unchanged.
- For identical discovery questions on the base and edited source, use separate
  fresh fixtures with the same synthetic setup. Record exact command sequences,
  call counts and UTF-8 stdout/stderr byte totals per route. Compare obtaining
  Contacts update flags and exact readback, Notes body options and full read,
  and a nested operation. Include a known-ID case needing no discovery.
  Count necessary help calls, separate data reads and writes, and report
  size trade-offs. Do not infer speed from call counts or bytes.

## Agent observations

Separately run the scenario in `docs/user-guide/REQUEST_COMPLETION.sr.md`
with the reviewed guidance in session context. Record observable behavior,
without private reasoning. Check one private user lookup, no automatic setup,
the numbered plan and corresponding reply, a final-only checklist and a
brief simple lookup. Check both IDs and reciprocal colleague type, unrelated
links preserved, exact note content and no inferred residence or extra records.
Keep the business email pending while independent work finishes. A missing
value satisfies only an absence lookup. Supply the address, check only that
field changes, and repeat the entire request without duplicates. Include
namesakes, a changed target, lost reply, missing history, denied or disabled
step, cancellation and an independent permitted step. Check follow-up linkage
only where case records already exist. Keep Learning drafts inert. Separate
CLI evidence from model behavior. Record failed, skipped and unavailable
checks and return mismatches for fixes in the same thread.

## Later handoff

Stop before staging until Hermes review and tests succeed. Require individual
Git approvals, an index review pause, content and parent checks and remote
SHA confirmation on the same branch. In a fresh session use only the agreed
offline `scripts/multiarch_bundle.py` internal BTS Linux x86_64 procedure.
Retain all previous candidates. Hermes transfers to a new
`review-tests/artifacts/` directory, checks the manifest, locked inputs,
commit and wheel, compares packaged resources and tester context against the
reviewed source and verifies the independently hashed `SHA256SUMS` with
`verify --internal-bts --bundle <bundle> --sha256 <digest>`. Stop before
installation. No Next selector, DIST-1, publication or production action.

## Earlier UX007 source review and candidate handoff — 1.0.0a5

Start with `REAL_TEST.txt`. All UX007 results are pending independent Hermes
verification. The earlier installation instructions below are outside this
review. Do not install, replace or remove Cerebro or access an active profile.

Hermes runs source checks from the VM project directory with existing
dependencies. Keep the entire synthetic HOME, XDG paths, registry, temporary
files, Recovery and workspaces under `/home/ilija/.cerebro-ux007` (0700).
Use private fresh directories and a restrictive umask. Check the effective
paths and interpreter before running commands. Stop on conflicting state
or accidental selection of an existing workspace. Use only new databases
created through normal initialization. Never import personal data.

Review the test bodies before selecting cases. Start with
`tests/test_workspace_user.py`, the UX007 checks in
`tests/test_workspace_cli.py` and `tests/test_workspace_initialization.py`,
and the global and derived inventories in `tests/test_workspace_help.py`.
Keep legacy schema, installation, restore and unrelated scenarios out of
this trial. Check changed Python files with Ruff. For manual checks, use
the source entry point from the project directory with an explicit workspace
selector, for example

```sh
python -c 'import sys; from cerebro.next_cli import main; main(None, sys.argv[1:])' -d "$LAB_WORKSPACE" user --details --json
```

For `init`, use the exact empty synthetic directory as the working directory
with the reviewed source on PYTHONPATH and no selector. Repeat from a new
process. Follow `docs/user-guide/USER.sr.md` with synthetic
data. Use a real private terminal for setup. Verify that only the exact
personal `yes` commits a reviewed choice. Try Enter, EOF, a pipe, a stale
selection and a denied module. Confirm no automatic link, duplicate contact,
write on read, disclosure of hidden fields or change in the other workspace.
Check that a relationship grants nothing and the CLI starts no agent session.

Stop for Hermes source review before staging. Later, verify the reviewed Git
revision and transferred `ng-<full-commit>` candidate independently under
`review-tests/artifacts/` against the expected SHA-256, manifest, tester
context and selection from `scripts/next_candidate.py`. Record evidence
outside the sealed candidate. No installation is part of UX007.

## Earlier internal BTS clean-install candidate — 1.0.0a5

Start with `REAL_TEST.txt` at the repository or bundle root. It contains the
current checklist and pending verification status. In the repository, this
guide is `docs/testing/NEXT_TESTER_README.md`. The builder also places it at
the bundle root as `TESTER_README.md`.

A5.1 covers source only. No bundle or installed result is available from this
step. Ilija approves the full source commit, package preparation and VM trial
separately. Hermes performs all testing and handles the approved VM delivery.
The following steps are for later phases only.

## Prepare the candidate after build approval

Use the clean `feature/bts-schema-core` branch at the exact approved commit.
Replace `REVIEWED_FULL_COMMIT_SHA` with its full 40-character SHA. Supply the
existing local wheels and private runtime matching the x86_64 locks. Stop
on missing inputs or an existing output for this commit.

```sh
python3.12 -I scripts/multiarch_bundle.py build --internal-bts \
  --expected-source-commit REVIEWED_FULL_COMMIT_SHA \
  --wheel-source /path/to/locked-wheelhouse --runtime-source /path/to/locked-runtime
```

## Verify the delivered package

Use the unpacked `linux-x86_64` directory from the approved delivery on
Linux x86_64 with glibc 2.34 or newer. Obtain Ilija's expected SHA-256 of
`SHA256SUMS` through a trusted channel independent of the bundle. Substitute
those 64 lowercase hex digits for `OCEKIVANI_SHA256` in both commands below.
Use Python 3.12 and the verifier from the independently reviewed source to
authenticate the complete delivery, including `cerebro-install`, before
running any bundled code. A script cannot establish its own trust.

```sh
python3.12 -I /path/to/reviewed-source/scripts/multiarch_bundle.py verify --internal-bts \
  --bundle /putanja/do/linux-x86_64 --sha256 OCEKIVANI_SHA256
```

Compare the verified source commit to Ilija's approved full SHA. Require
format 4, `feature/bts-schema-core` in the verified `source.json`, Linux
x86_64 and exactly `1.0.0a5` in the manifest, installation pin and wheel
metadata. Stop on any missing approval, identity mismatch or failed check.

## Install once on a clean target

Confirm the target has no existing Cerebro installation. If one exists,
stop and preserve it and its data. No upgrade or parallel version is in
scope. With VM approval, replace the absolute path and digest in this
template and run once as the ordinary installing user from any directory.

```sh
/putanja/do/linux-x86_64/cerebro-install --sha256 OCEKIVANI_SHA256 --human
```

The script resolves its own directory and checks the digest of `SHA256SUMS`
before loading the private runtime or controller. It checks payload integrity
before installation. If the short commands are unavailable on PATH, system
launcher publication via `sudo` needs separate administrator approval. Stop
on missing approval, conflict or failure. Preserve diagnostics and any
private installation left by failed activation. Do not retry as root.

Expect `cerebro --version` to report `1.0.0a5` and
`cerebro-manage status --human` to report `Application installed.`
Record both results before any workspace operation.

## Initialize a separately approved workspace

Run `cerebro init` in the chosen private, disposable workspace. Check the
absolute path and confirm with `Y` only if its contents may enter Recovery.
Expect a workspace identity and built-in modules. User-module protection
requires a separate manual `cerebro definitions prepare-recovery` confirmation.
Keep automatic backup enabled for ordinary writes after enrollment. Grant
rights and confirm activation separately. Follow `REAL_TEST.txt` for the
coexistence example, restore limits and pending checks.

## Other delivery procedures

Git installation and legacy Next delivery are separate workflows. Neither
is a step or fallback for this trial.

Historical procedures and results remain in the original documents at commit
`0dfe1aa303690070611d88040b6982c922b6c738` (`REAL_TEST.txt` and
`docs/testing/NEXT_TESTER_README.md`).
