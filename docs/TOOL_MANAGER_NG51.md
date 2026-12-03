# NG5.1 tool integration manager

Run the installed `cerebro-next` launcher from any directory. `tools` offers a
small numbered menu on an interactive terminal and lists integrations otherwise.
Every command accepts `--json`; JSON mode never prompts. No new TUI dependency
is required. The first integration supports Hermes Agent v0.22.2.

```sh
cerebro-next tools
cerebro-next tools list --json
cerebro-next tools install hermes
cerebro-next tools install hermes --directory /absolute/project
cerebro-next tools install hermes --profile tester
cerebro-next tools install hermes --profile tester --groups all --allow-write --yes
cerebro-next tools status --profile tester --json
cerebro-next tools update --profile tester
cerebro-next tools doctor --profile tester
cerebro-next tools uninstall --profile tester
```

`--directory` selects the plugin's project directory, never the Cerebro
workspace. It defaults to CWD and is mutually exclusive with `--profile`.
The binding always names the running managed Next installation. The managed
workspace architecture, native schemas and existing domain tools are unchanged.
The plugin code, manifest template and generator are shipped in the wheel;
installation requires neither this checkout nor a testing bundle.

## Selection and authorization

Groups and read/write tool counts come from the active native registry.
Select comma-separated groups with `--groups notes,learning` or `--groups all`.
The initial non-interactive default is all groups; a terminal offers selection.
New installations default to read access. `--allow-write` explicitly grants read
and write effects; `--read-only` explicitly resets grants to read only. Without
either flag, repeated install and update preserve the current binding's grants,
including an empty grant list. Explicit subsets are preserved when omitted. Since NG6.2.1, `all` selection is
remembered and rediscovers new registry groups on update.

Missing required modules are listed before any integration writes. The manager
offers initialization in the managed workspace, using the existing shared module
installation/registration gate only after manual confirmation or `--yes`.
Without approval it returns `confirmation_required`, exit 1, and creates no
integration or workspace files. `--yes` does not grant write tool permissions.
Invalid or unsafe module installations require operator repair.

## Hermes discovery, profile isolation and trust

Hermes v0.22.2 discovers `<profile-home>/plugins/cerebro-notes/` and, with its
explicit opt-in, `<project>/.hermes/plugins/cerebro-notes/`. Before profile-local
operations the manager checks `hermes --version`, then reads
`hermes -p PROFILE profile`, verifying the reported profile ID and existing
canonical `Path:`. It never guesses a named profile's home, creates a profile,
or falls back to the default profile. An unavailable or unsupported Hermes
version blocks profile operations; project file installation can be prepared
without Hermes installed.

Since NG6.2.1, profile install/update automatically merge selected Cerebro groups
into `platform_toolsets.cli` and enable this plugin. Start a fresh normal session
with `hermes -p tester chat`; no `--toolsets` or separate activation step is needed.
Unrelated configuration and grants are preserved. Existing intentional plugin or
agent toolset disables are never silently reversed. Status reports runtime
readiness; Doctor checks it before the managed files, modules, manifest and
Plugin Doctor. A successful Doctor process is not local-model acceptance.
See [the runtime contract and root cause](HERMES_INTEGRATION_NG621.md).

For a project-local installation, review **all** plugins in that project before
running these commands from its directory:

```sh
HERMES_ENABLE_PROJECT_PLUGINS=1 hermes plugins enable cerebro-notes
HERMES_ENABLE_PROJECT_PLUGINS=1 hermes chat
cerebro-next tools doctor --directory /absolute/project --trust-project
```

The environment flag trusts all project plugins for that invocation. Cerebro
never writes it to shell configuration, `.env`, or global Hermes configuration.
The manager strips ambient project-plugin trust from its own Hermes management
calls. Project Doctor requires its own explicit `--trust-project` option.
A project copy can shadow a profile copy with the same ID; use the intended CWD.

