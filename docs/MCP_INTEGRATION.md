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
For managed Hermes entries, an ordinary `mcp update` without scope options
keeps the binding ID, revision, selected modules, effects and sharing decision.
Supply an explicit module selection and intended effects/sharing to change scope.
`organizations` selects the stable `companies` grant. Reading a branch also
requires `places`; reading employment also requires `contacts`.

To retire a manual entry, revoke its binding and remove only that entry from
the client configuration. Revocation is permanent. Create a fresh binding for any later connection.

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
obsolete client entry. Use the [stale binding procedure](#revoke-a-stale-binding) to retire obsolete
authorizations before creating replacement bindings.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Client cannot start the server | Check the exported absolute executable, individual arguments, installation status, owner and stdio support. Do not supply a shell command string as the executable. |
| Binding cannot be found | Check the UUID, Unix owner and `XDG_CONFIG_HOME`. |
| Workspace missing or identity mismatch | Check `HOME`, custom `XDG_STATE_HOME`, the registered path and workspace UUID. A replacement installation or workspace needs a fresh explicit binding. |
| Missing tools | Check installed and enabled modules, the saved grant, and whether the operation requires writes at both binding and transport. Some Graph tools also require all available modules to be granted. |
| `confirmation_required` or `sharing_authorization_required` | Review the complete grant and authorize it with `--yes`. For intentional cross-profile sharing, also use `--share`. |
| Discovery or calls fail after an update | Re-export, update the client entry and restart the client. A revoked binding needs a fresh UUID. |
| Managed setup rejects the entry or profile | Check the [managed configuration contract](HERMES_MCP_A4.md#supported-configuration-contract) and [retire the stale binding](#revoke-a-stale-binding) if applicable. |
| Stale revocation returns `binding_mismatch` | Inspect the exact binding UUID again. Copy its recorded `installation.id`, not the workspace UUID or current installation ID. For a binding owned by the current installation, use ordinary revoke. |

Local verification used a disposable managed-launcher fixture and the MCP SDK
to initialize stdio, list tools and call Notes with both the generic export
and the connection fields from manually merged YAML. This check did not run
the Hermes application or a VM installation.

See [binding authorization and runtime checks](WORKSPACES_A3.md) and
[stdio behavior](MCP_STDIO_NG911.md) for the underlying contracts.

## Revoke a stale binding

`mcp binding list` and `mcp binding show` report `status` in addition to the saved
`state`. `active` means enabled for the current installation, `revoked` means
permanently retired, and `stale` means enabled for a different installation
identity. Status describes the authorization record. A different installation
might still be usable, and an active record still needs a valid workspace.

Use the exact obsolete binding UUID and the `installation.id` from its saved
record. Confirm the installation prefix, workspace and client label before
revoking. The first revoke command prints the plan and requires confirmation.

```sh
cerebro mcp binding show BINDING_UUID
cerebro mcp binding revoke BINDING_UUID --expected-installation-id OLD_INSTALLATION_UUID
cerebro mcp binding revoke BINDING_UUID --expected-installation-id OLD_INSTALLATION_UUID --yes
```

Cerebro validates the current installation and the same Unix owner's private
registry. The supplied installation ID must match the obsolete record exactly.
Repeating the confirmed command for that record retains the same revoked
revision. The command changes only the selected authorization.

Create a fresh binding with explicit modules and `--yes`. Read-only is the
default. Add `--allow-write` only to authorize writes. Export and merge the new
entry, then restart the client and verify discovery. For optional managed
Hermes setup, back up its YAML and remove only the confirmed obsolete server
entry before running `mcp install` with an explicit `--module` selection and
`--yes`. The rest of the profile stays intact.

A rollback to application code that predates permanent revocation also restores
that code's earlier admin behavior. Continue to treat revoked UUIDs as retired.
