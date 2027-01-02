# A2 workspace initialization and module availability

**A2 baseline, implemented and locally verified.** The owner authorized integration of A2 `ee09ab5` into
`develop` on 2026-12-01. Independent acceptance was deferred at that
checkpoint. The [migration requirements](#migration-requirements) below
describe UX011 and TASKS-001 in internal `1.0.0a5`.

## New and existing workspaces

`cerebro workspace create NAME --yes` creates a registration and initializes
the built-in set for that version. The [current initialization contract](WORKSPACE_INIT.md)
includes Timeline. Graph is shared workspace infrastructure, initialized
through the existing module adapters. CLI activation remains separate.

The earlier A2 managed installer initialized its new managed workspace before activating
the candidate. A private, root-bound installation intent records pending/complete
state so installation retry can finish the same workspace. An installation created
before A2 has no intent and never acquires default modules during upgrade. A
completed intent does not reinitialize missing or uninstalled modules on upgrade,
rollback or reinstall. The installer and workspace retain their existing paths.

`workspace register NAME -d DIRECTORY --yes` only names/registers an existing
directory; it preserves A1 behavior and does not initialize missing modules.
Individual `modules install` and `modules uninstall` operations are for
extensions. Both refuse built-ins with `builtin_module`, even with explicit
consent. Use `init` for new workspaces and enable or disable for availability.

For an existing registered workspace, initialize missing defaults only with explicit
consent:

```sh
cerebro -w Personal workspace initialize --yes
cerebro -w Personal workspace status
cerebro workspace list
cerebro -w Personal modules list --json
```

Without `--yes`, initialization asks for confirmation (default No); unavailable input
returns `confirmation_required` without writes. Selection and directory arguments
never authorize initialization. Initialization does not create integration grants,
MCP bindings, global skills or Hermes configuration.

## Initialization state and recovery

`.cerebro/initialization.json` is a private atomic, versioned, root/UUID-bound
initialization record. The production set is explicit rather than inferred from the
module catalog. Status reports `not_requested` for existing workspaces with no
record, `incomplete` for unfinished initialization and `ready` only after all
production module installations, current retained schemas and Graph validation succeed.
Status includes per-module migration/validation errors when readiness is blocked. Module inventory
adds `initialized`, `enabled` and `available` booleans; existing inventory fields
retain their meanings. An explicitly disabled installed module reports `disabled`.
Legacy Contacts availability remains supported without claiming a managed install.

The workspace lock serializes initialization, lifecycle operations and domain
writes. Module receipts and the initialization record are published atomically,
but the full workspace is not a cross-database transaction. Successful module
installations remain committed after an interruption; no data cleanup or identity
regeneration is attempted. Both of these explicit retries reuse the registration,
completed installations, source data, customized skills and Graph identities:

```sh
cerebro workspace create Personal --yes
cerebro -w Personal workspace initialize --yes
```

If failure occurred before registry publication, use A1's explicit registration
recovery before initialization. Invalid state, identity mismatches, unsafe paths,
corrupt data and unknown schemas fail closed and require diagnosis. Preserve
retained SQLite journals and interrupted staging artifacts for owner review.

## Enable and disable

```sh
cerebro -w Personal modules disable notes
cerebro -w Personal modules enable notes
```

Both commands require an initialized managed module and never register a workspace
or install a missing module. Disable publishes a private, root/UUID-bound
`modules/NAME.inactive` availability marker. It leaves databases, records, audit
history, skills, receipts, Graph nodes and relationships intact. Domain operations
report `module_disabled`; Graph availability projects those nodes as unavailable
and retains inactive relationships for explicit inspection. Graph sync while a
module is explicitly disabled preserves its stored entity state. Enable validates
retained storage and removes only this marker; it does not copy records, rebuild
identities, rewrite skills or grant integration authorization. Repeating either
command is safe. Existing uninstall/interrupted-install `NAME.disabled` markers
remain distinct: enable cannot bypass an incomplete installation.

Module availability and integration authorization are independent. Enabling a
module grants no integration access; disabling it does not erase existing grants.
CLI activation continues to leave already bound integration destinations unchanged.

## Migration requirements

Use `workspace migrate` with `--module tasks` (1 to 2) or `--module contacts`
(9 to 10). Application replacement, `init`, `workspace initialize`, reads and
`modules enable` leave retained schemas unchanged. Inspect `migration_required`
or `workspace_initialization_incomplete` in place. Never reset, reinstall
an individual built-in, edit a version marker or move the workspace to
clear it. Other modules retain their own diagnostics. Graph Protocol
remains **1.0.0**.

### Tasks schema 1 to 2

Use the local owner's CLI in the original registered directory. Both preview
and apply require local owner access. There is no MCP migration, `--mapping`
for Tasks, piped approval or `--yes` shortcut.

```sh
cerebro workspace status --json
cerebro workspace migrate --module tasks --preview --json
```

Preview makes no changes. Check `preview.root`, `profile_id`, `database_id`,
`source_schema`, `target_schema`, `task_count`, `source_fingerprint`, `resume`
and `blockers`. Stop on any mismatch or blocker. Changes require automatic
Recovery. `shared_recovery_requires_complete_source` blocks conversion or
resume under shared Recovery because it requires a complete source. Leave
protection and enrollment intact. A consistent schema 2 reports `changed=false`
and needs no conversion, prompt or new generation.

For a reviewed, unblocked plan, run
`cerebro workspace migrate --module tasks --json`. Compare the workspace,
UUID, count and fingerprint, then type `yes` locally to approve or press Enter
to cancel. The command rechecks the plan and verifies a fresh pre-change
Recovery generation before writing. `backup_required` stops the change.
Schema 2 adds nullable `due_date`, initially null for every row. Existing
`due_at`, IDs, metadata, timestamps, activity history, Trash, Graph identities,
links and pending outbox entries survive. No pending delivery is performed.
Record `backup.generation_id`, `backup.archive_sha256` and the separate
`recovery.generation_id`. Recheck status and sample tasks by UUID.
`migration.ready` also depends on other modules.

**Failure handling.** Tasks and Graph commit separately. Before the Tasks
commit, conversion failure rolls back the source transaction. A verified
backup can remain. After any uncertain result stop writes and inspect
`cerebro recovery status --workspace-id WORKSPACE_UUID --json` and
`cerebro recovery list --workspace-id WORKSPACE_UUID --json`.

- For `recovery_publication_failed` or `recovery_pending`, the write may
  already be committed. For confirmed pending protection the owner can run
  `cerebro recovery reprotect --workspace /absolute/workspace --json`.
  Verify the new generation and cleared pending state, then preview again.
  Reprotection does not replay the write.
- `mutation_partial_commit` with `original_code=tasks_registration_pending`
  can leave Tasks at 2 and Graph at 1. Preserve the schema 1 backup. With
  Recovery clear, preview again. Only `resume=true` with no blockers permits
  a new local decision on the same apply command. It verifies the original
  archive and compares Tasks metadata, rows, empty new column, outbox and
  Graph against the protected source before a fresh backup and Graph-only
  registration. Missing proof or drift stops resume. Never replay conversion,
  force sync, clear pending state or restore automatically.

### Contacts schema 9 to 10

Use the local owner's CLI in the exact registered directory. Alternatively
put `-d DIRECTORY` or `-w REGISTERED_NAME_OR_UUID` immediately after
`cerebro` on every workspace command. Use one selector. Check the absolute
root and workspace UUID against the intended target. Select `--module contacts`
for the UX011 migration.

```sh
cerebro workspace status --json
cerebro workspace migrate --help
cerebro workspace migrate --module contacts --preview
cerebro workspace migrate --module contacts --preview --json
```

Inspect `workspace.initialization.module_errors.contacts`. Migration requires
an enabled, registered Contacts installation with a valid receipt. The
preview validates the actual source, including its schema, identity and
integrity. Unsupported versions, incompatible objects and broken foreign
keys fail with `unsupported_schema`, `invalid_profile` and `database_error`
respectively. There is no automatic repair. For validated schema 10 the
result reports `source_schema` and `target_schema` both 10 and `changed=false`.
This also applies to `cerebro workspace migrate --module contacts` without
a file. No question, conversion or new Recovery generation follows.

For schema 9 the ordinary preview gives the target, schema transition and
counts. `--details` retains identifiers and individual relationships.
`--json` takes precedence in either flag order. Use the returned `preview`
object privately. Safe matches are unambiguous, compatible symmetric roles
in the default vocabulary. Review `unresolved` by relationship `id`,
`endpoints`, `reason` and `legacy_label` when present. Sorted endpoint IDs
say nothing about direction. Unknown, ambiguous, directional, duplicate or
conflicting cases need an owner decision. Preserve every distinct relationship.

### Prepare the private proposal

Use a stable, owner-owned regular file outside the workspace, mode `0600`,
at most 10 MiB (10,485,760 bytes). Use a direct path with no `..`, symbolic
links or hard links. The source fingerprint covers the workspace contents
and modes, including ordinary files. Keep proposals, exports and logs outside
it. Keep private plans and receipts out of version control.

The file is a UTF-8 JSON object with unique keys and standard JSON values.
Only these five keys are accepted. Copy all three strings from the **same
unchanged preview without a mapping**.

| Proposal key | Required value |
| --- | --- |
| `root` | Exact `preview.root` string |
| `profile_id` | Exact `preview.profile_id` workspace UUID |
| `source_fingerprint` | `preview.fingerprint` from the unmapped plan |
| `new_types` | Array of explicit definitions, one per new type used |
| `relationships` | Array covering exactly the unresolved relationship IDs, once each |

Each definition has exactly `type_id`, `name` and `inverse`. The new ID
must be unique and match `[a-z][a-z0-9_]{0,63}`. Use a trimmed name and
either a distinct inverse display name for a directed type or JSON `null`
for a symmetric type. Labels contain 1–100 characters without control
characters. Normalized IDs, names, inverses and existing aliases must
identify an unambiguous type and direction. Reserved tokens, collisions,
unused types, alias declarations and additional fields such as `approved`
are rejected. No type or alias is inferred from a legacy label.

Each mapping has exactly `id`, `type_id`, `source_id` and `target_id`.
Use positive SQLite integers for all three numeric IDs. Keep the legacy
relationship ID and the same two contacts. For a directed role the source
has the named role relative to the target. Only symmetric pairs are sorted.
Use a canonical default or declared type ID. Display names, aliases and
`inverse:` selectors are invalid here. Omit safe IDs. No merging or
incompatible combination is allowed, including `friend` with `spouse` or
`romantic_partner`, or both partnership types together.

Both arrays are mandatory. Even if all rows are safe and the initial
preview says `complete=true`, apply requires the bound file with both
arrays empty. See the [user manual and synthetic example](user-guide/WORKSPACE_MIGRATION.sr.md).

### Review and authorize

Replace `PROPOSAL` with the private file's absolute path. Inspect the
proposal before launching the last command.

```sh
cerebro workspace migrate --module contacts --mapping PROPOSAL --preview --details
cerebro workspace migrate --module contacts --mapping PROPOSAL --preview --json
```

Compare `source_fingerprint` to the original digest. Review `safe`,
`mapped` and `new_types`, including each direction. A valid mapped
preview has `complete=true`, `unresolved_count=0` and
`local_owner_confirmation_required=true`. Its `fingerprint` binds the
source and the proposed effects. Do not put that second digest into the
input file. Preview creates no types, grants, backup or migration.
`unsafe_mapping` concerns the file or its path. `invalid_mapping` concerns
the contents, including incompatible roles. `incomplete_mapping` means
unresolved IDs were omitted. Applying schema 9 without a complete file
can return `mapping_required`. Resolve the cause before reviewing again.

Only the local owner can proceed with
`cerebro workspace migrate --module contacts --mapping PROPOSAL --details`.
Compare the exact root, UUID, 9 to 10 transition, relationship and type
counts, backup consequence and plan SHA-256 to the reviewed mapped preview.
Only one exact lowercase `yes` at that terminal approves the operation.
EOF, blank input, refusal and invalid input cancel. A pipe containing
`yes` returns `confirmation_required`. JSON only selects output. There is
no `--yes`, force switch, agent approval or MCP migration tool. Transport
invocations cannot preview or apply, even with unrestricted access.

If the target, proposal or source changes, stop and review both previews
again. A different workspace, a stale proposal or a changed target can
produce `mapping_workspace_mismatch`, `stale_mapping` or
`confirmation_required`. Never retarget a reviewed decision by editing
just its binding fields.

### Protection and outcome

Under the workspace and UUID locks, apply requires automatic backup,
no pending protection and a verified native Recovery generation of the
original schema 9 workspace before conversion. The plan is revalidated
against the locked data. One Contacts transaction creates the default
vocabulary and approved definitions, preserves the native IDs and checks
the resulting rows. See the [preservation contract](../PRODUCT.md#contacts-data-contract).
The local backup may share the disk with the workspace. It does not
establish disaster-recovery coverage.

On success retain the private proposal and result together. Check
`migration.root`, `migration.profile_id`, both fingerprints, `backup.generation_id`
and `backup.archive_sha256` for the original, and `recovery` for the
acknowledged post-change generation. Reopen with `cerebro workspace status --json`
and verify both relationship directions. `migration.ready` reflects the
other modules and Graph too. Inspect remaining errors individually.

- `backup_required` stops conversion. A transaction failure before commit
  rolls back the Contacts changes. Verified pre-change protection may remain.
- After commit, `recovery_publication_failed` with
  `domain_changes_may_be_committed=true` can leave `pending.phase` at
  `source_committed`. A schema 10 no-op cannot acknowledge that publication.
  Stop writes. Check `cerebro workspace status --json` and
  `cerebro recovery status --workspace-id WORKSPACE_UUID --json` with the
  exact original UUID. Retain the evidence and seek owner-directed Recovery
  assistance. Treat `recovery_pending` or an uncertain response similarly.
  Never automatically replay the operation, restore, repair, clear pending
  state or drain the Graph outbox.
