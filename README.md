# Cerebro

Local Linux CLI for agent access to profile-local module databases. Contacts is
available now; no background service is required. See [PRODUCT.md](PRODUCT.md)
for behavior/design, [ROADMAP.md](ROADMAP.md) for status, [WORKFLOW.md](WORKFLOW.md)
for development/release procedures, and [REAL_TEST.txt](REAL_TEST.txt) for the
current VM acceptance instructions.

## Install and start

Requires Linux, Python 3.12+, `venv`, and pip. Python/venv are host prerequisites,
not included in bundles. Obtain a trusted bundle and run as an ordinary user:

```bash
bash /path/to/bundle/install.sh
# Only if the default command directory is not already on PATH:
export PATH="$HOME/.local/bin:$PATH"
cerebro --help
cerebro --version
```

Defaults: application `~/.local/share/cerebro`, launcher `~/.local/bin/cerebro`.
Use `--prefix /new/application` and `--bin-dir /command/directory` to override.
`python3 -I /path/to/bundle/install_cli.py` is also supported. The bundle shell
entry point works from any directory and forwards installer flags. Do not use
repository-root `install.sh`: it is the separate legacy service installer.

Installation uses only bundled hash-checked wheels, creates a private venv, and
requires new application/launcher paths; existing files and symlink destinations
are rejected. It checks existing ancestors before writes and rechecks components
while creating directories: owners must be your UID or UID 0, without group/other
write permissions, except root-owned sticky directories such as `/tmp`. Review
existing directory permissions; `mkdir -m` does not change existing directories.
Namespaces mapping system ownership to UID 65534 are currently rejected.

The launcher uses Python `-I`, clears legacy Skill discovery, and is independent
of the checkout. The installer does not edit shell configuration. Do not move an
installed venv; install the bundle into a new destination instead. Automatic
upgrades are unavailable. Hashes detect corruption, not an untrusted publisher.

Use a NEW disposable workspace within trusted, non-writable-by-others ancestors:

```bash
mkdir -m 700 /path/to/new-test-workspace
cd /path/to/new-test-workspace
cerebro register
cerebro install contacts
cerebro contacts create -n Marija -s Pavlovic --phone '+381601234567'
cerebro contacts list
```

Authorize that specific module/target before installing. The install prompt can
be accepted with `--yes`/`-y` for an already authorized target. Registration is
explicit and idempotent; it creates `.cerebro/profile.json` without modules.
Unregistered installation fails with `profile_not_registered` before writing or
prompting. Register older Contacts workspaces once; their database is preserved.
Data commands require the exact registered root, not a subdirectory or copied/
moved profile. Profiles have no shared/global Contacts database. Security and
same-UID isolation limits are defined in PRODUCT.md.

## Command reference

| Command | Purpose |
| --- | --- |
| `register` | Register the current workspace |
| `install contacts [--yes]` | Install/validate module, database, and Skill |
| `modules list` | Inspect profile and bundled catalog without changes |
| `contacts create --name NAME [options]` | Create a contact |
| `contacts list` | List contacts |
| `contacts find QUERY [--limit N]` | Substring/fuzzy search; default limit 50 |
| `contacts get ID` | Complete record and resolved relations |
| `contacts update ID [options]` | Partial update |
| `contacts stats` | Totals, groups/tags, last update |
| `contacts recent [--limit N]` | Recent activity; default limit 10 |
| `uninstall [contacts] [--dry-run]` | Remove managed module or running user CLI |
| `service start/stop/enable/disable/status/uninstall` | Legacy service operations |
| `ps` | Legacy engine status shortcut |

Use `cerebro COMMAND --help` for argument details. Module help is globally visible;
data operations require a valid workspace installation. Operation results are
JSON on stdout; errors are JSON on stderr with nonzero exit. Contacts argument
errors also use JSON (exit 1); help is readable text. Interactive confirmations
are JSON events on stderr, one object per line.

### Contacts options and examples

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

`contacts find QUERY` retains fuzzy searching across names, personal email, and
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
cerebro contacts create -n 'Ilija Pavlovic' --groups '["Family"]'
cerebro contacts create -n Marija --email marija@example.test \
  --tags '["VIP","Client"]' --groups '["Work","Family"]' \
  --relations '[{"type":"spouse","target_id":1}]'
