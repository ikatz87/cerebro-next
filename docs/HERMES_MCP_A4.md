# A4 — Managed Hermes MCP setup

Managed setup is optional. See the [manual Hermes workflow](MCP_INTEGRATION.md#configure-hermes-manually).

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Task branch: `feature/a4-hermes-mcp-setup`. The owner authorized integration of `024e208e94aaee6f653e4395f74f5312c7c097b5`
into develop on 2026-12-01. A3 (`506f18ba64b364d3699bb32457dd686f0262dbc7`) was integrated
with owner authorization on 2026-12-01. VM/model and independent Hermes acceptance
remain deferred until consolidated pre-Alpha acceptance.

## Commands

Use one installed managed launcher, an existing Hermes profile, and an explicitly
registered/initialized Cerebro workspace. The two names are independent:

```sh
cerebro mcp install --profile personal --workspace personal --module all --allow-write --yes
cerebro mcp install --profile business --workspace Office --module notes --yes
cerebro mcp status --profile personal
cerebro mcp update --profile personal --workspace personal --module notes --yes
cerebro mcp uninstall --profile personal --yes
```

Install/update print the complete plan to stderr, including canonical workspace
path/UUID, concrete modules and effects. Without `--yes` they fail with
`confirmation_required` without binding/configuration writes. Read-only is the
default; `--allow-write --yes` explicitly authorizes writes. Repeat `--module` for
explicit grants. New bindings require an explicit selection. Use `--module all`
alone to snapshot the currently available set. For existing enabled bindings,
an update without scope options retains the saved modules, effects, sharing and revision.
An explicit module list defines a replacement scope. With that list, omit
`--allow-write` to remove write access; include `--share` to authorize sharing.
Adding modules or write permission requires the displayed grant and `--yes`.
Cross-profile workspace access additionally requires `--share`. Existing bindings
do not acquire newly installed modules until an explicit authorized update.

Install reuses the sole active A3 binding for the exact canonical Hermes profile
path and this installation. Identical grants/configuration are unchanged, including
binding revision and backups. Update requires an existing managed installation.
A different workspace UUID/path is rejected even with `--yes`: explicitly uninstall
and then install to authorize changing workspace identity. No command creates,
registers, initializes, moves, activates or repairs workspace data. CLI activation
and Hermes active-profile selection do not affect this explicit setup.

Generic `mcp config --binding UUID`, `mcp binding ...`, legacy `mcp serve`, public
CLI and Native Tools remain available unchanged. An MCP-only user needs no Native
Tools plugin. A4 never installs/upgrades Hermes or changes model/provider/memory,
skills, persona, Native Tools files or Graph Protocol 1.0.0.

## Supported configuration contract

Supported: local Linux file-backed UTF-8 `config.yaml` with one YAML mapping and
an unmanaged file backend and a block-style `mcp_servers` mapping containing server mappings. Empty files,
empty root `{}` and empty `mcp_servers: {}` are supported. Generated stdio entries
use `command`, `args`, `env`, with the absolute managed `bin/cerebro` launcher,
a persistent binding UUID and explicit XDG binding-store location. The managed
server name for new entries is `cerebro`. Existing managed `cerebro-next` entries
keep their key, launcher and binding. If both keys are present, setup reports
a conflict and preserves the configuration. After rollback to a pre-rebrand
release, a new entry can still serve MCP through its launcher. Manage that
entry from a rebranded release.
Setup also rejects recognizable unmanaged Cerebro commands, module invocations,
or wrapper arguments under any other server key before changing bindings or
configuration (`legacy_mcp_conflict`). Opaque wrappers without recognizable
Cerebro signatures cannot be identified automatically.

For manual migration, back up the profile's `config.yaml`, inspect each reported
server's command/arguments and its workspace and permission scope, and identify
which entry is actually legacy. Using Hermes configuration procedures, manually
remove or disable only that confirmed legacy entry, preserving unrelated servers.
Then rerun the managed setup preview and authorize the explicit new binding.
There is no automatic replacement, adoption, or grant expansion.

Profile discovery uses `~/.hermes` for `--profile default`, and
`~/.hermes/profiles/NAME` for exact lowercase named profiles (1–64 letters/digits,
underscore/dash, starting with a letter/digit). Both profile directory and existing
`config.yaml` must exist. No profile is implicitly created. Non-file `HERMES_CONFIG_BACKEND`, managed
configuration selectors/markers and an existing `/etc/hermes/config.yaml` overlay
are rejected. Root/profile `.env` files are checked without executing or displaying
them; references to backend/managed selector names (even in comments) conservatively
require manual configuration. Symlinked/unsafe `.env` files are rejected. Custom layouts require
an absolute canonical `--hermes-root ROOT`; `HERMES_HOME` or
`HERMES_DATA_DIR_SUFFIX` without that option is rejected as ambiguous. Active
profiles are never inferred. Tombstoned named profiles are rejected.

Directories must be owned and not writable by other users; config must be an owned,
regular, singly linked file not writable by others. Public read permissions are
accepted; replacements/backups are private (0600). Symlinked profile paths/files,
multiple YAML documents, duplicate/non-string keys, merge keys, anchors, aliases,
explicit tags, nonempty flow-style root/MCP maps, invalid server maps, generic
`mcpServers` roots and conflicting `config.yml`, `config.json` or `mcp.json` files
are rejected without binding/config writes. Unknown root settings are preserved.
Edited/unrecognized managed entries and multiple active profile bindings require
manual inspection using advanced binding administration; they are not adopted.

Only the managed YAML entry is inserted/replaced/removed. Unrelated MCP entry text
and root settings are retained, and the complete parsed resulting configuration is
compared to the intended mapping before publication. Comments within the managed
entry may be regenerated; unrelated entries/settings are not serialized anew.
Existing Native Tools integration is neither required nor migrated.

This schema/layout is based on upstream Hermes
[MCP reference](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/reference/mcp-config-reference.md),
[profile resolution](https://github.com/NousResearch/hermes-agent/blob/main/hermes_cli/profiles.py)
[configuration backend](https://github.com/NousResearch/hermes-agent/blob/main/hermes_cli/config_backend.py)
and [profile identities](https://github.com/NousResearch/hermes-agent/blob/main/hermes_constants.py),
inspected 2026-12-01. No numeric Hermes version range is certified. These are
fixture-based format checks plus actual Cerebro MCP SDK startup, **not actual
Hermes runtime/model verification**. Database-backed, alternate or future formats
are unsupported; no automatic migration or version guessing occurs. Actual Hermes
runtime compatibility remains an independent pre-Alpha acceptance gate.

## Recovery and removal

Before replacing configuration, a unique `config.yaml.cerebro-backup-UUID` preserves
its exact prior bytes. Backups are never overwritten or removed automatically.
The resulting YAML is validated before and after replacement. Cooperating A4
commands serialize on the profile directory; configuration bytes are rechecked
before replacement. Hermes/external editors do not participate in this lock:
stop them during setup. A tiny external-editor race remains; no cross-resource
atomicity or isolation against hostile same-UID processes is claimed.

Binding persistence happens before configuration publication. If interrupted, the
binding may be authorized while configuration is absent/stale. `mcp status` reports
`configuration_pending`; retry the same authorized install/update to reuse its ID
and finish publication. A3 revision changes invalidate existing processes, so
restart Hermes after changed grants. Stale read/write transport arguments can be
recognized for repair only for the exact owned binding and launcher; they do not
change the persisted grant or bypass A3 server validation. No uncertain domain
write is retried.

Uninstall displays its plan and requires `--yes`, revokes the corresponding enabled
binding first, then backs up/removes only the managed entry. An interruption can
leave a revoked entry; status reports `revoked`, and the same uninstall finishes
removal. Repeating uninstall is safe. Workspace data, unrelated servers/settings,
Native Tools and retained backups remain. Advanced generic bindings are not revoked.
When the managed entry was the last server, an empty `mcp_servers: {}` remains.

For configuration recovery, stop Hermes, retain the current config, inspect the
reported backup and restore its bytes manually. Restoring a config is not binding
reauthorization: inspect `mcp status`/`mcp binding show` and explicitly authorize
a fresh grant with install if the saved binding has been revoked. Remove the
revoked entry first with managed uninstall for the current installation. For a previous
installation, follow the [stale binding procedure](MCP_INTEGRATION.md#revoke-a-stale-binding).
Invalid workspace identity, edited managed entries or multiple
bindings fail closed without fallback/repair. Filesystem errors may leave a backup
or a completed replacement; inspect status and backup before retrying. No automatic
workspace or configuration deletion is used to repair conflicts.

See [local evidence](testing/A4_IMPLEMENTATION_REPORT.md) and bundled
`REAL_TEST.txt` for remaining independent verification.
