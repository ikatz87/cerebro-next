# Cerebro

Local Linux CLI for agent access to profile-local module databases. Contacts is
available now; no background service is required. See [PRODUCT.md](PRODUCT.md)
for behavior/design, [ROADMAP.md](ROADMAP.md) for status, [WORKFLOW.md](WORKFLOW.md)
for development/release procedures, and [REAL_TEST.txt](REAL_TEST.txt) for the
current VM acceptance instructions.

## Install and start

Requires Linux and Python 3.12+ with `venv`/pip support. Run as an ordinary
user, without sudo, Docker, systemd, or manual environment activation:

```bash
bash install.sh                   # checkout with .artifacts/wheels
# Or use a prepared offline bundle:
bash /path/to/bundle/install.sh
cerebro --help
cerebro --version
```

The checkout installer automatically prepares a temporary bundle using existing
local build/runtime wheels. Prepared bundles need no build tools. No package index
is contacted. Defaults: Engine `~/.local/share/cerebro`, launcher
`~/.local/bin/cerebro`. `--prefix` and `--bin-dir` select explicit destinations.
Before installing, a disposable venv checks Python/venv/ensurepip and pip. Missing
venv support reports `sudo apt install python3-venv` (and the version-specific
package) for Debian/Ubuntu; the installer never runs sudo or changes system packages.
A failed attempt removes its candidate runtime and launcher, allowing a retry.
Existing unverified prefixes or launchers, including orphaned pairs, are preserved
and reported rather than adopted or removed.

If the command directory is missing from PATH, the installer **asks** before adding
a managed block to the user's login configuration and Bash/Zsh startup file.
Enter, refusal, or EOF leaves shell settings unchanged and prints a manual export.
Existing content and recognizable user PATH entries are preserved; managed blocks
are idempotent even when sourced repeatedly. Open a new terminal afterward; a child
process cannot change the parent shell's environment. A directory already on PATH
needs no shell changes. Unsafe or linked shell files are rejected before installation;
automatic shell setup supports sh, Bash, and Zsh.

The existing private `cerebro-install.json` records the application version, absolute
prefix and launcher paths, runtime inventory, `path_modified`, `path_config_files`,
and the exact owned `path_updates` blocks. Upgrades retain this PATH ownership.
PATH writes and receipt publication roll back on caught installation failures.

Version `0.2.0` supports numeric `major.minor.patch` release comparisons. Repeating
the same version reports `already_installed` without replacing the Engine. A newer
version is prepared in a separate private venv, checked, and activated only after
verification. Caught preparation/activation failures preserve or restore the
previous Engine; downgrades are rejected before changes to it. Engine activation
and removal share an advisory lock. Upgrading an old receipt without an Engine
file inventory preserves the complete previous Engine as a reported backup,
without scanning or deleting its unknown contents. New-format verified backups
are removed after successful activation. Configuration, module installations, and
data live outside the Engine in individual workspaces and survive upgrades/removal.

Installation uses hash-checked offline wheels and rejects unrelated existing
files and symlink destinations. Existing ancestors must belong to your UID or
root, without group/other write permissions, except root-owned sticky directories
such as `/tmp`. Namespaces mapping system ownership to UID 65534 are rejected.
The launcher uses Python `-I -B`, clears legacy Skill discovery, and works outside
the checkout. Do not move an installed venv. Hashes detect corruption, not an
untrusted publisher. See [CEREBRO_DOCUMENTATION.md](CEREBRO_DOCUMENTATION.md) for
the complete application reference in Serbian.

Use a NEW disposable workspace within trusted, non-writable-by-others ancestors:

```bash
mkdir -m 700 /path/to/new-test-workspace
cd /path/to/new-test-workspace
cerebro modules install contacts
cerebro modules contacts create -n Marija -s Pavlovic --phone '+381601234567'
cerebro modules contacts list
```

