# A3 persistent MCP workspace bindings

For the primary manual setup workflow, see the [MCP integration guide](MCP_INTEGRATION.md).

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Original task branch: `feature/a3-persistent-mcp-bindings`. The owner authorized
integration of `506f18b` into `develop` on 2026-12-01. Independent VM/model and
Hermes acceptance remains deferred until
consolidated pre-Alpha acceptance. [ARCH-1](ARCH1_BASELINE.md) remains frozen.

## Trusted administration

Use the shared installed `cerebro` launcher. No agent tool can administer
bindings or select a workspace. Names are administrative lookup aliases only.
Creation and update require an explicit registered directory or workspace name/UUID,
a client profile label, a module selection and `--yes` (`-y`). No prompt, directory
selection, CLI activation or discovery authorizes a grant.

```sh
cerebro mcp binding create --workspace Personal --client-profile generic:personal --module notes --yes
cerebro mcp binding list
cerebro mcp binding show BINDING_UUID
cerebro mcp config --binding BINDING_UUID
cerebro mcp serve --binding BINDING_UUID
```

New client exports use the server key `cerebro`. Existing client configs keep
working through the legacy launcher. Use distinct keys in the client config when
adding multiple bindings to one client.

Use `--directory /canonical/workspace` instead of `--workspace` for an explicit
registered directory. `--module NAME` is repeatable. `--module all` alone snapshots
all currently available installed modules into a concrete list, including modules
without MCP operations; it never persists a wildcard. An explicit unavailable,
disabled, uninstalled or unknown module fails. Only existing registered native
operations are exposed. A3 adds no domain tools.

The default grant permits reads. Add `--allow-write` when creating/updating a
binding to authorize writes. To change grants, supply the complete new policy:

```sh
cerebro mcp binding update BINDING_UUID --workspace Personal --client-profile generic:personal --module notes --module tasks --allow-write --yes
cerebro mcp binding revoke BINDING_UUID --yes
```

Update retains binding UUID, installation, workspace and client identity and
increments revision. Identity reassignment requires a new binding. Revocation
retains a permanent tombstone and increments revision once. See the
[stale binding procedure](MCP_INTEGRATION.md#revoke-a-stale-binding) for grants
issued by a different installation.
There is no automatic deletion, migration or grant inheritance.

If another enabled binding uses the same workspace UUID with a different client
profile, creation/update requires `--share` in addition to `--yes`. Sharing is an
explicit administration grant, including for read-only clients; it does not add
modules or effects. A profile label identifies the intended client configuration,
not an authenticated principal isolated from other processes with the same UID.

## Persistent storage and identity

`$XDG_CONFIG_HOME/cerebro/mcp/bindings.json` defaults to
`~/.config/cerebro/mcp/bindings.json`. Empty XDG values use the default. Relative,
noncanonical and symlinked configuration paths fail. Store directories are owned
and private (0700); files are owned, single-link private regular files (0600).
Reads never create the store. Schema 1 stores a versioned collection of records:

- `schema_version`, binding `id` (UUID) and monotonic `revision`.
- `installation`: canonical `prefix` and stable `id` (UUID). The UUID is derived
  from canonical prefix, owner and the validated installation receipt's device
  and inode. Normal upgrades/rollback retain the receipt; replacing it or moving
  an installation requires explicitly creating new bindings.
- `workspace_uuid`, expected canonical `workspace_path`, `owner_uid`.
- `client_profile`, concrete sorted `modules`, explicit sorted `effects`.
- `state`: `enabled` or `revoked`; explicit `sharing_authorized` boolean.

Unknown schemas, malformed grants, unsafe storage and identity mismatches fail
closed, without repair or fallback. The store uses the existing descriptor-based
private file publication and bounded locking primitives. Publication failure
restores the prior snapshot when possible; failed restoration reports
`binding_recovery_required` and requires inspection before retry.

## Process and operation authorization

`mcp serve --binding UUID` validates exactly that persistent identity; it never
uses active CLI state, CWD, last-use state, implicit workspace or agent arguments.
The managed installation's legacy workspace need not exist for this mode.
The process snapshots its binding. Every tools/list and tools/call revalidates
store contents, installation identity, revision/state, workspace path, UUID and
owner. Restart reads the current explicitly authorized revision. Renaming a registry
alias and changing CLI activation do not alter an existing binding.

The configuration lock precedes the workspace lock and remains held across each
request. Requests are serialized off the protocol loop. An in-flight operation
completes before a successful administrative update/revocation; subsequent calls
from the old process return a sanitized `binding_invalid` rejection. Discovery
fails as an MCP protocol error. Long operations can cause bounded administration
lock timeouts; inspect state and retry administration explicitly. Uncertain writes
are never retried or abandoned automatically.

Transport is read-only unless `--allow-write` is supplied, even for a writable
binding. A transport write request against a read-only binding fails at startup.
Transport `--module` selections must be subsets of persistent grants; omitted or
`all` uses the saved list. Transport options never expand permissions.

Availability is rechecked on discovery and direct calls. Disabled/unavailable
modules expose no operations and direct calls are rejected with `unknown_tool`.
Installing or re-enabling modules never adds a grant. Engine argument validation,
effect checks and domain authorization/errors retain their existing contracts.

Existing Graph-wide operations (`cerebro_companies_relationships`,
`cerebro_companies_relate`, `cerebro_context_contacts`, `cerebro_timeline_context`)
can access arbitrary module endpoints. For persistent bindings they additionally
require every currently available workspace module in the effective module grant;
otherwise they are omitted/rejected. This conservative adapter policy prevents
cross-module access through a partial grant without changing Graph Protocol or
domain behavior. Disable/enable or installation may narrow their availability;
expanding a saved grant always needs an explicit update.

## Generic configuration and compatibility

`mcp config --binding UUID` returns a CLI JSON success envelope with `data`
containing generic `mcpServers` JSON. It includes the managed launcher, binding
UUID, explicit transport write option when authorized and `XDG_CONFIG_HOME`.
Use the value under `data` with a compatible MCP client. The command never edits
a client file or claims Hermes format compatibility. Re-generate configuration
and restart after administration changes; old processes cannot use a new revision.

Existing `mcp serve` without `--binding` retains its explicit managed installation
destination and existing effect/module behavior. It is not converted to a persistent
binding and never follows CLI activation. Native Tools, managed integration
destinations, standalone CLI/import/export/skills, stdio envelopes and Graph
Protocol 1.0.0 are preserved. No silent migration occurs. A4–A6, automatic Hermes
configuration, installer consolidation and Native Tools removal are excluded.

Local evidence and installed verification: [A3 report](testing/A3_IMPLEMENTATION_REPORT.md).
