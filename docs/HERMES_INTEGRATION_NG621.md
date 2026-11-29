# NG6.2.1 zero-configuration Hermes profile integration

## Acceptance and maintenance boundary

NG6.2.1 is **ACCEPTED / FEATURE FROZEN** following owner-confirmed independent
VM functional acceptance of candidate `825c296`. The verified scope includes
argument-free interactive installation, automatic activation, normal Hermes
sessions without explicit toolsets, full current Registry coverage (84/84 native
tools), read/write operations, update/uninstall/reinstall, configuration cleanup,
preservation of unrelated settings, and persistent workspace data.
See [the acceptance record](testing/NG621_REAL_TEST.txt).

The **Tool Installation Manager** and **Hermes adapter** are **FEATURE FROZEN**:
only confirmed defects, security fixes and necessary compatibility maintenance
are permitted. The [Integration Lab](testing/HERMES_INTEGRATION_LAB.md) is
**MAINTENANCE ONLY**. MCP stdio integration is planned before NG6.3 and has not
started. This documentation update retains the accepted candidate without a
rebuild or application changes.

## Historical confirmed scenario and cause

The owner functionally accepted NG6.2 Tasks and Calendar within the verified VM
scenario. That earlier acceptance did not certify every domain path or NG6.2.1;
the subsequent NG6.2.1 acceptance is recorded above.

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
intentional deny entry and `plugins remove` requires an installed directory and
also deletes plugin settings. Install/update reads are bounded to two managed
fields plus the plugin and agent disable lists. CLI-selection writes are read back and verified; successful process
exit alone is insufficient. No YAML parser, Hermes Python dependency, external
service, domain change or direct configuration-file writer is introduced.
Hermes may normalize configuration formatting through its own writer.

Install/update preserve `known_plugin_toolsets`, top-level `toolsets`, model/
provider configuration, other platforms, other plugins' configuration and native
effect grants. Explicit uninstall removes only identified integration names from
toolset lists across platforms; it never inspects or edits model/provider values. Explicit Cerebro plugin/toolset disables block installation/update with
an error; they are never silently cleared. Read-only remains the default and
updates preserve grants unless the operator explicitly changes them.

`--groups all` (also the initial default and selecting all in the menu) is
remembered in the managed receipt. Subsequent updates rediscover the current
registry, including future groups. Explicit subsets remain fixed. Older receipts
lack selection intent and preserve their explicit binding until `--groups all`
is supplied. Newly required workspace modules still use the existing approval
gate: group selection never authorizes module installation or write effects.

The receipt records original/applied runtime values and owned additions for
install/update compensation. Unselected additions owned by Cerebro are removed
on update. Explicit uninstall now removes all identified Cerebro references,
including pre-existing selections and enable/disable entries, rather than
restoring stale originals. This supersedes the first NG6.2.1 cleanup behavior.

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


## NG6.2.1 uninstall lifecycle correction

The VM finding exposed an early return when the plugin directory was absent.
That discarded runtime cleanup altogether; a present-directory uninstall could
also restore pre-existing stale Cerebro selections from the old receipt.

Profile uninstall now always plans cleanup, even without the plugin directory
or its receipt. Exact toolset identities come from the live native registry,
existing binding groups, and explicitly recorded ownership names when available.
There is no prefix sweep or fixed seven-group list. Unrecognized names, including
unrelated `cerebro-…` toolsets/plugins, survive. Without an old receipt, obsolete
identities no longer present in the registry cannot be inferred safely and are
outside the reported `registered_and_recorded_toolsets` scope.

The only cleanup surfaces are `plugins.enabled`, `plugins.disabled`,
`platform_toolsets`, `known_plugin_toolsets`, top-level `toolsets` and
`agent.disabled_toolsets`. The two plugin lists lose exactly `cerebro-notes`;
tool lists lose only identified toolset names. Other map/list entries retain
their values and order. Model/provider configuration (including a model named
`cerebro-review:9b`), plugin-specific settings, other plugins and all workspace
data are untouched. No missing plugin directory is recreated just to clean up.

