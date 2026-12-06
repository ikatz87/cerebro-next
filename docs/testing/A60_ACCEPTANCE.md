# A6.0 consolidated pre-Alpha independent acceptance

A6.0: **LOCAL VERIFIED — READY FOR INDEPENDENT ACCEPTANCE**.
Procedure status: **PREPARED — NOT EXECUTED INDEPENDENTLY**. Local regression and installed
harness execution do not constitute independent acceptance. Use disposable data,
separate user profiles and explicit canonical paths. Do not fault-inject into real
data. Stop clients before backup, schema migration or installation changes.

Record for every procedure: operator, date, OS/architecture/glibc, source commit,
candidate ID, trusted SHA256SUMS digest, installed launcher path, commands/stdout/
stderr/exit codes, expected versus observed results, and PASS/FAIL/SKIPPED/BLOCKED.
Record actual Hermes version/model/provider separately without secrets. Never
include personal databases, tokens or credentials in Git. Owner confirmation and
explicit scope are required before recording independent acceptance.

## Artifact selection and install

The source repository's [R1 report](A60_R1_REMEDIATION.md) supplies the current
verified candidate `ng-86e406b22edcba16a551df4130c72ccaf033c21c`, sealed paths
and digests. Preserve this candidate; local closure does not require a rebuild.
All three artifacts must identify the same source commit.
The Next VM selector is separate from DIST-1. On the development host:

```sh
python3 -I scripts/next_candidate.py verify
./copy_to_vm.sh --print
# Owner-run transfer:
./copy_to_vm.sh
```

On the VM use the receipt-verified entry point:

```sh
(cd /home/ilija/profiles/ilija/cerebro_next/bundle_for_testing && ./cerebro-next-install)
cerebro-next --version
```

For either DIST-1 architecture, set `bundle` to the transferred absolute platform
directory and `digest` to its independently recorded expected SHA256SUMS digest.
Use a separate private test prefix; do not replace the accepted installation.

```sh
cd "$bundle"
printf '%s  SHA256SUMS\n' "$digest" | sha256sum --check --strict
sha256sum --check --strict SHA256SUMS
./cerebro-next-install --prefix "$prefix" --sha256 "$digest" --human
"$prefix/bin/cerebro-next" --version
"$prefix/bin/cerebro-next-manage" status --human
"$prefix/bin/cerebro-next-manage" verify-runtimes
```

Expected: matching source/runtime/platform identities, successful offline install,
no implicit workspace or MCP setup. Never run x86_64 on ARM64 or vice versa.

## 1. VM CLI and workspaces

Set `cli` to the absolute installed launcher. From an unrelated current directory:

```sh
"$cli" workspace create Personal --yes
"$cli" workspace create Office --yes
"$cli" workspace list --json
"$cli" workspace activate Personal
"$cli" notes create --title 'Personal marker' --content 'A6 acceptance' --json
"$cli" -w Office notes list --json
"$cli" -w Personal modules list --json
"$cli" --help
```

Expected: distinct canonical roots/UUIDs, marker absent from Office, all production
modules initialized and available, Timeline absent until explicitly installed.
Check explicit `-w`, `-d`, activation and invalid/conflicting selection behavior
using [A1](../WORKSPACES_A1.md) and [A2](../WORKSPACES_A2.md). Disable/re-enable a
disposable Notes module through `modules --help`; unavailable operations must fail
closed and re-enable must preserve the marker and UUID. Try an unregistered empty
directory without `--yes`/input: confirmation_required, no registration/data writes.
Retain snapshots of module status and CLI JSON before/after.

## 2. Actual Hermes MCP integration

Use existing disposable Hermes profiles and the real installed Hermes client.
Stop Hermes while editing configuration; preserve config and Native Tools hashes.

```sh
"$cli" mcp install --profile personal --workspace Personal --module all --allow-write --yes
"$cli" mcp status --profile personal
"$cli" mcp install --profile business --workspace Office --module notes --yes
"$cli" mcp status --profile business
```

