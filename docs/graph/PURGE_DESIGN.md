# Permanent deletion architecture

**PROPOSED — NOT IMPLEMENTED**

This document describes a future administrative facility. Cerebro 0.4.4 exposes
no public purge command, permanent-delete behavior, password authentication or
automatic Trash cleanup. Ordinary `delete` always means recoverable soft delete;
Trash retention remains indefinite. This proposal does not start Universal Module
Protocol v1 or authorize implementation.

## Command and ownership proposal

Proposed syntax, deliberately unavailable in this release:

```text
cerebro contacts purge <local_id> --plan
cerebro admin purge approve <operation_uid>
cerebro contacts purge <local_id> --authorization <short_lived_capability>
cerebro admin purge recover <operation_uid>
```

The module remains the owner of its domain records. Cerebro Core coordinates a
workspace-scoped administrative operation across the owning module, Graph,
dependent module references and future derived stores. Graph must remove or
appropriately anonymize affected nodes and relationships according to the
approved plan; it must not leave identity or cached private data accessible by
normal queries. It cannot independently delete another module's domain record.

The plan identifies stable entity/node identities, affected relationships,
dependent records, derived indexes, retention obligations and backups. Local IDs
alone cannot authorize execution because restore/reuse could change their
meaning. Approval binds a digest of the complete plan and source revisions.

## Administrative authorization boundary

An AI agent may request a plan but cannot independently authorize permanent
deletion. The human owner approves the exact operation through an independently
protected administrative channel. A future implementation needs separate OS
permissions or a privileged execution service/helper whose authority is absent
from the agent runtime. Agent capabilities must exclude direct write access to
protected live data, administrative credentials and approval state.

Use a short-lived, single-operation capability bound to owner, canonical
workspace identity, plan digest, entity UIDs, expiry and nonce. Revalidate source
revisions and dependencies at execution. Changes invalidate approval and require
a new plan. Protect approval transport/state against replay and scope expansion.
The CLI must not accept a plaintext password as a substitute for this boundary;
no plaintext passwords should be stored. An interactive prompt or password
check cannot secure files against unrestricted same-owner shell access.

Authorization, denial, expiry and recovery must be auditable. Human approval
must remain distinguishable from an agent's request or execution attempt.

## Proposed state machine and coordination

| State | Meaning |
| --- | --- |
| planned | Read-only dependency inventory and revision-bound plan exist |
| awaiting_approval | Explicit human approval is required |
| authorized | Valid short-lived scoped capability exists; execution has not started |
| prepared | Verified backups, durable intent and participant readiness recorded |
| quarantined | Normal queries deny access to every affected identity/store |
| applying | Participant deletion/anonymization steps execute idempotently |
| recovery_required | An interruption or conflict prevents completion; access remains denied |
| completed | All required stores and normal-query surfaces verified |
| rejected / expired | Authorization cannot execute; no deletion is permitted |

Core would maintain a durable administrative intent ledger with operation UID,
approved scope, per-participant revisions and completion checkpoints. Every
participant must support idempotent prepare/apply/verify steps keyed by operation
UID. Write intent and verified backups before changing live stores. Quarantine
the approved scope before partial removal so normal queries cannot leak stale
data from a participant that has not finished.

Independent SQLite files are not one atomic transaction. Recovery resumes from
durable checkpoints, revalidates scope and completes the approved operation;
it never broadens the plan. If safe continuation is impossible, preserve the
quarantine and require human administrative intervention. Compensating restore
is a separately approved action that may reintroduce private data; do not silently
restore one participant while others remain deleted. Restoring an older backup
must consult the purge ledger and reapply completed erasure/quarantine policies
before normal access resumes.

## Retention and privacy

The approved scope must cover module data and Trash, Graph identities, labels and
relationships, audit records, durable event histories/outboxes, exports, caches,
logs and any future embeddings/search indexes. Explicitly distinguish deletion,
irreversible anonymization and legally/operationally retained records. A digest
or opaque UID may still be identifying and requires review.

Verified backups help recovery but retain old private data. Define a retention
schedule, access restrictions and erasure or cryptographic-erasure policy before
promising permanent removal. Immutable/offline media and user-controlled exports
may prevent immediate erasure; disclose this scope rather than claiming global
deletion. SQLite row removal alone does not prove physical erasure of free pages,
journals, filesystem snapshots or storage-device history. Any secure-erasure
claim needs a separate validated storage policy.

Audit records should contain minimal operation metadata, approved plan digest,
authorizer identity, participant results and timestamps, not copied domain
content. Protect integrity/access and define retention. Completion requires
verification that ordinary queries cannot discover stale private information;
physical media and retained backups have separately reported retention status.

## Required verification before implementation

- Reject missing, expired, replayed, wrong-workspace or scope-expanded approval;
  demonstrate that an agent cannot issue its own capability or bypass OS controls.
- Preserve ordinary soft-delete/restore behavior and indefinite Trash retention.
- Verify dependencies and conflicts, stable identity binding, graph cleanup and
  privacy across module records, links, caches, histories and derived indexes.
- Inject failures at every participant/checkpoint, including power loss after
  intent, quarantine, deletion and acknowledgement; repeated recovery must be
  idempotent and never expose partially purged data through normal queries.
- Verify backup failure refusal, controlled restoration, old-backup resurrection
  prevention, audit completeness and multi-workspace isolation.
- Test retained/anonymized data policies and explicit limits of physical erasure.

These are future acceptance conditions, not claims about implemented 0.4.4
security or deletion capabilities.