cerebro contacts find Mari
cerebro contacts find --first-name Marija --group Work --no-favorite
cerebro contacts find Marija --tag VIP
cerebro contacts get 2
cerebro contacts update 2 --notes 'Met at the conference' --tags '["VIP"]'
cerebro contacts update 2 --clear-field notes
cerebro contacts stats
cerebro contacts recent --limit 5
```

### Module artifacts and Skill paths

Installation creates `.cerebro/modules/contacts/module.py` and `module.json`,
`.cerebro/contacts.sqlite3`, and `cerebro-contacts/SKILL.md` in the selected skills
directory. Catalog `module_path`/`associated_skill` are relative paths; installed
receipts include profile, skills directory, and hashes. Only bundled modules run;
writable snapshots/Skills are never dynamically imported.

Read-only `get_skills_dir()` resolution order:

1. Absolute `HERMES_SKILLS_DIR`, with `~` expansion.
2. Nearest registered profile's `skills`, or nearest ancestor directly under
   `profiles/` for a Hermes profile.
3. `~/.hermes/skills`; if `~/.hermes` is absent and `/opt/data/hermes` exists,
   `/opt/data/hermes/skills`.

Invalid explicit paths fail without fallback. Links, traversal, unsafe permissions,
and non-directory components are rejected. Existing unrelated/modified files are
preserved. Reinstall is idempotent. Restore the installed `HERMES_SKILLS_DIR`
setting before removal; changing it cannot redirect deletion.

### Removal

```bash
cerebro uninstall contacts --dry-run
cerebro uninstall contacts
# To remove a disposable bundle installation:
cd /path/to/installed-application
/path/to/launcher/cerebro uninstall --dry-run
/path/to/launcher/cerebro uninstall
```

Both commands require the exact answer `DELETE` to:
`Are you and your user sure for this deletion? If yes, type DELETE`.
There is no `--yes` bypass. Lowercase, spaces, `y`, empty input, or EOF cancel.
Dry-run validates/emits JSON without prompting or writing. Removal revalidates
targets after confirmation.

Module removal deletes managed code, manifest, and seeded Skill; it preserves
registration, database, shared directories, and unrelated files. Reinstallation
restores access and the Skill. Legacy database-only profiles remain readable;
install this version's module manifest before manifest-backed removal.

Core removal binds to the running venv/manifest, not `CEREBRO_HOME`. The app must
be cwd or inside the current registered workspace. Source/pip layouts, foreign
installs, modified launchers, and unsafe paths are rejected. It preserves external
profiles/databases/Skills, launcher directory, other commands, PATH, and shell
settings. Internal `.cerebro` data, unreadable subtrees, and cross-device directories
block removal. Use an app directory without user files or mounts; same-filesystem
bind mounts and hostile same-UID changes are outside the guarantee. Descriptor-
based removal avoids symlink targets. Tree removal precedes launcher removal;
failures may leave a partial application and require inspection. There is no data
purge. A new bundle does not update or authorize removal of older installations.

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
bash -n install.sh
```

Dependencies need a package index or trusted wheels. For offline pip operations,
append `--no-index --find-links /path/to/wheels`. Installation tests require runtime
wheels in `.artifacts/wheels/` or `CEREBRO_TEST_WHEEL_SOURCE`; missing wheels fail,
not skip. `.venv/`, `.artifacts/`, and `dist/` are local generated artifacts.

For an explicitly requested RELEASE, choose a NEW output directory. After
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
- `install.sh`: legacy system service installer.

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

Legacy deployment remains unverified: the service template
`cerebro/templates/cerebro.service.template` and daemon entry point are missing;
installation fails before system writes. This installer requires
`/usr/bin/python3.14`, its pip, and bundled Typer/Rich; its wrapper uses `-I -S`
with only installed `core/` and `lib/`, quoted shell values, and cwd as source root.
Old wrappers need replacement before privileged use; router changes alone cannot
fix inherited imports. Reproducible dependencies, safe destination handling,
transactional upgrades, service security, and real systemd lifecycle still need
verification in a disposable VM. Never test this on a personal workstation.
