# Connect an MCP client to Cerebro

Manual configuration is the primary integration method. Install Cerebro with
the [verified offline installer](INSTALLATION_A5.md), then run the commands
below as the Unix user who owns the installation and workspace. Use any MCP
client that can launch a local stdio server. The client starts Cerebro as a
subprocess and exchanges MCP messages over stdin and stdout. The connection
needs no listening port. Cerebro checks the saved binding before startup and
rechecks authorization on tool discovery and calls.

## Select a workspace and authorize a binding

Use `cerebro workspace list --json` to find an existing workspace. To create one,
run this from an owner-controlled directory with an unused name and destination.

```sh
cerebro workspace create Demo --directory "$PWD/demo-workspace" --yes
```

Inspect the modules and authorize read-only Notes access for this client profile.
Use the workspace name or UUID with `--workspace`, or substitute
`--directory /absolute/registered/workspace`. The profile label records the
intended client and does not authenticate or isolate processes sharing a Unix UID.

```sh
cerebro -w Demo modules list --json
cerebro mcp binding create --workspace Demo --client-profile manual:demo --module notes --yes
cerebro mcp binding list
cerebro mcp binding show BINDING_UUID
cerebro mcp config --binding BINDING_UUID
```

Replace `BINDING_UUID` with the creation response's `data.id`. Inspect the
workspace, installation, modules, effects and state before copying the export.
Creation authorizes access. Creation and export neither edit client files nor
configure or start a client. Hermes is optional.

Repeat `--module` to grant several installed, enabled modules. Use `--module all`
alone to snapshot the current set. Grant writes with `--allow-write --yes` only
when needed. The export then includes `--allow-write` in the transport arguments.
A writable binding started without that argument serves reads only. A read-only
binding rejects a transport that requests writes.

## Merge into a generic JSON client configuration

The CLI returns a JSON envelope. Clients using the `mcpServers` format take the
object under `data`. Add its `cerebro` entry to your existing `mcpServers` map,
preserving all other entries and top-level settings. Create the map if absent.
If the key is already occupied, choose a unique key or replace only the entry
you intend to update. Follow your client's format when it uses a different schema.

This successful read-only export came from a disposable local verification.
The scratch path has been shortened for readability.

```json
{
  "status": "success",
  "data": {
    "mcpServers": {
      "cerebro": {
        "command": "/tmp/cerebro-mcp-check/managed/bin/cerebro",
        "args": [
          "mcp",
          "serve",
          "--binding",
          "59dd2841-1e92-4a45-9132-c05158d92e74"
        ],
        "env": {
          "XDG_CONFIG_HOME": "/tmp/cerebro-mcp-check/xdg_config_home"
        }
      }
    }
  }
}
```

Copy your own export verbatim for the absolute executable, argument list and
`XDG_CONFIG_HOME`. Each argument is a separate item. If the owner's workspace
registry uses a custom `XDG_STATE_HOME`, ensure the launched process receives the
same absolute value. Add it to the client entry's `env` when the client does not
inherit it. With default paths, the process needs the same owner's `HOME`.
Start the client under that owner and preserve access to the workspace and the
private Cerebro registries.

For multiple agents, authorize a separate binding for each explicit workspace
and use the corresponding export in each agent's client. Within one client,
give each binding its own server key, for example `cerebro-personal` and
`cerebro-office`, and keep each binding UUID with its own arguments. Two
different profile labels sharing a workspace require deliberate `--share`
authorization. Changing the CLI's active workspace has no effect on a binding.

## Configure Hermes manually

Use the same binding and exported values. In the intended Hermes profile's
`config.yaml`, use the YAML key `mcp_servers` instead of the JSON key
`mcpServers`. The standard file locations are `~/.hermes/config.yaml` for the
default profile and `~/.hermes/profiles/PROFILE_NAME/config.yaml` for named
profiles. Back up the file and add the new server entry under the existing
`mcp_servers` mapping. Preserve unrelated servers and settings and keep a single
`mcp_servers` key. Use a distinct server name for each binding.

```yaml
mcp_servers:
  other:
    command: /unrelated
  cerebro:
    command: /tmp/cerebro-mcp-check/managed/bin/cerebro
    args:
      - mcp
      - serve
      - --binding
      - 59dd2841-1e92-4a45-9132-c05158d92e74
    env:
      XDG_CONFIG_HOME: /tmp/cerebro-mcp-check/xdg_config_home
      XDG_STATE_HOME: /tmp/cerebro-mcp-check/xdg_state_home
```

The example keeps an existing `other` entry. Copy the actual values from your
own export, including the write argument when authorized and the state directory
when required. Restart the intended Hermes profile and check discovery as below.
The separate Native Tools integration is optional.

### Optional managed Hermes setup

For an existing Hermes profile with a supported local file-backed configuration,
Cerebro can create a binding and maintain its own YAML entry. Use this as an
alternative to the manual setup for that profile. Run the install command
without `--yes` to see the plan, then explicitly authorize the displayed grant.

```sh
cerebro mcp install --profile PROFILE_NAME --workspace Demo --module notes
cerebro mcp install --profile PROFILE_NAME --workspace Demo --module notes --yes
cerebro mcp status --profile PROFILE_NAME
cerebro mcp update --profile PROFILE_NAME --workspace Demo --module notes --yes
cerebro mcp uninstall --profile PROFILE_NAME --yes
```

Replace `PROFILE_NAME` with the exact profile name, or `default` for the
default profile. The managed commands preserve unrelated entries and keep a
backup before changing the file. Use the [managed Hermes guide](HERMES_MCP_A4.md)
for supported YAML and profiles, recovery, and conflict handling.

## Verify the connection

