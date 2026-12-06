# Workspace backup and retention

Cerebro stores full recovery generations in the current Unix user's private
XDG state directory. The recovery catalog binds each workspace UUID to its
original path. Use the same Unix account and XDG environment to administer
history after the workspace directory is lost.

```sh
cerebro recovery catalog
cerebro recovery status --workspace-id WORKSPACE_UUID --json
cerebro recovery list --workspace-id WORKSPACE_UUID
```

Status reports the effective settings, pending recovery and logical file bytes
for the workspace's published generations, staging and complete catalog
directory. Published bytes include invalid generations. Total bytes include
catalog metadata. The figures exclude filesystem allocation overhead. List
verifies generation metadata and archive checksums and reports invalid entries.

## Automatic and manual backup

Automatic backup starts enabled. Managed persistent mutations publish full
generations under the workspace's recovery UUID lock. Automatic cleanup starts
disabled. Existing workspaces inherit these defaults until configured. Settings
are versioned, stored by workspace UUID outside the workspace, and retained
across application upgrades and historical restoration.

```sh
cerebro recovery configure --workspace-id WORKSPACE_UUID --no-automatic-backup --yes
cerebro recovery snapshot --workspace /absolute/workspace
cerebro recovery configure --workspace-id WORKSPACE_UUID --automatic-backup --yes
```

Disabling automatic backup preserves existing history. Subsequent writes are
unprotected until automatic backup is re-enabled. The configuration result and
status carry this warning. Manual snapshots and restoration remain available.
Re-enabling publishes a valid baseline of the current workspace before enabling
automatic protection. If baseline publication fails, the disabled setting
remains in effect. Changing the backup mode requires resolving pending recovery.

Stop all workspace writers before restoring. Omit the generation UUID to use
the latest valid generation. Add `--replace` to explicitly replace a live
workspace and preserve its displaced directory. The original parent must exist.

```sh
cerebro recovery restore --workspace-id WORKSPACE_UUID \
  --generation-id GENERATION_UUID --offline --yes
```

If a write may have committed but protection failed, inspect the data and run
`cerebro recovery reprotect --workspace /absolute/workspace` after resolving
the underlying problem. Reprotection captures committed state and resolves the
pending intent without replaying the domain action. Manual snapshots can also
capture pending state. See [automatic mutation protection](RECOVERY_MUTATIONS_REC3.md).

## Retention and cleanup

By default retention keeps the union of these rules.

- The 20 latest valid generations.
- The latest valid generation per UTC calendar day for 7 days, per UTC
  Monday-start week for 4 weeks, and per UTC calendar month for 12 months.
  Each window includes its current bucket. Empty buckets retain nothing.
- Every manually protected generation.
- The latest valid generation and the latest synchronized valid generation
  when available, regardless of age.

Set any numeric limit to zero to disable that rule. The latest valid, latest
synchronized and manual protections still apply. Retention never removes
invalid generations or staging used for diagnostics.

```sh
cerebro recovery configure --workspace-id WORKSPACE_UUID \
  --keep-last 20 --daily-days 7 --weekly-weeks 4 --monthly-months 12 --yes
cerebro recovery protect --workspace-id WORKSPACE_UUID --generation-id GENERATION_UUID --yes
cerebro recovery unprotect --workspace-id WORKSPACE_UUID --generation-id GENERATION_UUID --yes

cerebro recovery cleanup --workspace-id WORKSPACE_UUID --json
cerebro recovery cleanup --workspace-id WORKSPACE_UUID --plan-id PLAN_ID --yes
```

Review the exact `delete_generation_ids` before using the returned `plan_id`.
Cerebro recalculates the plan while holding the workspace UUID lock. If the
plan changes, obtain a new preview. An unresolved pending operation blocks
deletion. If deletion is interrupted, preview again to see remaining candidates.

Automatic cleanup is independently configurable. The dedicated command computes
and applies the current policy under the same UUID lock. Each execution needs
owner approval. Cerebro has no scheduled or background cleanup.

```sh
cerebro recovery configure --workspace-id WORKSPACE_UUID --automatic-cleanup --yes
cerebro recovery run-policy --workspace-id WORKSPACE_UUID --yes
```

The separate `cerebro recovery delete-history --workspace-id WORKSPACE_UUID --yes`
command permanently deletes published generations and capture staging for the UUID.
It refuses while any generation is protected or an operation is pending. Back up
diagnostic evidence separately before using this command.
