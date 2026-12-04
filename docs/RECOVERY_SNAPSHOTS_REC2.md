# REC-2 — Consistent recovery snapshots

Status: **IMPLEMENTED — independent acceptance pending**. Based on approved
REC-1 commit `6cf2536`; owner approval does not imply independent acceptance.
No merge, candidate promotion, VM transfer or deployment is authorized.

## Explicit use

Use the installed candidate interpreter or the development environment:

```sh
python -m cerebro.recovery_snapshots snapshot --workspace /canonical/workspace
python -m cerebro.recovery_snapshots list --workspace-id <existing-workspace-uuid>
```

Python APIs are `snapshot(path, storage=...)` and `generations(uuid, storage=...)`.
`RecoveryStorage.catalog()` discovers UUIDs after original workspace loss.
No automatic mutation hooks run. Existing domain mutation acknowledgment behavior
is unchanged; the final Alpha durability acknowledgment gate belongs to a later
phase. No restore orchestration, background worker or automatic retention runs.

## Consistency and coverage

Each full independent generation uses the existing workspace UUID and REC-1 v1
`GenerationManifest` contract. UUID lock precedes the existing root-inode workspace
lock. All database copies, workspace registration, module receipts, activation
markers, local files and skills are captured under that one workspace lock.
Cooperating Cerebro writers cannot interleave domain commit, Graph delivery or
outbox acknowledgment with capture. Validation operates on the extracted copy
after releasing the workspace lock; later writes do not change that snapshot.

Each managed SQLite file is copied using SQLite's Backup API, never a raw database
file copy. The capture transform reuses existing archive safety checks and copies
all 12 built-in module databases, including inactive/removed modules with retained
data, Graph and legacy Contacts when unambiguous. Complete database copies retain
entity IDs, history, relationships, migration ledgers and every pending outbox
revision, including Assets group and Shopping typed delivery keys. Non-database
files use the existing archive capture, symlink/hardlink/mount rejection and
source-change detection. SQLite sources use pinned readonly descriptors with
`immutable=1` only while the workspace lock excludes cooperating writers.

Current supported storage uses DELETE journal mode. WAL headers or any managed
`-wal`, `-shm` or `-journal` sidecar are rejected without changing/checkpointing the
source. This is deliberately consistent with the existing supported storage
contract; SQLite Backup API does not silently authorize another journal mode.
Uncoordinated external SQLite writers must be stopped. A hostile same-UID process
or privileged mount/layout changes are outside this locking/security boundary.
Only the canonical managed database locations are treated as live databases;
other regular files (including historical backup artifacts) are archived as files.

Read-only validation covers every copied database with `integrity_check`,
`foreign_key_check`, its shipped schema validator and original UUID/path/owner
binding. It uses trusted module validators directly, not source workspace APIs
that may migrate, require module activation or synchronize Graph. Unsupported
schemas, damaged databases, identity conflicts and malformed receipts fail closed.
Supported historical schemas are preserved without migration; where the current
adapter cannot establish synchronization, the generation is explicitly incomplete.

## Generation state

`state.json` distinguishes:

- `synchronized`: validated current schemas, complete lifecycle metadata and
  authoritative entity/Graph agreement, with no pending outbox or central intent.
- `recoverable_pending`: valid copies retain Graph outbox, stale/missing Graph
  node deliveries or existing central pending intent. No delivery is acknowledged
  and no reconciliation is executed by snapshot creation.
- `recoverable_incomplete`: valid retained data includes incomplete module
  installation/removal, missing installed database, unavailable historical
  verification, missing Graph metadata or missing authoritative data. Detailed
  issue codes explain the limitation. Such a generation is not declared complete
  domain recovery or evidence that missing data can be reconstructed.

Disabled modules' retained databases are always validated. Healthy disabled
Graph availability markers are accepted; pending deliveries remain pending.
Database integrity validation is distinct from repairing every domain semantic
or Graph relationship invariant. Existing Bills financial validation is reused;
REC-2 does not introduce new domain schemas or a new Graph integrity protocol.

## Publication and discovery

```text
<central-recovery>/<workspace-UUID>/
  staging/<generation-UUID>/       # interrupted capture/validation, never discoverable
    package/                      # only a validated complete package is published
    work/                         # disposable SQLite copy/extraction
  generations/<generation-UUID>/  # immutable independent full generation
    workspace.tar
    SHA256SUMS                    # existing offline archive checksum contract
    manifest.json                 # REC-1 v1 manifest, archive size and SHA-256
    state.json                    # validation/classification and timing metadata
    metadata.sha256               # SHA-256 of manifest.json and state.json
  latest.json                     # advisory pointer, not a source of truth
```

Capture stages privately, verifies archive SHA-256 by re-reading, safely extracts
the archive and validates every database and lifecycle binding. Package files and
directories are fsynced before a Linux non-overwriting same-filesystem rename.
Publication then fsyncs the generation parent and actual staging source parent.
Only successful completion of these steps permits a successful snapshot result.
No published generation is ever overwritten or deleted. Parent generation is
optional and left unset: a generation has no data dependency on predecessors.