The workspace is the exact resolved CWD (`Path.cwd().resolve()`), never HOME,
Engine/source location, a parent registration, or a previously used workspace.
Choose another target with `cerebro modules install contacts -d /absolute/path`
(or `--directory`). Paths must resolve to existing directories with safe ownership
and permissions; no directory is guessed or silently created.

On first installation Cerebro displays the module and selected workspace and asks
whether to register and install. `y`/`Y`/`yes`/`YES` confirms, `n`/`N`/`no`/`NO`
or Enter cancels, and `d`/`D` asks for another directory before confirmation.
The default is No. EOF/unavailable input fails with `confirmation_required`.
For an already authorized operation, `--yes`/`-y` explicitly authorizes registration
and installation. A directory selection alone never grants consent.

Registration creates local `.cerebro/profile.json` automatically. Registered
workspaces need no further registration prompt; repeated installation validates
and preserves data. Failed first installations roll back newly created managed
files and registration while preserving pre-existing data. Ctrl-C is handled;
power loss/SIGKILL may require inspection/retry. Existing registered workspaces
and Contacts databases retain their layout and identity. Invalid/copied/moved
registrations fail without fallback. See PRODUCT.md for same-UID isolation limits.

## Command reference

| Command | Purpose |
| --- | --- |
| `modules install contacts [-d PATH] [--yes]` | Register if needed; install module, database, and Skill |
| `modules list [--json] [-d PATH]` | Discover catalog descriptions and local status, even without registration |
| `modules info contacts [-d PATH]` | Show module details and local status |
| `modules contacts create --name NAME [options]` | Create a contact |
| `modules contacts list [short\|standard\|full]` | List contacts as JSON; default `short` |
| `modules contacts find QUERY [--limit N]` | Substring/fuzzy search; default limit 50 |
| `modules contacts get ID` | Complete record and resolved relations |
| `modules contacts update ID [options]` | Partial update |
| `modules contacts stats` | Totals, groups/tags, last update |
| `modules contacts recent [--limit N]` | Recent activity; default limit 10 |
| `modules uninstall contacts [-d PATH] [--dry-run]` | Remove module and Skill; preserve data |
| `uninstall [--dry-run]` | Remove the running Cerebro CLI installation |
| `service start/stop/enable/disable/status/uninstall` | Legacy service operations |
| `ps` | Legacy engine status shortcut |

Use `cerebro COMMAND --help` for details. Contacts commands are exposed under
`modules` only when installed/available in the selected workspace, including
compatible legacy databases. Select a workspace for Contacts with
`cerebro modules -d /absolute/path contacts list`.
Old root `register`, `install`, and `contacts` commands were removed; root
`uninstall` accepts no module argument and remains application-only.
Operation results use JSON on stdout and errors use JSON on stderr with nonzero
exit. Help, discovery (`modules list`/`info`), and the registration menu are readable
text; `modules list --json` provides full machine-readable inventory details.
Removal confirmations remain JSON events on stderr.

### Contacts options and examples

List output has three detail levels, all using `{"status":"success","contacts":[...]}`:

- `cerebro modules contacts list` or `list short`: ID, name, surname and relations.
- `cerebro modules contacts list standard`: also middle name, nickname, phone numbers,
  email addresses, company, position, favorite status, groups and tags. Uses canonical
  `phone` and `email` keys without duplicate `mobile_phone`/`personal_email` aliases.
- `cerebro modules contacts list full`: every existing field, including aliases,
  notes, timestamps and metadata.

All levels omit null fields and empty arrays/objects. IDs, boolean `false` and
numeric `0` remain present when selected. Relations retain structured
`{"type":"friend","target_id":2}` objects. Field names and types are unchanged;
listing does not modify stored records. Empty databases return `contacts: []`.
Only `short`, `standard` and `full` are accepted (case-sensitive); other values,
including numbers, return JSON validation errors on stderr and a nonzero exit.
Use `cerebro modules contacts list --help` for details.

