# Bind NG5 native tools to the dedicated Hermes profile

Use the installation from the [Next delivery guide](NEXT_DELIVERY.md).
The NG4 plugin and JSON bridge discover NG5 operations from the active
installation. Keep the plugin ID `cerebro-notes` and its existing
`__init__.py`. For a fresh installation, copy `hermes/cerebro-notes/`
from the bundle to the dedicated profile's private `plugins/` directory,
then create the local binding.

## Binding and generated manifest

Stop the dedicated profile and privately back up its plugin and binding.
Use `hermes -p cerebro_next profile` to confirm the profile home before
editing `plugins/cerebro-notes/binding.json`. The bundle includes
`hermes/cerebro-notes/binding.json.example`. A read-only binding for all three
production groups looks like this:

```json
{
  "install_prefix": "/home/ilija/profiles/ilija/cerebro_next/testing/install",
  "groups": ["notes", "learning", "projects"],
  "allowed_effects": ["read"]
}
```

Set mode `0600` on the binding. Use any nonempty subset of the three groups.
Add `"write"` only when the operator explicitly grants it. The grant applies
to the selected groups. Each is available as a separate Hermes toolset:
`cerebro-notes`, `cerebro-learning`, and `cerebro-projects`.

Hermes v0.22.2 Doctor compares literal names from `provides_tools` with the
names recorded during registration, in both directions. This accounts for the
four NG4 warnings. The supported manifest field accepts a list of names.
Generate that list for the installed binding from the active registry.
The generator runs discovery through the existing plugin registration entry
point and does not call any tool handlers. The plugin, bridge, schemas, and
authorization stay registry-driven. [Hermes Doctor comparison](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/hermes_cli/plugin_dev.py#L361-L393)

Set `profile_home` to the verified dedicated Hermes profile directory and
`bundle` to the verified NG5 bundle. Generate in a private temporary file and
replace the profile-local manifest only after successful discovery:

```sh
plugin="$profile_home/plugins/cerebro-notes"
manifest=$(mktemp "$plugin/.plugin.yaml.XXXXXX") || exit
if python3 -I "$bundle/hermes/render_manifest.py" "$plugin" > "$manifest"; then
  mv -- "$manifest" "$plugin/plugin.yaml"
else
  rm -- "$manifest"
  exit 1
fi
hermes -p cerebro_next plugins doctor "$plugin"
```

Use the candidate's `hermes/cerebro-notes/plugin.yaml` as the generation
template. Regenerate after changing the bound groups or activating a release
with a different registry. The generated names are diagnostic metadata.
Restart Hermes to load the current registry. Enable `cerebro-notes` in
the dedicated profile if it was disabled or newly installed. Use, for example,
`hermes -p cerebro_next chat --toolsets cerebro-learning` for a session
restricted to Learning.

Inspect registration directly through the managed launcher:

```sh
printf '%s\n' '{"protocol":1,"action":"discover"}' |
  cerebro-next native-tools --group learning
```

Replace `learning` with `notes` or `projects` to inspect another group.

If rolling back to NG4, select only `notes` in the binding and regenerate
for the active installation. For earlier releases follow the
[NG4 migration rollback procedure](NG4_HERMES.md#migrate-the-dedicated-next-profile).
