# NG6.2.1 zero-configuration Hermes profile integration

## Confirmed scenario and cause

The owner functionally accepted NG6.2 Tasks and Calendar within the verified VM
scenario. This does not certify every domain path or NG6.2.1 VM acceptance.

Reported Hermes runtime: stable 0.22.2 (2026.9.24), Git commit `d923a5eb487a`,
Git installation, Python 3.14.7, profile `cerebro_next`. Engine and Plugin Doctor
both expose 84 tools. Normal launch is `hermes -p cerebro_next chat`.
`--toolsets cerebro-tasks,cerebro-calendar` makes the missing groups available.
The supplied effective configuration contains:

```yaml
toolsets: null
platform_toolsets:
  cli: [cerebro-notes, file, terminal, cerebro-companies]
known_plugin_toolsets:
  cli: [a2a]
agent:
  disabled_toolsets: null
plugins:
  enabled: [cerebro-notes]
  disabled: []
```

The integration installed/registered tools without synchronizing the CLI session
selection. Doctor registration and toolset UI enablement do not prove that a
normal session selected those tools. The saved CLI selection names only two
Cerebro groups. The explicit launch flag bypasses normal selection.

Upstream's [CLI selection](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a/cli.py)
uses the platform resolver when no toolsets are specified.
The [resolver](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a/hermes_cli/tools_config.py)
passes through explicit names and can automatically enable newly discovered
plugin keys. `known_plugin_toolsets` records previously offered keys to distinguish
new plugins from intentional exclusions; it is not an enable list. Therefore its
`[a2a]` value alone does not disable Cerebro. A fully discovered live registry may
already add new groups, whereas startup's
[nonblocking plugin-key snapshot](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a/hermes_cli/plugins.py)
can be stale. The exact VM snapshot/timing was not captured; it is not claimed
as independently reproduced. The confirmed adapter defect is the unsynchronized
session selection. Explicitly persisting selected names removes that dependency.

## Public CLI investigation

| Hermes interface | Decision for generated offline plugins |
| --- | --- |
| `plugins install SOURCE` | Supports catalog/Git sources; even `file://` is cloned as Git. The generated wheel assets are a directory, not a separate Git repository. Keep the existing bounded file publisher; do not create a repo or fetch code. |
| `plugins enable cerebro-notes` | Use for activation after publishing the generated manifest and binding. No extra capabilities or tool override are requested. |
| `plugins doctor PATH` | Use automatically to verify plugin registration after install/update, and through the existing Doctor command. |
| `tools enable ... --platform cli` | Not suitable for a bounded merge: it re-resolves/saves the full platform selection, records known plugin/builtin toolsets and reconciles suppressions. Those unrelated decisions must survive. |
| `config get/set/unset` | Public narrow fallback for CLI selection and exact ownership cleanup/compensation. No direct YAML writes. |

Evidence: the pinned
[Git-source resolver and activation](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a/hermes_cli/plugins_cmd.py),
[install command](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/hermes_cli/plugins_cmd_install.py),
and [tools enable implementation](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a/hermes_cli/tools_config_mcp.py).
`tools enable` delegates saving to the resolver linked above. A local directory
install/register command is not exposed by the inspected public interface.
Registration is performed by Hermes discovery, not a parallel Cerebro mechanism.
Activation runs noninteractively with `UV_OFFLINE=1` and `PIP_NO_INDEX=1`; missing
Hermes dependency environments are reported rather than bootstrapped or bypassed.
The generated plugin declares no Python dependencies or privileged capabilities.

## Adapter behavior

Profile install and update synchronize selected registry-derived group names as
`cerebro-<group-with-hyphens>` into `platform_toolsets.cli`, keeping unrelated
entries and their order, including `file`, `terminal` and other plugin toolsets.
They activate this plugin with `hermes -p PROFILE plugins enable cerebro-notes`
when necessary and run `plugins doctor GENERATED_PATH` automatically. No launch flags or
separate activation confirmation are needed. Start a fresh profile session.

The adapter uses the official [configuration API](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a/hermes_cli/config.py):
`hermes -p PROFILE config get KEY --json`, `config set KEY JSON_VALUE`, and
`config unset KEY`. Plugin enablement uses the dedicated activation command;
cleanup/rollback use the narrow config API because `plugins disable` adds an
intentional deny entry and `plugins remove` also deletes plugin settings. Reads are bounded to the two owned fields plus the plugin
and agent disable lists. CLI-selection writes are read back and verified; successful process
exit alone is insufficient. No YAML parser, Hermes Python dependency, external
service, domain change or direct configuration-file writer is introduced.
Hermes may normalize configuration formatting through its own writer.

`known_plugin_toolsets`, top-level `toolsets`, model/provider configuration,
other platforms, other plugins' configuration, and native effect grants are not
edited. Explicit Cerebro plugin/toolset disables block installation/update with
an error; they are never silently cleared. Read-only remains the default and
updates preserve grants unless the operator explicitly changes them.

`--groups all` (also the initial default and selecting all in the menu) is
remembered in the managed receipt. Subsequent updates rediscover the current
registry, including future groups. Explicit subsets remain fixed. Older receipts
lack selection intent and preserve their explicit binding until `--groups all`
is supplied. Newly required workspace modules still use the existing approval
gate: group selection never authorizes module installation or write effects.

The receipt records original/applied runtime values and owned additions.
Unselected additions owned by Cerebro are removed on update. Uninstall restores
original runtime values if still unchanged, or removes only owned additions from
subsequently edited lists. Pre-existing Cerebro entries and unrelated edits
survive. Null and absent CLI values both mean defaults; a managed null field is
restored by unsetting it because Hermes rejects null writes to list-typed fields.
An initially absent CLI selection retains the `hermes-cli` default composite;
an explicitly empty selection gains only the chosen Cerebro groups.

Profile paths come from verified Hermes profile status, never a fixed user home.
The supported version remains 0.22.2. Missing Hermes, incompatible config APIs,
malformed selection values, unsafe paths, explicit disables and rejected or
nonpersistent writes fail clearly. Staged plugin publication and runtime field
writes compensate on ordinary failures; concurrent changes are detected and
preserved. Incomplete compensation is reported for operator inspection. Power
loss, process termination and hostile same-UID races are not atomic transactions;
private backups and the managed receipt support recovery.

Zero-configuration applies to profile installations. Existing project-file
staging remains available without changing global configuration. Its result
reports `runtime_ready=false` and `runtime_scope=project_staging_only`; Hermes
requires explicit per-session project trust. This phase does not bypass that
boundary or add Docker, MCP, schedulers or domain modules.

Status checks runtime readiness as well as the binding. Doctor rejects a stale
runtime selection before its usual manifest/module/Plugin Doctor checks. Neither
command certifies local-model behavior; see the exact
[VM acceptance procedure](testing/NG621_REAL_TEST.txt).
