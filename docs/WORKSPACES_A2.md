# A2 workspace initialization and module availability

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
A2 remains on `feature/a2-module-lifecycle`; develop integration requires owner
authorization. Independent VM/model and Hermes acceptance is deferred to the
consolidated pre-Alpha phase. No A3–A6 behavior is included.

## New and existing workspaces

`cerebro workspace create NAME --yes` creates a registration and initializes and
enables this explicit production set: assets, bills, calendar, companies, contacts,
learning, links, notes, projects, shopping and tasks. Graph is shared workspace
infrastructure, initialized through the existing module adapters. Timeline remains
available through explicit installation and its existing CLI; it is not a default.
No test module is added to the production set. CLI activation remains separate.

A fresh Next installation initializes its new managed workspace before activating
the candidate. A private, root-bound installation intent records pending/complete
state so installation retry can finish the same workspace. An installation created
before A2 has no intent and never acquires default modules during upgrade. A
completed intent does not reinitialize missing or uninstalled modules on upgrade,
rollback or reinstall. The installer and workspace retain their existing paths.

`workspace register NAME -d DIRECTORY --yes` only names/registers an existing
directory; it preserves A1 behavior and does not initialize missing modules.
Existing `modules install MODULE` and `modules uninstall MODULE` contracts remain
available, including the shared registration confirmation gate and preservation of
user data. Installing one module does not implicitly install the production set.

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
corrupt data and unknown schema fail closed and require diagnosis. Retained
SQLite journals may require explicit module installation for recovery. There is
no automatic deletion of interrupted staging artifacts.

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

Default initialization and enable do not authorize schema migration or automatic
storage repair. Supported older storage returns `migration_required` or the
existing module-specific upgrade/schema error with an explicit installation
instruction. Graph upgrades remain explicit `graph sync` operations. Existing
`modules install MODULE` remains the authorized module migration/recovery entry
point and preserves its current backups and validation. After inspecting the
reported requirement and completing that explicit operation, retry initialization
or enable. Application upgrades alone do not migrate or initialize workspace data.
Graph Protocol remains **1.0.0**.
