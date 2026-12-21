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
pending intent or report REC-3 success. D2b2 and D2b3 must establish the snapshot
and restore checks before production use.
