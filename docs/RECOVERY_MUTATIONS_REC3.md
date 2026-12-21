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

### D2b2d successive protected publications

The internal host reloads the settled checkpoint under the UUID and workspace
locks. It verifies the journal, canonical inventory, sealed package and exact
completion. For a successor, it also verifies the archived parent checkpoint,
completion, journal evidence and complete parent package. It never derives
trusted pins from canonical databases. Before advancing the live slots it saves
the parent checkpoint and completion under the parent transition digest. Later
seals use distinct names and prior Recovery generations keep their reserved
UUIDs. The first-generation seal retains its original name and format.

A new intent reserves an open seal file before the REC-3 pending slot is
advanced. After capture validates the workspace, the host replaces that file's
contents with the exact package seal and renames it to the immutable seal name.
A restart can finish this rename from the sealed open file. A missing open
file and missing seal on an outstanding successor fail closed. Before sealing,
restart can publish only the exact image from the bound journal. Once the seal
is present in either location, the canonical successor must already match.
Checkpoint and completion advance only after the independently pinned full
generation verifies. An old completion can identify a parent, but it cannot
complete the successor. A pending operation without its exact D2b1 head stays
blocked.

Every protected write retains the full Recovery archive and first extracted
stage, the changed module's journal images and manifest, the seal, and the
parent checkpoint and completion. Unaffected declarative images are preserved
verbatim in the full archive. Built-in databases, Graph and pending outbox rows
remain part of the same capture. Storage grows with every write, even for small
record edits. Interrupted attempts can add retained staging data. Verification
uses temporary extraction space under the existing locks. There is no automatic
evidence cleanup. Ordinary snapshot, restore, retention and reprotection remain
closed for enrolled workspaces. Historical restore is deferred to D2b3.

### D2b2d lifecycle evidence

A lifecycle change uses the same ordered locks, parent evidence, exact pending
intent, immutable D2b1 manifest and head, sealed complete generation, checkpoint
and completion. The availability-only head changes one existing inventory
entry. Its module ID, approved revision digests and database digest must match
the parent. Its order and all other entries must remain unchanged. The head
carries the new availability state while all canonical database bytes and
inodes remain intact. The journal retains the transition manifest and requires
no predecessor or successor database copies for this change. Recovery validates
the retained image and captures it in full, including its histories and queued
events, even while regular module operations are disabled.

Legacy D2b2c and D2b2d records using format 1 imply enabled entries and keep
their original bytes and digest interpretation. A transition that contains a
disabled entry on either side uses format 2. A checkpoint with any disabled
entry also uses format 2. An enabled entry omits the availability key and a
disabled entry contains the literal Boolean `"enabled": false`. Canonical
serialization and exact entry validation reject unknown formats, non-Boolean
state and combined availability/image changes. A fully enabled successor
checkpoint can use format 1 again while its transition digest binds the
format 2 re-enable. The independently sealed snapshot state keeps the complete
inventory, including disabled entries. Older sealed packages with enabled
entries and no explicit inventory metadata remain verifiable against the
original transition and exact staged-member inventory.

A restart completes only an intent with its matching journal head and parent,
then verifies and acknowledges one full generation. Missing heads after intent
binding, foreign seals and stale completions fail closed. Until completion, the
regular host cannot expose either state. Evidence retention and the ordinary
Recovery gates are the same as for data writes.

### D2b3 offline historical restore

The internal restore host requires the ordinary owner, an explicit offline
assertion and owner approval, and a confirmation containing a restore UUID,
workspace UUID, canonical destination, selected generation UUID and expected
current generation UUID. The catalog must already exist. The destination must
be absent, as required by the existing non-replacing restore. The source can
be preserved separately by the owner. Recovery acquires the UUID lock before
the staged or published workspace lock and uses the existing no-replace
rename. The catalog, destination parent, stage and workspace must share a mount.

The host verifies the complete confirmed chain against retained checkpoint
bytes, completion, transition manifests and images, independent seals and
published packages. Every extraction checks exhaustive declarative membership,
registration, built-in databases, Graph and outbox state. A selection that
would lose a current disable restriction is refused. Current and supported
dormant workspace-local MCP storage block restore. Current external grants
are consulted by the same operation authorization paths after restore.

The durable restore intent pins the prior and selected checkpoint digests,
the full staged tree, its workspace and profile directory identities and
the request fence. After syncing the stage and intent, the host publishes
the selected tree without replacement, syncs both rename parents and checks
the physical binding and full tree again. Only then does it install the
selected journal head, matching pending and completion records and the new
checkpoint in a fixed order. Historical checkpoints, manifests, generations
and completion records are retained. The new checkpoint and its descendants
carry the restore digest. A separate completion acknowledges the exact
restore intent after all those steps.

A fresh process can resume the same approved intent before or after the
rename. It requires either the pinned stage or the pinned destination and
an exact prefix of the metadata publication sequence. An application host
refuses an unfinished restore. An exact retry after completion verifies the
binding and reports the existing restore without publishing another tree.
This internal path supports one restore lineage per workspace. A different
restore intent in that catalog is refused. Public Recovery remains closed
for enrolled declarative workspaces.

For each restored workspace, the host reconstructs the request fence from
independently verified confirmed generations on reload. It uses module IDs,
request IDs and fingerprints, with no business responses. A key used after
the selected generation is rejected even if its inputs match. Receipts
already present in the restored databases use the ordinary authorized replay
contract. This adds no SQLite migration. Fence derivation, full-chain
verification and extraction cost grow with the number and size of retained
generations. Restore adds a full workspace copy and retains its staging
container and evidence. Verification needs additional temporary space.
No automatic removal of restore or historical evidence is performed.

### D2c declarative rights storage

The internal record host stores exact module grants in the existing private
Recovery catalog for the registered workspace UUID. The policy binds the
registration digest, canonical path, owner, catalog inode and file inode.
An explicit policy update writes and syncs a new private file, atomically
replaces the validated policy and syncs its directory under the ordered
locks. Historical workspace archives cover the subordinate workspace tree.
The catalog policy stays in place across the supported D2b3 restore.

### D2c Graph commit and acknowledgement

The existing record intent reserves one successor for the Graph image and
the exact source inventory. The transition pins its parent checkpoint,
previous Graph digest, new Graph digest and delivered source cut. Graph
registry and relationship changes run against a validated private image.
The publisher installs that image atomically under the existing REC-3
guard and syncs the Graph directory. It then validates the exact Graph
bytes against source history at the delivered cut and durably writes an
acknowledgement bound to the transition. The completed checkpoint requires
the acknowledgement and a sealed full Recovery generation.

Record outbox rows remain immutable evidence for history and request
receipts. Acknowledgement advances the per-module sequence cut, so pending
delivery contains only later revisions, coalesced by record. Validation
checks every acknowledged Graph node against its exact source snapshot
and records the pending event count in the generation state. The archive
preserves the exact protected Graph bytes. The first Graph transition
also verifies the predecessor image against the existing sealed generation.

Retry after a durable Graph intent validates its journal, completes an
absent Graph publication or reuses the committed image, then records or
verifies the acknowledgement and finishes the generation. Earlier
generations, transition images and acknowledgement evidence are retained.
The replay image and manifest are synced before the central intent. If the
intent is durable and the journal head still names its parent, recovery
verifies the exact draft and parent before advancing the head.
Historical restore restores the selected Graph bytes and its own sequence
cuts. The current permissions remain in the external catalog. Graph
verification reads the retained delivery chain and retains another full
workspace generation for every Graph change.