Start or reload the configured client. Check that the server initializes and
the client's MCP tool list includes `cerebro_notes_search` for the Notes grant.
A read-only connection omits `cerebro_notes_create`. For a functional check in
the disposable Demo workspace, seed a note through the CLI.

```sh
cerebro -w Demo notes create --title "MCP connection check" --content "Synthetic"
```

Use the client's MCP tool interface to call `cerebro_notes_search` with
`{"query":"MCP connection check"}` and confirm that it finds the note in Demo.
If your client lacks a tool inspector, use a standard MCP stdio inspector or SDK
client with the same executable, arguments and environment. A terminal launch
of `mcp serve` waits for protocol messages and by itself does not verify discovery.

## Maintain bindings

Use `mcp binding list` and `mcp binding show BINDING_UUID` to check the saved
policy. An update replaces the complete module and effect policy. Repeat the
workspace and client profile that the binding already uses. For example, adding
Tasks and writes is an explicit expanded grant.

```sh
cerebro mcp binding update BINDING_UUID --workspace Demo --client-profile manual:demo --module notes --module tasks --allow-write --yes
cerebro mcp config --binding BINDING_UUID
cerebro mcp binding revoke BINDING_UUID --yes
```

Run revocation only when retiring the binding. For grant changes, merge the new
export into the client and restart it. A previous server process loses access
when its saved revision changes. Omit `--allow-write` in an update to remove
writes. Changing the workspace or client identity requires a new binding. Newly
installed modules require an explicit grant update, including for bindings
originally created with `--module all`. Verify the module is available first.
For managed Hermes entries, use `mcp update` with the complete intended grant.

To retire a manual entry, revoke its binding and remove only that entry from
the client configuration. Keep the revoked UUID retired and create a fresh
binding for any later connection. The current implementation permits an explicit
same-identity update to re-enable a revoked record. Terminal revocation is part
of the [proposed correction](#proposed-owner-workflow-for-stale-bindings).

## Application lifecycle

See [installation lifecycle commands](INSTALLATION_A5.md#upgrade-rollback-recovery-and-uninstall).
An in-place upgrade preserves the receipt and binding identity. Rollback
switches to a retained application release under the same installation, without
reverting grants or workspace schemas. Restart the client after changing releases
and verify discovery against the active release.

Application uninstall preserves workspaces, binding records and client
configuration. Stop the client first. For permanent removal, revoke the
installation's bindings while its launcher still works and remove the client
entries. For managed Hermes, use `mcp uninstall --profile PROFILE_NAME --yes`
before application uninstall to revoke that managed grant and remove its entry.

Reinstalling into an existing prefix can retain the receipt and identity.
A clean reinstallation that changes the validated receipt identity requires fresh
bindings, even at the same prefix. Inspect old records and grant each required
module and effect explicitly to new UUIDs. Re-export and replace the confirmed
obsolete client entry. A surviving old record may still count when the new
binding uses a different profile label. Use `--share` only when the owner
intends to authorize the sharing; it leaves the old record enabled.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Client cannot start the server | Check the exported absolute executable, individual arguments, installation status, owner and stdio support. Do not supply a shell command string as the executable. |
| Binding cannot be found | Check the UUID, Unix owner and `XDG_CONFIG_HOME`. |
| Workspace missing or identity mismatch | Check `HOME`, custom `XDG_STATE_HOME`, the registered path and workspace UUID. A replacement installation or workspace needs a fresh explicit binding. |
| Missing tools | Check installed and enabled modules, the saved grant, and whether the operation requires writes at both binding and transport. Some Graph tools also require all available modules to be granted. |
| `confirmation_required` or `sharing_authorization_required` | Review the complete grant and authorize it with `--yes`. For intentional cross-profile sharing, also use `--share`. |
| Discovery or calls fail after an update | Re-export, update the client entry and restart the client. A revoked binding needs a fresh UUID. |
| Managed setup rejects the entry or profile | Check the [managed configuration contract](HERMES_MCP_A4.md#supported-configuration-contract). A previous installation's profile registration can also block setup. |

Local verification used a disposable managed-launcher fixture and the MCP SDK
to initialize stdio, list tools and call Notes with both the generic export
and the connection fields from manually merged YAML. This check did not run
the Hermes application or a VM installation.

See [binding authorization and runtime checks](WORKSPACES_A3.md) and
[stdio behavior](MCP_STDIO_NG911.md) for the underlying contracts.

## Proposed owner workflow for stale bindings

The current CLI can list and show records from a previous installation, but
ordinary revoke rejects a different installation identity. Managed Hermes
install also rejects a stale profile registration. Removing an old YAML entry
alone does not clear that registration. For immediate manual use, authorize a
fresh binding and replace the old client entry after inspecting it. Retiring
the old authorization still requires its issuing installation to revoke it if
that installation remains usable.

The proposed correction requires separate owner approval:

1. Inspect the exact UUID with the existing `mcp binding show` command. Show the
   recorded installation prefix and ID, workspace, client label, and state in
   the confirmation plan.
2. Add an explicit owner-only stale-revocation option to the existing revoke
   command. Require the exact binding UUID, expected former installation ID and
   `--yes`. Under the existing private registry lock and validation, verify
   ownership and the expected identity, then allow only an enabled-to-revoked
   transition with a revision bump. Repeating it against the same revoked
   record should succeed without changing the record. Keep regular revocation
   and serving checks scoped to the installation as today.
3. Treat revoked records as terminal for generic updates and managed setup.
   Managed setup should require a fresh binding UUID and explicit module/effect
   authorization after revocation. The owner can back up the YAML and remove
   only the confirmed stale server entry before running ordinary managed
   install again. Preserve existing conflict checks for edited or ambiguous
   entries. The revoke operation itself never edits YAML or transfers grants.