A failure before durable publication returns an error and preserves the prior
generation. Interrupted staging is retained separately for investigation. If
rename occurred but the subsequent sync/return failed, a complete visible
generation may exist; no success was acknowledged. Discovery validates such a
directory normally, including after a process restart. Actual power-loss durability
depends on filesystem/device support for the completed fsync operations.

The advisory latest pointer is updated only after durable publication. Its update
failure is reported as `pointer_error` on an otherwise published generation.
Discovery scans generation directories, checks private file/directory safety,
manifest binding and all checksums, and lists corrupt entries separately. It does
not read latest.json, open the source workspace or include staging directories.
Discovery verifies the sealed checksums; it does not re-extract and rerun every
database check already performed before sealing. Checksums detect damage, not
malicious replacement by a user able to rewrite both data and checksums.

Success removes only its own disposable validation tree. Errors can leave staging
space. There is no automatic retention or cleanup of failed generations; later
owner-approved bounded retention and protected-snapshot policy remain required.
The central root is private 0700 and generated files are 0600. Archives preserve
original ordinary entry modes behind that private boundary; data is unencrypted.

## Measurements

Reproduce with:

```sh
.venv/bin/python -m scripts.measure_recovery_snapshots \
  --rows 100 10000 100000 --repetitions 3 --content-bytes 1024 \
  --output /tmp/cerebro-rec2-measurements.json
```

Fixtures install all 12 modules, populate and synchronize Notes and Graph, then
disable Notes while retaining its data. Other module databases remain initialized
but empty in this performance fixture; separate correctness tests populate every
module. Results are local warm-cache observations on Linux x86_64, Python 3.12.3,
SQLite 3.45.1. The final run occurred alongside focused review/testing; it is not a
hardware-independent SLA. No cache flush, VM/Pi, slow-disk or real power-loss test
was run. [Machine-readable measurements](testing/REC2_MEASUREMENTS.json) retain
all three timing/storage samples per size without transient paths or data.

| Case / Notes rows | Source bytes | Generation bytes | Median total | Median workspace lock held | Staging bytes after extraction |
| --- | ---: | ---: | ---: | ---: | ---: |
| Small / 100 | 1,457,208 | 1,518,914 | 0.715 s | 0.172 s | 2,972,808 |
| Medium / 10,000 | 20,122,734 | 20,186,436 | 0.888 s | 0.216 s | 40,305,854 |
| Large / 100,000 | 190,106,761 | 190,170,438 | 2.970 s | 0.570 s | 380,273,881 |

Generation/source logical-size ratios are 1.0423, 1.0032 and 1.0003. Full storage
therefore grows approximately one complete workspace per generation; unlimited
retention is unacceptable. Staging measurement is a logical-byte sample after
extraction, not an instrumented peak disk allocation. Budget roughly two extra
workspace sizes while staging, plus previous generations; temporary SQLite copies,
filesystem blocks and metadata can increase requirements.

Median uncontended acquire/release overhead was 24.7 microseconds for the workspace
lock and 111.9 microseconds for UUID catalog access+locking (100 observations).
An independent process blocked by the workspace lock returned `workspace_busy`
after 5.0003 s, matching existing policy. Maximum measured lock hold was 0.635 s,
so the existing five-second waiter is retained. Slower devices/larger workspaces
can exceed it; callers may receive busy and retry explicitly. The UUID lock remains
fail-fast. SQLite copy has a separate five-second *continuous BUSY/LOCKED* guard;
normally progressing copies have no arbitrary total-duration cutoff. No incremental
backups, compression or deduplication was introduced before these measurements.

## Local checks and independent review

- Focused QA regression: REC-1, existing offline recovery, Graph recovery and initial
  REC-2 tests: 87 passed. Expanded final REC-2 suite: 25 passed.
- Tests include real records in every module, equality of all 13 copied databases'
  SQL dumps, all modules disabled with retained data, relationships, special
  outboxes, incomplete lifecycle, unknown/future schema, corruption, simulated
  ENOSPC, actual parent-fsync fault injection, interrupted rename/process exit,
  checksum failures, source/pointer-independent discovery, root-inode replacement
  rejection and concurrent writes.
- Ruff and Git whitespace checks pass. Existing anyio plugin emits a deprecation
  warning. Full application regression was not requested or run.
- Separate architect/implementation agents assisted validator design/implementation;
  QA and Security independently ran the final 24-case suite and reported no
  remaining blocking findings. The source-parent fsync finding was fixed.
- No Hermes, VM/model or owner independent acceptance is claimed. Prepare and
  verify a fresh local committed task-branch candidate without changing any
  selected candidate. Integration/promotion/deployment remain owner decisions.
