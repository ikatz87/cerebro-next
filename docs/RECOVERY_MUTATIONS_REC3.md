# REC-3 automatic mutation protection

The shared application and service scope protects managed workspace changes
from the CLI, Native Tools, MCP and direct services. It covers the 12 bundled
modules, Graph operations and delivery, imports, migrations and module lifecycle
metadata. Workspace creation groups registration and initialization in one
generation. Existing workspaces keep their UUID and receive a baseline before
the first protected write if no valid generation exists.

The outer scope acquires the recovery UUID lock before the workspace lock.
Filesystem writers and SQLite statement authorization prepare durable intent
before persistent changes. The scope compares settled workspace contents after
transactions close. A read or a no-op publishes no mutation generation. A read
that performs persistent synchronization is protected like any other writer.
Nested and bulk calls publish once. A snapshot covers the committed state and
retains unresolved Graph outbox rows. Snapshot validation and directory sync
finish before successful return.

A failed preparation prevents managed writes. A failed publication can leave
domain changes committed. Preserve the previous generations and do not replay
the original operation. The pending record blocks writes until durable protection
has been re-established. A partial operation that was successfully protected
returns `mutation_partial_commit` with its original error and generation ID.
A durable completion record resolves the matching intent without unlinking it.

After inspecting the authoritative data and fixing the storage problem, run:

```sh
cerebro recovery reprotect --workspace /canonical/workspace
cerebro recovery list --workspace-id WORKSPACE_UUID
```

Reprotection snapshots current state and resolves pending intent. It does not
repeat the original write or restore data. A visible completion after a sync
failure is accepted only after a successful catalog directory sync.

The managed database configuration is SQLite DELETE journal mode. Ordinary
successful operations close their transactions before capture. A residual
rollback journal or WAL sidecar requires operator investigation. Managed
connections refuse it before SQLite can attempt implicit recovery. Do not
remove journals merely to unblock a write.

Direct SQL outside managed connections, external file writers, offline
backup/restore, engine configuration, CLI selection and MCP grant configuration
are outside workspace domain mutation protection. The workspace archive does
not cover external export destinations. Failed staging and full generations
consume space until explicit operator action. See [workspace backup and
retention](RECOVERY_RETENTION.md) for configurable backup and owner-authorized
cleanup.

See [measurement samples](testing/REC3_MEASUREMENTS.json). In the synthetic
100/10,000/100,000 Notes fixtures the median mutation took 1.72/1.82/5.08 s,
compared with 0.094/0.194/1.779 s using the same service without automatic hooks.
Ten large operations added 1.90 GB. A 1,000-contact import took 1.09 s and made
one generation. Three independent CLI/MCP process pairs completed with two
generations each. Dispatch differences mean the pairs do not force lock overlap.
REC-1 UUID contention remains fail-fast. Five seconds is the workspace lock
wait budget, and large protection operations can take longer. Incremental
backups and deduplication are deferred for owner review.

Local fault injection and specialist review do not replace independent VM and
power-loss acceptance. Preserve candidate selectors during pre-integration tests.

## Declarative publication integration contract

D2b1 supplies an internal publication guard invoked with the workspace UUID,
operation UUID, declarative generation UUID and digest of the synced transition.
The synthetic host supplies the guard and protected journal. D2b2 must bind
the exact transition digest to existing durable REC-3 intent under the recovery
UUID lock followed by the workspace lock. A generic pending flag is insufficient.
The guard must confirm that binding before a canonical write or restart
publication, and must preserve pending evidence if the binding cannot be proved.
The host must durably carry forward the verified checkpoint under the same
exclusion before admitting another write.

D2b1's generation identifies a declarative image transition. REC-3 retains
ownership of protection generations and completion. The D2b1 result establishes
the verified canonical image and inventory for capture. It does not clear
pending intent or report REC-3 success.

The D2b2 staged-member check validates an extracted copy against separately
trusted inventory pins and the original profile binding. It performs no capture
or publication. Ordinary capture refuses the reserved declarative storage entry
before writing an archive. The same entry is refused during staged validation
and before preparing managed writes, including with automatic backup disabled.
Reprotection that encounters it preserves any existing pending intent. Existing
generation evidence and ordinary workspaces without the reserved entry keep
their existing handling.