Start actual Hermes separately in each profile. Verify connection, tool discovery,
structured errors and actual tool calls in the client trace. Ask personal to read
and create a uniquely named Note, then inspect it by CLI. Ask business to read its
Notes and attempt a write: denial, no mutation. Restart Hermes and repeat reads;
binding UUID/grants persist. Update personal without `--allow-write`, restart and
verify writes denied; uninstall the business MCP entry and verify access revoked.
Unrelated servers/settings, models/persona and Native Tools files must be preserved.
Use [A4 supported-format/recovery boundaries](../HERMES_MCP_A4.md); unsupported
configurations are BLOCKED with evidence, never silently migrated. Real client and
model behavior must be recorded separately from SDK stdio success.

## 3. Independent profiles and isolation

Use different OS HOME/XDG environments or independent user accounts for two agent
profiles. Create separate Personal/Office workspaces with unique markers. Inspect
binding workspace UUIDs, module/effect snapshots and absolute installed launchers.
Change CLI activation and CWD while both clients run: each binding must retain its
original workspace. A profile without an explicit shared grant must not access the
other workspace. Explicitly authorize sharing only when testing that boundary.
Revoke a live binding and verify subsequent calls fail without mutation; newly
installed modules must not expand an old grant. Reinstall/upgrade must retain
receipt identity and existing grants, not issue broad new authorization.

## 4. Timeline functional acceptance

Explicitly install Timeline in Personal only. Follow the executable hierarchy,
historical event, update, Trash/restore and contextual examples in
[TL-1](../TIMELINE_TL1.md) and the leading TL-2 section of REAL_TEST.txt.
Create one renovation Timeline, nested branches and dated historical events;
confirm chronological ordering, stable UUIDs and canonical Graph refs after rename,
move, delete/restore. Reject cycles, future dates and stale update timestamps.
Inspect overview/context pagination and source/type/direction/provenance metadata.

Create a Contact through `context contacts CONTEXT_REF --mode create --request-id
acceptance-001 --name 'Acceptance contractor'`; replay identical arguments and
confirm exactly one Contact/edge. Changed arguments with the same ID must conflict.
Test zero/one/multiple candidate FIND-OR-CREATE and explicit entity-ref LINK; no
name-based identity inference. Retry after MCP process restart. Test reader and
partial-module denial. For reproducible disposable interruption/replay checks:

```sh
"$installed_python" -I -B /path/to/source/scripts/check_tl2_candidate.py --launcher "$cli"
```

Expected: all checks pass. This harness uses installed imports and disposable data;
independent real model routing still requires actual Hermes prompts and traces.
Contacts schema 8 migration must produce schema 9 with its verified backup.
Old applications must reject schema 9; application rollback never downgrades data.

## 5. Raspberry Pi ARM64 installation and execution

Record `uname -m` (aarch64), 64-bit userspace, glibc >= 2.34 and bootstrap Python
>= 3.11. Transfer the aarch64 bundle and verify/install as above. Confirm private
CPython 3.12/native dependencies with `verify-runtimes`. Execute procedures 1 and 4
and the installed TL-2 harness on hardware. Execute lifecycle below using two
matching aarch64 candidates. Record actual hardware evidence; cross-platform
metadata validation or modeled tests alone do not satisfy this gate.

## 6. Upgrade, rollback, backup, restore, uninstall and recovery

Use the preserved A5 `ng-24de832665b3c177071b6ead3e6216c123f98bb5` as baseline
and A6.0 as upgrade, using the report's architecture-specific digests:

```sh
python3 -I "$final_bundle/dist_acceptance.py" \
  --bundle "$baseline_bundle" --sha256 "$baseline_digest" \
  --upgrade-bundle "$final_bundle" --upgrade-sha256 "$final_digest"
```