Only `--name`/`-n` is required. Optional surname is `--surname`/`-s`.
Phone aliases: `--mobile-phone`, `--phone`, `-p`; email aliases:
`--personal-email`, `--email`, `-e`. Compound field options accept both hyphenated
and underscored names. Expanded text fields:

```text
nickname, dob, gender, photo_path, fixed_phone, additional_phone, business_phone,
business_email, other_email, street, city, country, category, notes, company,
position, middle_name, name_day, anniversary, website, social_profiles,
preferred_contact_method, language, timezone, meeting_details
```

Other text defaults to null; `social_profiles` accepts JSON object/list text.
`--groups` and `--tags` accept JSON string arrays; `--relations` accepts objects
with only `type` and `target_id`. Arrays default to `[]`. On create,
`--is-favorite`/`--is_favorite`/`--favorite`/`-f` sets the boolean (default false).
Update uses `--favorite`/`--no-favorite` and repeated `--clear-field FIELD` to clear
optional values. Updates preserve omitted fields; arrays replace full lists.
See PRODUCT.md for schema v3, migration, validation, and query semantics.

`modules contacts find QUERY` retains fuzzy searching across names, personal email, and
tags. Explicit filters use literal, Unicode case-insensitive substrings:
`--name`/`-n` (first name or surname), `--first-name`, `--surname`, `--email`
(personal email), `--company`, `--city`/`-c`, `--country`, and `--tag`/`-t`.
`--group` and `--category` match complete values case-insensitively;
`--favorite`/`--no-favorite` match the boolean, omitted for either status.
`--phone` searches mobile-number digit substrings, ignoring plus, spaces,
parentheses, and hyphens; it does not convert national/international prefixes.
All filters combine with AND. A positional query alongside filters adds another
first-name/surname filter. `--group` and `--tag` accept plain text, not JSON.

```bash
# Synthetic examples assume an empty database; use actual returned IDs.
cerebro modules contacts create -n 'Ilija Pavlovic' --groups '["Family"]'
cerebro modules contacts create -n Marija --email marija@example.test \
  --tags '["VIP","Client"]' --groups '["Work","Family"]' \
  --relations '[{"type":"spouse","target_id":1}]'
cerebro modules contacts find Mari
cerebro modules contacts find --first-name Marija --group Work --no-favorite
cerebro modules contacts find Marija --tag VIP
cerebro modules contacts get 2
cerebro modules contacts update 2 --notes 'Met at the conference' --tags '["VIP"]'
cerebro modules contacts update 2 --clear-field notes
cerebro modules contacts stats
cerebro modules contacts recent --limit 5
```

### Module artifacts and Skill paths

Installation creates `.cerebro/modules/contacts/module.py` and `module.json`,
`.cerebro/contacts.sqlite3`, and `cerebro-contacts/SKILL.md` in the selected skills
directory. Catalog `module_path`/`associated_skill` are relative paths; installed
receipts include profile, skills directory, and hashes. Only bundled modules run;
writable snapshots/Skills are never dynamically imported.

Module operations use the exact CWD or explicit directory. They do not search
parents, sibling directories, or other profiles.
Skills default to `<workspace>/skills`. An absolute `HERMES_SKILLS_DIR` override
(with `~` expansion) must remain within that same workspace, outside nested
registered workspaces. No home/system fallback or global profile registry exists.
Invalid, external, linked, traversal, unsafe, or non-directory paths are rejected.
Existing unrelated/modified files are preserved. Restore the original local
Skills setting before module removal; changing it cannot redirect deletion.

### Removal

```bash
cerebro modules uninstall contacts --dry-run
cerebro modules uninstall contacts
# To remove the running bundle installation from any directory:
/path/to/launcher/cerebro uninstall --dry-run
/path/to/launcher/cerebro uninstall
```