The implementation follows the official v0.22.2
[discovery contract](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/hermes_cli/plugins_discovery.py),
[profile status command](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/hermes_cli/profile_cmd.py),
[profile API](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/hermes_cli/profiles.py),
and [enablement API](https://github.com/NousResearch/hermes-agent/blob/v0.22.2/hermes_cli/plugins_cmd.py).

## Updates, backups and uninstall

The existing universal plugin ID, binding format and manifest generator are
reused. Manifest declarations come from plugin discovery against the active
installation; no domain tool is executed. All discovered operations remain
registered, while the existing bridge enforces the selected effect grants.

The manager owns only `__init__.py`, `binding.json`, `plugin.yaml` and the bounded
`cerebro-managed.json` receipt, plus the bounded profile fields described above.
It stages successful manifest generation before
replacing files, retains existing file modes, serializes lifecycle mutations,
and restores replaced files after ordinary I/O failures. Before replacement or
uninstall it saves a unique backup under
`<profile-home-or-project-.hermes>/.cerebro-tools-backups/`. Backups are never
silently overwritten or deleted. Repeating an unchanged installation makes no
backup and leaves managed file contents unchanged. There is no claim of atomic
multi-file recovery after process termination or power loss: retained backups
allow operator recovery in that case. Same-UID hostile races are outside the
local CLI security boundary.

A previous hand-installed plugin is adopted only if its code exactly matches the
shipped universal plugin and its binding belongs to this installation. Its files
are backed up before adding the management receipt. Unknown plugins, foreign
bindings, symbolic links, hardlinked files, unsafe permissions and invalid
receipts fail closed. Modified managed files can be backed up and replaced by
update; uninstall refuses to delete modified files.

Uninstall removes the four managed integration files and provably derived managed
Python bytecode. Cache cleanup requires an owned, non-symlinked directory, safe
owned singly linked files, recognized current-interpreter names, a valid source
header, and a payload matching freshly compiled receipt-owned source. Unverifiable,
foreign, stale, or unsafe caches are retained. Validated caches are backed up and
restored on an ordinary uninstall failure; only empty directories are removed.
The result reports retained unknown top-level entries in `retained_unknown_files`.
Unrelated files,
other plugins and all Cerebro workspace data survive. The NG6.2.1 lifecycle
correction removes exactly identified Cerebro toolset references and this plugin from enabled/disabled lists, even after the plugin
directory was removed manually. It verifies cleanup and never deletes entries
by prefix. Unrelated settings and workspace data survive; see the runtime
contract above. Missing directory alone no longer certifies cleanup. Backups
and unverified Python cache files remain available for manual inspection.


## NG5.3 interactive installer corrections

`cerebro-next tools install` first selects the AI integration, then destination
type, then the Hermes profile when requested, and finally tool groups. Explicit
CLI arguments skip their corresponding selections; JSON mode never prompts.
Profile discovery accepts Hermes display labels, long canonical IDs and the
default profile. Each selected home is still verified through Hermes status.

All selection screens share a bounded alternate terminal screen. Arrow keys and
Space update existing rows, long labels are clipped, and long lists scroll within
the screen. Confirmation, cancellation, Ctrl+C, EOF and exceptions restore cursor
visibility and terminal attributes before subsequent prompts or output.

NG5.3 handled the group-writable `profiles` container but still rejected a
mode-0775 `plugins` container. NG5.4 supersedes that path-specific exception.

## NG5.4 effective integration path permissions

The confirmed operator-owned layout is `.hermes` mode 0700, `profiles` mode
0775, `profiles/cerebro_next` mode 0700 and its `plugins` directory mode 0775.
Validation walks every ancestor from the filesystem root to the destination.
An operator-owned directory denying both group and other search permission
prevents other accounts from reaching subsequent directories. Behind that
barrier, operator-owned intermediate directories may be group-writable,
regardless of their names. A later private directory cannot justify an unsafe
earlier ancestor. This rule also covers the existing plugin container during
locking, staging, update, backup and uninstall; it does not change any modes.

Canonical paths and ownership checks remain mandatory at every level. Foreign
owners and world-writable user directories remain rejected even behind a private
ancestor. Existing root-owned sticky system ancestors retain their original
handling. Directly selected profile homes and final installation/backup
destinations retain strict permissions; new plugin directories are mode 0700
and managed files are mode 0600. File symlink/hardlink and receipt checks remain
in place. Activation still requires separate approval for the selected profile.

See [NG5.4 VM checks](testing/NG54_REAL_TEST.txt).
