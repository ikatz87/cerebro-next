# REC-1 — Recovery storage foundation

Status: IMPLEMENTED; local checks and focused Security review are reported with
the implementation commit. Independent owner acceptance has not occurred.

## Scope and durability boundary

`cerebro.recovery_storage` provides explicit Python storage primitives. Importing
it or using existing CLI, Graph, MCP or domain operations does not initialize
recovery storage and does not change mutation acknowledgment behavior.

The approved final Alpha contract defines a successfully acknowledged mutation as
one whose recovery generation has been durably published. Preservation of an
unacknowledged commit after simultaneous process failure and source deletion is
outside that guarantee. REC-1 does not yet implement that final acknowledgment
boundary: a catalog entry or pending intent is never a published recovery copy.

REC-1 excludes mutation hooks, full snapshot generation, restore orchestration,
deduplication, retention execution and background services. Domain schemas,
Graph Protocol and MCP authorization remain unchanged.

## Central layout and identity

The canonical per-OS-user root is `$XDG_STATE_HOME/cerebro/recovery`, defaulting
to `~/.local/state/cerebro/recovery`. It is independent of installation releases,
workspace discovery and the active workspace selector. XDG paths must be absolute
and canonical; symbolic links and unsafe ancestors are rejected. Do not change
XDG_STATE_HOME between recovery operations without an explicit storage migration.

```text
recovery/                         # 0700, persistent catalog-lock inode
  format.json                    # 0600: format_version=1, uid
  <existing-workspace-UUID>/      # 0700, persistent UUID-lock inode
    catalog.json                 # 0600: format_version, uid, workspace_id, workspace_path
    pending.json                 # optional 0600 central PendingOperation
```

`RecoveryStorage.register(path)` explicitly registers an existing workspace,
reusing its `profile_id` UUID rather than allocating another identity. It verifies
registration again under ordered locks. A UUID cannot be rebound to another path.
`RecoveryStorage.catalog()` discovers recorded UUIDs and
`RecoveryStorage.workspace(uuid)` requires no source directory or workspace
registry, so catalog and pending metadata remain accessible after source loss.
Unknown UUID reads create nothing. Catalog corruption is an error, never an
instruction to replace or repair data. Existing permissions are never changed.

Files reuse the module infrastructure's pinned private-file reader and durable
atomic publication helper: complete temporary file, file fsync, rename, parent
directory fsync. New directories are followed by parent fsync. Failed operations
can leave partial directories; retry may complete missing valid metadata, but
never overwrites malformed or incompatible metadata. A publication fsync failure
is an error even if the renamed file is visible; preserve it for investigation.

## Lock ordering

Acquire catalog root lock, then at most one UUID lock, then the existing workspace
directory lock. The catalog lock is only needed for catalog registration; normal
UUID access skips it. UUID directory inodes persist independently of the workspace
and must never be deleted or replaced while the catalog is in use. Locks fail
immediately on contention. Recovery locks are deliberately non-reentrant.

The new API rejects recovery acquisition under an existing profile workspace
lock and rejects nested UUID/catalog acquisition. Registration's initial UUID
lookup releases its workspace lock before acquiring central locks and revalidates
identity afterwards. Existing offline backup/restore retains its current locking;
future orchestration must acquire the central UUID lock before invoking it.
No automatic coordination with existing mutations is claimed in REC-1.

## Immutable generation contract

`GenerationManifest` is a frozen, validated value with strict version 1, canonical
workspace/generation UUIDs, original canonical workspace path, optional parent
generation UUID, archive name `workspace.tar`, archive byte size and SHA-256.
It is compatible with the existing offline backup's `workspace.tar` and
`SHA256SUMS`; future snapshot capture/validation must reuse that infrastructure.
REC-1 does not create generation directories or payloads.

Future generations must stage privately and publish to a new UUID location using
non-overwriting rename, after syncing payload, checksum, manifest and staging
directories. Sync the publication parent before acknowledging success. A sealed
generation and its manifest must never be updated in place. Pending state and
catalog metadata must never substitute for checksum/schema validation of payloads.
Do not reuse the replace-capable metadata publisher to publish generations.

`PendingOperation` defines format version, workspace UUID, operation UUID, intended
generation UUID, kind (`mutation`, `snapshot`, `restore`) and phase (`prepared`,
`source_committed`, `generation_published`). The central `begin()` primitive only
creates a prepared intent when none exists. It refuses existing pending state,
including malformed data. Phase advancement, reconciliation and intent clearing
belong to later phases; phase text alone is never proof of durable publication.

## Retention and security

No automatic retention runs. Later implementation must provide bounded,
owner-approved retention and explicit manual protection of snapshots. Protection
and policy are mutable metadata separate from immutable generation manifests;
retention must honor protected generations and pending-operation dependencies.
Do not interpret REC-1 as approval for unlimited full-generation storage or
automatic deletion. No retention limit or deletion policy is implicitly selected.

Private directories/files protect recovery data from other ordinary users.
Storage is unencrypted and does not defend against root or hostile processes
sharing the same UID. Paths reject symlinks, traversal and workspace/storage
containment. Metadata rejects linked, public, foreign-owned or oversized files.
Registration reuses backup's bidirectional physical containment checks over
directory metadata before writes. This rejects workspace or existing recovery
tree mount crossings; it does not capture files. Real bind mounts were not
created during local testing; alias rejection was exercised with injected inode
identity. Later hostile same-UID mount/layout changes are outside this boundary.
Existing offline archive checksum, safe extraction and schema validation remain
in `cerebro.workspace_recovery`; REC-1 does not weaken or duplicate those checks.

## Source baseline and local verification

REC-1 branches from `dc46a6b` (workspace discovery compatibility), preserving its
approved discovery changes and unmerged A6-R2/CT work. Existing CLI-F01 commit
`48cf945` is carried forward as `232c6de`. No develop integration is performed.
The accepted REC-0 analysis was not present in repository history; the owner's
REC-1 request supplies the approved contract and phase boundary used here.

Focused synthetic tests cover catalog access after source deletion, permissions,
pending preservation, invalid versions, symlink/hardlink metadata, unsafe paths,
overlap and lock ordering, including contention between independent processes.
The first combined run passed 120 tests (19 initial REC-1 tests plus 101 existing
workspace recovery, discovery and Timeline tests). The expanded REC-1 suite
passed 28 tests after additional null metadata/context/physical alias, UUID
binding collision, boolean version, fsync failure and killed-process lock release checks.
Ruff passed for the new module and tests. Pytest emits an existing anyio plugin
deprecation warning. Full regression and real mount manipulation were not run.

A separate Security agent reviewed the implementation and independently ran the
then-current 24-case suite successfully. No confirmed HIGH/CRITICAL findings
remain. This focused review is not independent owner acceptance or a Hermes
review; Hermes was not involved.

Prepare a fresh offline local Next candidate from the committed task branch;
verify it without selecting or promoting it. Preserve existing Next/DIST-1/PORT
selectors byte-for-byte. No VM transfer, production deployment or merge is
authorized. Owner acceptance and future recovery phases remain separate gates.