The official
[remove command](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/hermes_cli/plugins_cmd_remove.py)
requires an installed plugin tree and cannot repair the confirmed absent-tree
case. `plugins disable` deliberately leaves a deny entry. The public
`config get/set/unset` API therefore performs the bounded, verified cleanup;
no direct configuration-file writer or dependency is introduced.

All supported cleanup fields are read before mutation; malformed/unsupported
shapes fail without a partial cleanup. Each write is read back, and a final
scan checks even fields that initially needed no change. Remaining identified
references produce `hermes_cleanup_incomplete`; unsupported APIs and failed
writes report errors instead of claiming absence means cleanup succeeded.
Ordinary failures compensate runtime writes and managed-file deletion, while
concurrent changes are preserved and incomplete compensation is reported.

Success includes `configuration_cleanup=verified`, `configuration_changed`,
`cleaned_fields`, `removed_references` and the exact ownership scope. A missing
plugin still reports `installation=absent`, but only after configuration was
checked and cleaned. A repeated uninstall performs reads only, reports no
configuration change, and preserves workspace data. Project-file staging has
no profile runtime configuration to clean and retains its existing behavior.

## Confirmed real-runtime compatibility correction

The isolated rootless Podman lab reproduced candidate `b0d7ce7`'s absent-plugin
failure on unmodified Hermes 0.22.2, commit
`d923a5eb487a17c0a68801bba9ef0f56c81040a8`, Python 3.14.7. Hermes' official
`config get --json` works; the ordinary YAML-style display is not the cause.
The failing adapter operation was `config set platform_toolsets JSON_MAPPING`.
Hermes' [section overwrite guard](https://github.com/NousResearch/hermes-agent/blob/d923a5eb487a/hermes_cli/config_section_guard.py)
rejects replacement of an existing top-level mapping without `--force`, including
a mapping-valued replacement. The earlier mock accepted this unsupported write.

Cleanup now reads and validates the parent mappings, then plans one verified
list write per affected platform: `platform_toolsets.cli`,
`platform_toolsets.telegram`, `known_plugin_toolsets.cli`, and any other actual
platform keys. Literal dots in platform names are escaped using Hermes' public
key syntax. No fixed platform list, direct YAML write, `--force`, or registry-based
`tools disable` command is used. `cleaned_fields` reports these precise leaf keys.
Compensation restores only changed lists and preserves concurrent changes to
other platforms. Final verification still rereads all six cleanup surfaces.

Install/update use the supported `platform_toolsets.cli` list interface.
Real activation also exposed a second defect: `plugins enable` can append its
primary toolset to the CLI selection. Activating first changed the pending
selection snapshot and was incorrectly reported as a concurrent edit. The
adapter now publishes the complete registry-derived selection before activation,
then verifies both managed fields again. Unexpected changes still fail and use
the existing ownership-aware compensation; unrelated concurrent edits survive.
Authorization and ownership behavior is retained.
The corrected mock enforces the section guard and regressions cover multiple
platforms, escaped names, partial failure and rollback with unrelated edits.

The reusable [Integration Lab](testing/HERMES_INTEGRATION_LAB.md) keeps network
access in image construction only and runs tests without host mounts, secrets or
inference. Its normal-selection harness follows Hermes' coding-context fallback
and actual platform resolver without an explicit `--toolsets` argument, then
checks real tool schemas and dispatch. This does not certify conversational model
behavior or independent VM acceptance.

Inventory size is not a compatibility contract. Tool/group names and schemas
come from the Universal Native Tool Registry, `all` intent is rediscovered on
update, and runtime verification compares the selected Hermes inventory with
the installed registry. The currently observed 84 tools in seven groups are
only this candidate's acceptance baseline, never adapter selection constants.
