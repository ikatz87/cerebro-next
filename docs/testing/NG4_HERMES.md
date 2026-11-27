# Cerebro native tools in Hermes

The production registry currently publishes the Notes group and its existing
create, get, search and update operations. Each operation defines its public
name, effect, input schema and trusted Python handler. Group metadata supplies
a stable ID and a description. Register the group and operations in the
composition in `cerebro/native_tools.py`. Discovery is ordered by group ID and
tool name. Use the existing domain services and never use a model argument as
a filesystem path, command or code.

## Hermes v0.22.2

Hermes calls the plugin's `register(ctx)` when loading it. The plugin reads
the bound installation's registry once and passes each function schema to
`ctx.register_tool` with its own group toolset. Hermes resolves those
registry-backed toolsets natively. The plugin needs no static tool list,
separate discovery tool or Hermes changes. The operator chooses Cerebro groups
in the binding and can further narrow the session using Hermes toolsets.

- [Plugin registration API in v0.22.2](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/hermes_cli/plugins.py#L420-L462)
- [Toolset resolution in v0.22.2](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/toolsets.py#L259-L295)
- [Toolset configuration in v0.22.2](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/website/docs/reference/toolsets-reference.md)

## Migrate the dedicated Next profile

1. Transfer and install the verified NG4 package using [Next delivery](NEXT_DELIVERY.md).
   The previous plugin continues to use the legacy bridge until migration.
2. Stop the Hermes processes serving the dedicated Next profile. Verify the
   profile home with `hermes -p cerebro_next profile`. In that home, back up
   `plugins/cerebro-notes/` to a private location outside all plugin discovery
   directories. Keep the original `binding.json` with the backup.
3. Replace `plugin.yaml` and `__init__.py` in the existing
   `plugins/cerebro-notes/` directory with the files from the candidate's
   `hermes/cerebro-notes/` directory. Keep the same directory and plugin ID.
   For a fresh installation, create that directory with mode `0700`.
4. In the profile-local `binding.json`, add `"groups": ["notes"]`. Preserve
   the canonical installation prefix and existing effect grants. For a fresh
   installation, the following example authorizes reads. Use private file
   permissions and add `"write"` only when explicitly authorized.

```json
{
  "install_prefix": "/home/ilija/profiles/ilija/cerebro_next/testing/install",
  "groups": ["notes"],
  "allowed_effects": ["read"]
}
```

5. If the plugin was disabled or is new, run
   `hermes -p cerebro_next plugins enable cerebro-notes`. Restart the dedicated
   profile and verify it loads one plugin and four Notes tools. For a session
   limited to this toolset, use
   `hermes -p cerebro_next chat --toolsets cerebro-notes`. The Notes toolset
   and model-facing tool names retain their original names.

For a rollback to a candidate before NG4, stop the dedicated profile and
restore both plugin files and its original binding from the private backup.
The old plugin works with both NG3 and NG4. A migrated plugin cannot load
against candidates that lack the generic bridge. Leave other profiles alone.

## JSON transport

The plugin runs the managed `bin/cerebro-next native-tools` launcher from the
configured prefix. The launcher chooses the active isolated interpreter and
validates the installation's workspace binding. The subprocess has a minimal
environment. It receives one JSON object over stdin and replies with one JSON
object. The operator's group and effect selections are command-line options
(`--group` and `--allow-effect`, each repeatable). Omitting groups selects all
registered groups for the trusted local host. Without effect grants all
execution is denied. The model supplies only operation arguments. The
following command displays the Notes schemas.

```sh
printf '%s\n' '{"protocol":1,"action":"discover"}' |
  cerebro-next native-tools --group notes
```

- Discovery uses `{"protocol": 1, "action": "discover"}`. Supply an optional
  `names` array to select exact operation names. The response contains groups,
  function schemas, effects and definition revisions.
- Execution uses `{"protocol": 1, "action": "execute", "name": "...", "revision": "...", "arguments": {}}`.
  Dispatch checks the group, operation and revision before the existing native
  engine validates arguments and authorizes the effect. Operation replies
  retain the NG1 `status`, `data` and `error` contract.

The launcher follows upgrades at the same prefix. Compatible definitions
continue to work with existing handlers. Restart the profile to discover
new tools or after a change to a tool's schema, effect or group. A stale
definition is rejected before execution. An ambiguous write result returns
`commit_unknown`. Check workspace state before deciding whether to submit a
new write. The plugin makes a single attempt per invocation.