Expected: exit 0, final `OVERALL PASS`, cleanup PASS, workspace preserved and private
execution without system Python on PATH. For the legacy-retention harness use the preserved pre-A5
`ng-548d02bed5edaf6216637b92d0ff87b1717cb252` as `baseline_bundle` and its
matching digest instead: this harness explicitly asserts legacy non-inventoried
release retention. An A5 baseline is valid for `dist_acceptance.py` above, but does
not satisfy that legacy fixture precondition. Run the source's
`scripts/check_a5_installation.py --bundle "$final_bundle" --sha256 "$final_digest"
--previous-bundle "$baseline_bundle" --previous-sha256 "$baseline_digest"` to check
A5 public commands, receipt/binding/config retention and uninstall/reinstall.

Before Contacts migration stop all clients. Use installed recovery:

```sh
"$installed_python" -I -B -m cerebro.workspace_recovery backup --workspace "$workspace" --output "$backup" --offline
"$installed_python" -I -B -m cerebro.workspace_recovery restore --workspace "$workspace" --backup "$backup" --offline --replace
```

Use a new backup path outside the disposable workspace; inspect
[recovery](WORKSPACE_RECOVERY.md) before replacement. Verify backup integrity,
UUIDs, records, Trash, relationships and customized skills after restore. Demonstrate
that rolling application back to A5 with schema 9 fails closed; restore the
pre-migration backup explicitly if old-schema operation is required. A6.0-R1
corrects the schema-8 recovery validator omission: current recovery must accept
a valid schema-8 backup, preserve its bytes/schema and retain the displaced
workspace. Test old-app compatibility only after that explicit restore. A5 must
still reject schema 9 without writes. Re-upgrade and explicitly migrate Contacts
before reusing schema 9. See [remediation evidence](A60_R1_REMEDIATION.md); the
original A6.0 candidates retain the documented recovery defect.
Tampered bundle must fail without changing the active release. Recover only marked disposable interrupted operations. Uninstall must
retain workspace data, backups, bindings and unrelated configuration; private
manager must support verified offline reinstall. No automatic data downgrade.

## 7. Representative production workflows

Use each workspace's installed skills and existing README CLI tables for exact
arguments. Capture IDs/results; verify mutations by CLI and authorized MCP reads.

| Module | Reproducible scenario and expected observation |
| --- | --- |
| Contacts | Create two contacts, literal/fuzzy search, relate, export JSON/CSV, import into Office; validate id_map and no cross-workspace edges; Trash/restore preserves original identity. |
| Learning | Create area/concept, evidence, session and declared progress; retrieve context and verify recorded provenance/history. |
| Bills | Confirm a bill, add payment with an idempotency key, replay; balance changes once. Unknown/estimated totals remain explicitly unknown. |
| Projects | Create project and owned record, update/search, Trash/restore; UUID and ownership retained. |
| Companies | Create company and contact association, find, Trash/restore; source identities remain stable. |
| Links | Add bookmark and observation, search and restore; independent observation Trash retained. |
| Assets | Add grouped asset and properties, search, Trash/restore; property and group identity preserved. |
| Calendar | Add dated event, retrieve/update, Trash/restore; date/time semantics preserved. |
| Notes | Create/update/search note with Unicode text, Trash/restore; verify skill customization survives upgrade. |
| Shopping | Create list/item, update completion and retrieve; Trash/restore preserves ownership. |
| Tasks | Create/update/complete task, search and restore; status and UUID preserved. |
| Graph | Resolve canonical refs, explicitly relate two domain entities, inspect direction/context and repair diagnostics; Protocol 1.0.0 and Native Tools schema remain compatible. |

For every row use unique fixture markers, invalid-input/no-partial-write checks,
and repeat retrieval in the other workspace to demonstrate isolation. Record each
row individually; do not treat one successful prompt as coverage of all modules.
Independent owner review must resolve all confirmed high/critical defects before
Alpha. Timeline default inclusion and Native Tools deprecation require separate
owner decisions. No Release publication or NG11 work is part of this procedure.