To admit an integrated declarative write, capture must preserve the exact
settled declarative images and attest their inventory and provenance alongside
the complete built-in state. Before REC-3 completion, verify that the published
and durably synced generation covers the exact pending operation and checkpoint.
After an interruption, evidence must distinguish the preceding protected
generation, an authorized incomplete publication and a verified completed
generation. If evidence is absent or inconsistent, subsequent writes remain
blocked. Historical restore and destination verification remain D2b3 work.

The staged-member check writes no files. A refused REC-2 capture can leave its
empty staging directories.

### D2b2b private publication host

Explicit internal enrollment creates an empty checkpoint in the existing
private UUID catalog and a sibling image journal inside that catalog. The host
derives the checkpoint from the canonical catalog path, registered profile
and UUID under the UUID lock followed by the workspace lock. It checks the
workspace, profile directory and catalog mounts before enrollment. The
checkpoint binds the registration and directory identities. Existing
checkpoint, journal, open intent or reserved workspace storage prevents
enrollment. An interrupted enrollment leaves evidence that requires inspection.

After D1 authorizes and validates the proposed image in memory, the host
atomically records the exact transition in REC-3's existing pending slot.
The pending record pins the parent checkpoint bytes and carries both D2b1
UUIDs and the transition digest. The generation UUID is reserved for eventual
REC-3 protection. No full generation exists at that point. D2b1 then writes
its journal, syncs the transition, and checks that same open binding before the
canonical rename. A missing head after binding blocks continuation. A valid
head and approved image permit restart without the proposal, with the same
operation and generation UUIDs. A second restart verifies the already
published image without another replacement.

The preparation result is `awaiting_verified_generation`. The parent remains
the trusted checkpoint until a full generation can protect the successor. Ordinary
mutation, snapshot, reprotection, restore and history deletion paths refuse
enrolled workspaces, including when there is no canonical database yet or the
pending file is damaged. This phase leaves pending state, prior generations and
the journal intact. The catalog and journal are trusted private storage. An
unrestricted process under the same UID can erase or roll back all evidence.

### D2b2c first-generation completion

An internal completion call takes the registered workspace UUID and runs under
the same ordered locks. The exact parent checkpoint, pending operation and D2b1
head bind the approved revision and closed successor image. The call resumes
that transition if necessary. The capture preserves declarative bytes exactly,
uses REC-2 SQLite copies for the built-in databases, and retains Graph and
undelivered events. D2b2a checks exhaustive declarative membership and approved
digests in the extracted tree. Built-in validation checks registration, schema,
database membership, integrity and Graph identity. Incomplete built-in state
blocks this path. A valid outbox can remain pending.

Before rename, the catalog durably seals the validated archive and generation
metadata digest, capture directory and exact covered intent. The generation
uses the UUID reserved by pending and the existing non-overwriting Recovery
rename. Once the rename and both parents are synced, the caller reopens the
published package, compares it to the independent seal, extracts it again and
rechecks the complete state. Only then does the caller atomically persist the
nonempty checkpoint with its seal digest and write completion for the exact
pending intent. This returns inventory evidence for internal use. The checkpoint,
seal, journal and pending remain durable records.

An interruption before the seal can leave an isolated capture attempt. Any
retry builds a separate attempt for the same reserved UUID. With a seal, only
its pinned staged or published package can continue. With the new checkpoint,
the published package and seal must still verify. A matching completion can be
reloaded by a fresh instance after those checks and a catalog sync. A missing
or inconsistent journal, pin, checkpoint, exact intent or required package
blocks completion. The catalog's ordinary restore, snapshot, retention deletion
and mutation gates remain closed for enrolled workspaces.

The implementation retains the sealed stage and its first extraction alongside
the generation. Each verification also needs temporary extraction space and
reads the full generation under the ordered locks. Interrupted attempts may
consume additional space. There is no automatic cleanup of evidence or storage
budget estimate for D2b2c. VM interruption tests exercise process exits and
visible publication boundaries. Device-level power-loss behavior and historical
restore are separate acceptance work.
