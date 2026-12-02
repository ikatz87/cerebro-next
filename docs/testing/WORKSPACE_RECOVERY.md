# Offline workspace recovery

Use the standalone `cerebro-workspace` command supplied with Engine. In a
bundle installation, use `<command-directory>/cerebro-workspace` when the
console command is outside your PATH.

The tool preserves the workspace registration, module activation and local
configuration, Contacts, Learning, Bills, Graph, historical and soft-deleted
records, and other supported workspace-local files. The source and restore
target are the same canonical absolute path under the same ordinary Unix UID.
The databases and registration bind identities to that path and owner.
Restoring onto an absent directory at that path preserves the original profile
UUID. For an isolated drill, create a disposable workspace first and move it
aside before recovering it at its original path.

## Prepare the workspace

1. Stop all integrations, scheduled jobs, Cerebro processes, SQLite tools, and
   other file writers that access the workspace. Prevent new processes from
   opening it throughout backup or restore. Run commands from outside the
   workspace. `--offline` confirms that you have done this.
2. The tool acquires the workspace directory's lock without waiting and fails
   if a cooperating process holds it. The lock cannot stop other programs
   writing files. During restore, the directory at the canonical path
   changes inode, so exclude queued processes and new launches throughout
   the operation even though both the original and staged inode are locked.
3. Use an owner-controlled parent and a Linux filesystem supporting non-
   overwriting same-filesystem directory renames. Allow space for both the
   archive and its unpacked validation copy when backing up, and for the
   entire staged workspace alongside the original when restoring.
4. Installed Cerebro databases use SQLite DELETE journal mode. A managed
   WAL-mode header or any managed `-wal`, `-shm`, or `-journal` sidecar stops
   the operation. Do not delete sidecars to proceed. Preserve the source
   database and its sidecars for separate investigation and recovery. The
   tool never opens a source database in write mode, checkpoints it, or
   migrates it. Quiesce and cleanly close any other databases you independently
   keep inside the workspace.

## Back up

```sh
cerebro-workspace backup --workspace "$workspace" --output "$new_backup_dir" --offline
```

Supply the exact registered workspace and a new output directory outside it.
The tool holds the workspace lock, captures supported files in a private
directory, verifies the resulting SHA-256, unpacks the archive into temporary
storage, and checks the registration, installed module receipts, database
schema histories and metadata, and SQLite structural and foreign-key
integrity. It also checks the current Bills schema's financial invariants.
It publishes the output directory only after validation. It prints
JSON on success with the workspace, backup location, and SHA-256.

Keep both `workspace.tar` and `SHA256SUMS`. The directory has mode 0700
and both files have mode 0600. The checksum detects damage. Keep a trusted
copy of the checksum if an attacker could replace both files. The archive
is unencrypted, so retain private permissions when copying it.

The archive accepts owned regular files and directories and preserves their
ordinary permission bits and modification times to second precision. It
rejects symlinks, hard links, mount crossings, special files, and setuid,
setgid or sticky entries. Archive permissions do not include ACLs or xattrs.
Configuration and files outside the workspace are managed separately. An
interrupted backup can leave a private `.cerebro-backup-*` directory beside
the intended output. A missing output means the backup was not published.
If the command stopped during final publication, keep any published output
and use the checksum and a disposable restore to verify it.

## Restore

```sh
cerebro-workspace restore --workspace "$workspace" --backup "$backup_dir" --offline
```

An existing workspace requires explicit replacement authorization:

```sh
cerebro-workspace restore --workspace "$workspace" --backup "$backup_dir" --offline --replace
```

The tool verifies the checksum and accepts only supported archive entries under
one workspace root. It extracts into a private staging directory beside the
canonical destination and validates the staged data and schemas. Unsupported
schema versions fail without downgrade or automatic migration. An existing
workspace must have the same profile UUID as the backup. Initial validation
failure leaves the original directory in place. If the existing registration
itself is damaged, preserve that directory separately before restoring into the
now-absent canonical path.

Contacts recovery accepts the exact historical schemas 1–8 and current schema 9.
It preserves the stored schema and database bytes; it does not migrate or downgrade
data. A5 supports schema 8 and must reject schema 9 after application rollback.
To use A5 again, explicitly restore a verified pre-migration schema-8 backup.
Current recovery can restore that backup; the displaced workspace is retained
when using `--replace`. A subsequent authorized Contacts operation may migrate
8 to 9 with the existing migration backup. Never treat application rollback as
data rollback. See [A6.0-R1 evidence](A60_R1_REMEDIATION.md).

For replacement, the tool first moves the existing workspace into
`.cerebro-restore-*/original`, then moves the staged workspace to the canonical
path. Each move is a same-filesystem rename. A gap exists between the two
moves. The tool verifies the restored workspace at its canonical location and
prints JSON with its profile UUID and the recovery copy location in
`original`. It always retains the original copy when replacing a workspace.

## Recover after interruption

Keep the workspace offline. Inspect the canonical path and its sibling
`.cerebro-restore-*` directories. Each retained directory's
`original/.cerebro/profile.json` identifies its workspace. If interrupted
after moving the original, the tool prints the copy location when it can. A
process killed abruptly can leave the directory without printing its location.

- If the canonical directory is absent and the matching `original` exists,
  rename `original` back to the absent canonical path on the same filesystem.
- If both exist and you need to roll back, rename the directory at the
  canonical path to a new, unused sibling location first. Then rename the
  matching `original` to the canonical path. Preserve both copies while
  investigating. Never merge their contents or overwrite either copy.
- If the canonical directory exists and there is no matching `original`, the
  replacement may have stopped before the first move, or completed when the
  destination was originally absent. Keep any staging directory until you
  establish which state you are in.

Verify the registration, installed modules, and available domain and Graph
status commands at the canonical path before restarting integrations. For
example, use `cerebro modules list -d "$workspace" --json`,
`cerebro bills -d "$workspace" status`, and
`cerebro graph -d "$workspace" check` as applicable.