Both commands require the exact answer `DELETE` to:
`Are you and your user sure for this deletion? If yes, type DELETE`.
There is no `--yes` bypass. Lowercase, spaces, `y`, or Enter cancel.
EOF cancels application removal; module removal fails with `confirmation_required`.
Dry-run validates/emits JSON without prompting or writing. Removal revalidates
targets after confirmation.

Module removal deletes managed code, manifest, and seeded Skill; it preserves
registration, database, shared directories, and unrelated files. Reinstallation
restores access and the Skill. Legacy database-only profiles remain readable;
install this version's module manifest before manifest-backed removal.

Core removal binds to the running venv/manifest, not `CEREBRO_HOME` or the current
directory; no workspace registration is required. Source/pip layouts, foreign
installs, modified launchers, and unsafe paths are rejected. It preserves external
profiles/databases/Skills, launcher directory, other commands, and unrelated shell
settings. After the exact `DELETE` confirmation, it separately offers to remove
installer-owned PATH blocks. Enter, refusal, or EOF preserves them. Only exact,
unchanged blocks in verified shell files can be removed; user edits are preserved.
Shell updates use atomic replacement. Old receipts without PATH ownership never
authorize shell changes. `bash /path/to/uninstall.sh` delegates to the default
installed launcher; custom installations use their absolute launcher path.
Missing Engine inventories, unknown files, unreadable entries, and
cross-device directories block removal before entering unknown directories. Use an
app directory without user files or mounts; same-filesystem bind mounts and hostile same-UID changes are outside the guarantee. Descriptor-
based removal avoids symlink targets. Tree removal precedes launcher removal;
failures may leave a partial application and require inspection. There is no data
purge. Older receipt formats without a file inventory cannot be removed by this
uninstaller; the prior working installer/uninstaller remains independent.

## Development commands

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip install --require-hashes -r scripts/requirements-runtime.txt
.venv/bin/python -m pip download --only-binary=:all: --require-hashes \
  --dest .artifacts/wheels -r scripts/requirements-runtime.txt
.venv/bin/python -m cerebro --help
# Select relevant targets/paths according to WORKFLOW.md:
.venv/bin/python -m pytest -q tests/test_contacts_pkm.py
.venv/bin/python -m ruff check cerebro/modules/contacts.py
# Full suite/lint when applicable:
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check
bash -n install.sh uninstall.sh scripts/install_bundle.sh
```

Dependencies need a package index or trusted wheels. For offline pip operations,
append `--no-index --find-links /path/to/wheels`. Installation tests require runtime
wheels in `.artifacts/wheels/` or `CEREBRO_TEST_WHEEL_SOURCE`; missing wheels fail,
not skip. `.venv/`, `.artifacts/`, and `dist/` are local generated artifacts.

For each application/install change, prepare a fresh local VM candidate as described
in WORKFLOW.md; a full RELEASE still requires an explicit request. Choose a NEW
output directory. After
successful verification, archive previous bundles in `dist/history/` so `dist/`
contains only the current bundle and `history/`; follow WORKFLOW.md. The transfer
script discovers that sole bundle without edits and refuses ambiguous layouts:

```bash
.venv/bin/python scripts/build_bundle.py --output dist/cerebro-NEW-bundle \
  --wheel-source /path/to/wheels
