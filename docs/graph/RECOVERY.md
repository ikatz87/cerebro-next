# Graph recovery (0.4.4)

Start with `graph check`, then `graph reconcile` and `graph repair --dry-run` in
the selected workspace. Review issues before authorizing `graph repair --apply`.
All examples use existing JSON output; a dry-run is a plan, never a claim of
applied repair. [Integrity](INTEGRITY.md) describes the diagnostic layers.

## Safe repair contract

Supported repair derives changes from validated module snapshots or verified
installation inventory. It may register a missing node, correct source-derived
lifecycle/update metadata, restore module registration/availability metadata and
acknowledge delivered durable revisions. Existing Graph node UIDs, relationship
UIDs and original creation times are preserved. Relationships are never silently
removed, recreated or restored by entity repair.

Before the first persistent change, repair creates a unique private verified
SQLite Graph backup. A module database must also be backed up before repair
acknowledges its outbox; an adapter lacking safe backup/acknowledgement support
cannot have those pending revisions drained by maintenance. Backups are retained
on failure and reported to the caller. They contain private historical data and
need the same filesystem protection as the live databases. Repair does not
automatically expire backups.

Repair is deterministic for an unchanged source and Graph snapshot, and repeat
application is idempotent. New registrations receive a UID once; retries use
that same logical identity. Dry-run writes no database or backup. An error or
manual-only issue is not permission for a destructive fallback. Unsupported
schema, corruption, duplicate/conflicting identity and missing authoritative
records require investigation rather than deletion. Reported skipped actions
remain unresolved; successful actions do not certify the whole workspace.

`--apply` is explicit CLI authorization for non-destructive maintenance. It is
not a security boundary against an agent or process with unrestricted shell
access under the database owner's operating-system identity. No CLI password or
claim of protection against direct file writes is added.

## Interrupted synchronization

The existing durable module outbox is reused. Domain changes and revision tokens
commit together in the owning database. Graph commits before conditional source
acknowledgement. Revision tokens are delivery markers, not complete domain-event
history; synchronization reads the current authoritative entity state.

| Interruption | Expected state and recovery |
| --- | --- |
| Before module commit | Domain write and marker roll back together |
| After module commit, before Graph registration | Source remains committed; reconciliation finds a missing/stale node and a pending revision |
| During Graph transaction | That Graph transaction rolls back; source markers remain |
| After Graph commit, before acknowledgement | Graph may already be correct; replay reuses its UID and acknowledges only captured revisions |
| During acknowledgement | SQLite transaction recovery preserves or removes tokens; retry remains idempotent |
| Between modules during repair | Earlier commits may persist; reported partial results and retained backups allow inspection and safe retry |
| After an older module restore without events | Full authoritative comparison still detects missing/stale Graph registrations |
| Module database missing or invalid | Domain consistency cannot be established; no empty-snapshot inference or destructive repair |

There is no atomic transaction across independent SQLite databases or across all
modules. Cooperating CLI commands use the workspace lock; arbitrary external
writers are outside that coordination. Do not repeat a successful domain create
merely because Graph delivery failed: the existing `graph_sync_pending` response
states that the source write committed. Diagnose/recover delivery instead.

`graph sync` remains the existing explicit synchronization/upgrade command. Its
historical complete-snapshot policy may mark missing source identities
`unavailable`, retaining nodes and relationships. New controlled repair does not
make that inference for missing authoritative entities. Do not confuse sync's
existing write behavior with read-only `graph reconcile`.

## Module lifecycle and restoration

Uninstall preserves the owning database, Graph nodes and relationships and marks
the module's Graph registrations unavailable. Inventory checks exclude a disabled
or incomplete module immediately even if interrupted uninstall left stored
metadata stale. Repair can align availability metadata with verified inventory;
it cannot recreate a missing domain database or authorize module installation.

Reinstall/upgrade uses the shared installation authorization and migration gate.
With preserved data, authoritative synchronization restores active versus
soft-deleted node state and reuses original entity/node identities. Links remain
retained and become usable only when their endpoints and own lifecycle permit.
Restoring source backups may require full reconciliation even with an empty
outbox. Do not copy a Graph database from another workspace: metadata binds it to
its original registered workspace and owner.

## Permanent soft-delete contract

Every ordinary `delete` of a persistent Graph-participating entity means soft
deletion. It preserves the module UID, Graph node UID, relationships, recovery
capability and historical context. Contacts retains its existing **y/yes**
confirmation; it is not changed to `DELETE`. Module uninstall retains its own
existing confirmation convention.

Normal context/relationship queries exclude unavailable or inactive entities.
Explicit historical inspection labels retained inactive/deleted data; it does
not claim that the domain entity is usable. Source restore retains the same
node and links; it does not restore a relationship explicitly soft-deleted by
the user. Trash retention remains **indefinite**, with no automatic cleanup.

Permanent deletion and password authentication are not executable in 0.4.4.
See [the proposed administrative purge design](PURGE_DESIGN.md).