bash /path/to/bundle/install.sh --prefix /disposable/new-app --bin-dir /disposable/new-bin
cd /disposable/workspace
/disposable/new-bin/cerebro --help
```

Omit `--wheel-source` for network dependency retrieval; offline sources must
contain every pinned runtime wheel. Build dependencies must already be installed.
Follow WORKFLOW.md for release gates and REAL_TEST.txt for the current VM delivery.

### Optional reverse-pull helper

The maintained VM transfer entry point is `copy_to_vm.sh` (REAL_TEST.txt).
For the separately implemented VM-initiated pull flow, bootstrap a non-existing
helper destination from the development computer, only when transfer is authorized:

```bash
scp scripts/pull_bundle.py ilija@192.168.122.86:/home/ilija/profiles/ilija/cerebro_personal/pull_bundle.py
# On the VM:
cd /home/ilija/profiles/ilija/cerebro_personal
python3 -I pull_bundle.py
```

Bundles also contain this standalone helper. The VM needs Python 3.12+, venv,
`ssh`/`scp`; the development host needs SSH access and Python 3. Defaults:
source `ilija@100.65.30.51`, port `2222`, remote directory
`/home/ilija/codex/projects/codex-cli/dist`. Overrides: `--source`, `--port`
(1–65535), `--remote-dir` (absolute), `--download-dir`.

This helper selects the newest completed bundle by directory mtime, unlike the
single-bundle transfer script. It does not rebuild source. Invalid/incomplete bundles,
links, and special files are rejected; published trusted bundles must remain
unchanged. Normal authentication/host-key checks remain enabled. Diagnostics
include host, port, status, and bounded stderr. It configures no SSH or system files.

Downloads publish from private staging into unique 0700 directories under
`./cerebro-bundles`. Transfer/validation failure never runs an installer.
`Do you want to install? [y/N]` defaults to no; refusal/Enter/EOF preserves the
bundle and prints a manual command. Acceptance invokes its actual shell installer
in new paths under `~/.local/share/cerebro-tests` and `~/.local/bin/cerebro-tests`,
then prints the absolute launcher. Existing applications/data/PATH are preserved;
registration and acceptance remain separate. Live reverse-pull verification is
still pending (ROADMAP.md).

## Layout

- `pyproject.toml`: package/configuration; entry point `cerebro.core.main_router:main`.
- `cerebro/__main__.py`: `python -m cerebro`.
- `cerebro/core/main_router.py`: bundled CLI and legacy direct-script discovery.
- `cerebro/core/profiles.py`: registration and managed database path checks.
- `cerebro/core/modules.py`, `paths.py`: module lifecycle/inventory and Skill paths.
- `cerebro/core/cli_uninstall.py`: manifest-backed user CLI removal.
- `cerebro/modules/contacts.py`, `catalog/`: Contacts SQLite/PKM and bundled assets.
- `cerebro/core/service_manager.py`, `uninstall.py`: legacy service/cleanup.
- `scripts/`: bundle builder, user installer, and pull helper.
- `tests/`: isolated behavior, regression, and installation tests.
- `install.sh`: offline per-user Engine installer for the checkout.
- `uninstall.sh`: optional wrapper for removing the default installed CLI.

## Legacy service reference

Legacy service commands target `/opt/cerebro` and `/usr/local/bin/cerebro`, not
new user installations. Review/back up older data before any authorized removal;
actual configuration/memory/log locations remain unconfirmed.

```bash
cerebro service uninstall --dry-run
# Illustrative data path only; supply actual verified paths explicitly:
cerebro service uninstall --dry-run --purge --data-dir "$HOME/.config/cerebro"
```

Ordinary legacy removal deletes all of `/opt/cerebro`, including internal Skills
and data, preserving external personal data. Purge requires explicit validated
Cerebro directories within the verified invoking user's home; repeat `--data-dir`
as needed. Purge without paths and direct-root purge are rejected; authorized
purge runs through sudo from the relevant account. Shared system journals are
never vacuumed/deleted. Root execution must not load dynamic Skills. Custom
installation removal is rejected without a trusted manifest.

Safe recursive removal support is checked before system changes. Cleanup stops
at first failure, removing the wrapper after the tree. It is not transactional;
earlier service/data deletion is not rolled back. Recovery may require backups.

Legacy service control and removal remain for old installations; the repository
no longer provides the former sudo/systemd installer. The old service template
and daemon entry point are absent. Real systemd lifecycle acceptance and service
security remain unverified; none is required by the user Engine installation.
