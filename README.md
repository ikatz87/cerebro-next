# Cerebro


Current shared Linux installation: [A5 installation and distribution](docs/INSTALLATION_A5.md).
From an owner-verified offline bundle, run
`./cerebro-install --sha256 TRUSTED_BUNDLE_SHA256 --human`.
Use `cerebro-manage status`, `upgrade`, `rollback`, `recover`, `uninstall`
and `install` for application lifecycle. Workspace creation and AI setup are separate.
The legacy bundle installer and managed launchers remain available.
Linux x86_64 and aarch64 use the existing DIST-1 private runtime.

TL-1 introduces a partial [Timeline and contextual linking implementation](docs/TIMELINE_TL1.md)
as an approved freeze exception. Independent acceptance is pending. Timeline owns
its chronological records; Graph Protocol 1.0.0 remains frozen. Contextual Contact
creation and find-or-create remain unavailable pending durable source-request replay.

Engine 0.4.28 integrates [Assets groups](#assets-groups) with the owner entity
retrieval, cross-module search, Projects Graph support, and CLI discovery work.
Engine 0.4.28 is **ACCEPTED / FROZEN** following independent VM acceptance
and owner approval. Assets Group Management retains its separate acceptance
on Assets 1.3.0 with SQLite schema 4 and Graph Protocol 1.0.0. See
[REAL_TEST.txt](REAL_TEST.txt) for the acceptance record.

Engine 0.4.25 is **STABLE**. Shopping S1 is **ACCEPTED** after independent
Hermes functional verification of all 12 scenarios. Shopping 1.0.0 is
**FEATURE FROZEN** with SQLite schema 1, and Shopping S2 is **DEFERRED**.
See [Shopping usage](#shopping), the [roadmap](ROADMAP.md), and the
[acceptance record](REAL_TEST.txt).

Historical workspace-aware root help was accepted in Engine 0.4.22 and is
**ACCEPTED / FEATURE COMPLETE** after independent Hermes functional acceptance
(15 PASS, 0 FAIL, 0 BLOCKED). See `REAL_TEST.txt` at commit
`505c2799b94b53d5c86fed03c9597fb8dac97b96`.
The current workspace-independent navigation is described below; this historical
acceptance does not certify the new behavior.

Calendar C1 is **ACCEPTED** in Engine 0.4.21 after independent Hermes
functional testing and targeted retesting. Calendar 1.0.0 is
**STABLE / FEATURE FROZEN**. See [Calendar usage](#calendar) and the
acceptance record in `REAL_TEST.txt` at commit
`770c505b505786becad380a6e810b6e40d6c3c51`.

Tasks T1 is **ACCEPTED** in Engine 0.4.20. Tasks 1.0.0 is
**STABLE / FEATURE FROZEN**. See [Tasks usage](#tasks) and the
[acceptance record](ROADMAP.md#tasks-t1-accepted-and-feature-frozen).
Projects 1.3.0 is **STABLE / FEATURE FROZEN** following P1–P5
acceptance. See [Projects usage](#projects) and the [acceptance history](ROADMAP.md).

Companies stores organizations, roles, and contact details offline and connects
them through Graph. See [Companies usage](#companies).

B5 final candidate (Engine 0.4.14) bounds workspace lock waits, improves
command discovery, and verifies compatibility with historical Bills data.
See [the Bills B5 status](ROADMAP.md#b5-final-stabilization--engine-0414).

B5.3 (Engine 0.4.13) adds staged, atomic application upgrades and application
rollback. See [installation and recovery](docs/testing/INSTALLATION.md).

B5.2 (Engine 0.4.12) adds keyed payment retries, read-only financial integrity checks and offline workspace recovery. See [Bills B5.2](docs/bills/B5.2.md) and the [workspace recovery procedure](docs/testing/WORKSPACE_RECOVERY.md).
See [Bills B4C](docs/bills/B4C.md), [Bills B4B](docs/bills/B4B.md), [Bills B4A](docs/bills/B4A.md), [payment history](docs/bills/B3.md), [recurring Bills](docs/bills/B2.md) and
[individual Bills](docs/bills/B1.md).

Universal Module Protocol (introduced in Engine 0.4.5, Graph Protocol 1.0.0): the public
[`cerebro.module_sdk`](docs/modules/MODULE_AUTHORING.md) provides explicit trusted
registration, version negotiation and workspace-aware Graph integration. The
[authoritative contract](docs/graph/PROTOCOL_V1.md) defines the frozen version 1.0.0.

Graph Integrity & Recovery (0.4.4): `graph check` verifies database, Graph and
module consistency; `graph reconcile` reports differences without writes.
`graph repair --dry-run` previews safe recovery; `graph repair --apply` explicitly
authorizes backed-up non-destructive changes. See [Integrity](docs/graph/INTEGRITY.md),
[Recovery](docs/graph/RECOVERY.md) and the proposed, unimplemented
[Purge design](docs/graph/PURGE_DESIGN.md). Ordinary delete remains soft delete.

Graph Traversal (0.4.3): use `graph context --node contacts:contact:<id>
--depth 2 --limit 50` for bounded, lifecycle-aware BFS context. See
[Traversal](docs/graph/TRAVERSAL.md) and the [documentation map](docs/README.md).

Resolve entities with `graph nodes resolve contacts:person:<id>`, connect
them with `graph relate create`, and inspect links with `graph relations list`.
Use `graph types list` and `graph types get NAME` to inspect the workspace-local
registry. Register a directed type with
`graph types create NAME --description "What the source does to the target."`
or add `--symmetric` for a symmetric type. Engine 0.4.15 adds descriptions and
direct lookup. See [Relationships](docs/graph/RELATIONSHIPS.md).


Cerebro is a local Linux CLI for workspace-local modules. Contacts, Learning,
Bills, Assets, Links, Companies, Projects, Tasks, Calendar, Notes, and Shopping run without a mandatory background service. See [PRODUCT.md](PRODUCT.md)
for behavior/design, [ROADMAP.md](ROADMAP.md) for status, [WORKFLOW.md](WORKFLOW.md)
for development/release procedures, and [REAL_TEST.txt](REAL_TEST.txt) for the
current VM acceptance instructions. Use the [documentation map](docs/README.md)
to find subsystem guides, test plans, and historical references.

VM bundles include `TESTER_README.md`, `REAL_TEST.txt`, core project documentation
and `docs/`. Tester models should start with `TESTER_README.md`. The root
`copy_to_vm.sh` in this checkout delivers the DIST-1 x86_64 installation bundle
matching the designated Cerebro Next candidate. Use `--legacy-next` for the
legacy Next testing bundle.
Use `--print` to verify and display the candidate without connecting to the VM.

A3 adds [persistent MCP bindings](docs/WORKSPACES_A3.md), explicit module/effect
grants, binding administration and generic client configuration. A3 remains on a
task branch with local verification; independent acceptance is deferred.

NG9.1.1 adds a local MCP stdio entry point through the managed Next launcher:
`cerebro mcp serve`. It defaults to read access; module selection and explicit
write grants are described in [the MCP guide](docs/MCP_STDIO_NG911.md).
NG9.2 is **ACCEPTED / VERIFIED** following independent VM and Hermes functional
acceptance with `gemma4:26b` on candidate
`ng-0b97ef2fa0f4cb574f062d78f4a91fc4ac643086`.
See [the acceptance checkpoint](docs/testing/NG92_ACCEPTANCE_CHECKPOINT.md).
The sealed candidate is retained unchanged; NG9.3 is not started.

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
is contacted. Defaults: Engine `~/.local/share/cerebro`, launchers
`~/.local/bin/cerebro` and `~/.local/bin/cerebro-workspace`. `--prefix` and `--bin-dir` select explicit destinations.
Before installing, a disposable venv checks Python/venv/ensurepip and pip. Missing
venv support reports `sudo apt install python3-venv` (and the version-specific
package) for Debian/Ubuntu; the installer never runs sudo or changes system packages.
An interrupted attempt can leave an inactive staging directory. Retry the same
bundle and see the [recovery procedure](docs/testing/INSTALLATION.md) for cleanup.
Unrecognized prefixes and launchers are preserved.

If the command directory is missing from PATH, the installer **asks** before adding
a managed block to the user's login configuration and Bash/Zsh startup file.
Enter, refusal, or EOF leaves shell settings unchanged and prints a manual export.
Existing content and recognizable user PATH entries are preserved; managed blocks
are idempotent even when sourced repeatedly. Open a new terminal afterward; a child
process cannot change the parent shell's environment. A directory already on PATH
needs no shell changes. Unsafe or linked shell files are rejected before installation;
automatic shell setup supports sh, Bash, and Zsh.

Upgrade by running the newer bundle with the same destinations. The installer
builds and verifies an inactive release before atomically selecting it. Existing
flat installations keep their venv at its original path. Reinstall of the same
version and artifact reports `already_installed`. A different artifact at the
same version, or a downgrade through the install command, is rejected.

```bash
bash /path/to/newer-bundle/install.sh
bash /path/to/newer-bundle/install.sh --status
bash /path/to/newer-bundle/install.sh --rollback previous
```

Reuse your `--prefix` and `--bin-dir` for custom destinations. Rollback selects a
retained application release. Workspace databases keep their existing schemas
and contents. Use the [workspace recovery procedure](docs/testing/WORKSPACE_RECOVERY.md)
when restoring workspace data.

Stable public launchers read the active release selection. The private
`cerebro-install.json` records the release, paths, inventory, previous release
and owned PATH edits. The installer's `--reconcile` command refreshes an
outdated receipt. For uninstall, run `cerebro uninstall --dry-run` to preview the
application and launcher paths. Removal requires an exact `DELETE` response
and preserves workspaces.

Installation uses hash-checked offline wheels and rejects unrelated existing
files and symlink destinations. Existing ancestors must belong to your UID or
root, without group/other write permissions, except root-owned sticky directories
such as `/tmp`. Namespaces mapping system ownership to UID 65534 are rejected.
The launcher uses Python `-I -B`, clears legacy Skill discovery, and works outside
the checkout. Do not move an installed venv. Hashes detect corruption, not an
untrusted publisher. The [archived Serbian reference](docs/archive/CEREBRO_DOCUMENTATION.md)
describes Engine 0.2.1.

Use a NEW disposable workspace within trusted, non-writable-by-others ancestors:

```bash
mkdir -m 700 /path/to/new-test-workspace
cd /path/to/new-test-workspace
cerebro modules install contacts
cerebro contacts create -n Marija -s Pavlovic --phone '+381601234567'
cerebro contacts list
```

Workspace selection uses explicit `--workspace`/`-w` name or UUID, or
`--directory`/`-d`; then one unambiguous local layout: `CWD/workspace/`, CWD containing
`.cerebro/`, or CWD being `.cerebro/` (use its parent); then the persisted active CLI
workspace of the current OS user. Invalid local candidates fail without fallback.
No recursive search is performed. Other subdirectories do not
inherit parent registration. With no active choice, standalone discovery and
explicitly authorized installation retain their exact-directory behavior; managed
launchers retain their original destination. Domain operations require a valid
registration and never create one during reads. See [A1 workspace management](docs/WORKSPACES_A1.md)
for XDG storage, names, precedence, consent, retry and integration isolation.

Local probes run in the order listed above. Multiple different local candidates
fail with `workspace_local_conflict`; use an explicit selector to disambiguate.
Discovery is a routing convenience, not an authorization or security boundary.
It does not restrict an agent with unrestricted filesystem or terminal access.

Human-readable Next operation results start with `Workspace: NAME [LOCAL]`,
`[GLOBAL]` or `[EXPLICIT]`; unnamed legacy registrations use the root directory
name. `GLOBAL` means this user's persisted active workspace. JSON operation
envelopes remain unchanged; `workspace status` adds `workspace.source`.
Use `--json` for scripted operation results. Raw workspace path queries and skill
documents retain their formats without workspace headers. Root help, version and
workspace-independent commands do not resolve a workspace.

```sh
cerebro workspace create Personal --yes
cerebro workspace register Office -d /absolute/existing/workspace --yes
cerebro workspace list
cerebro workspace activate Personal
cerebro workspace status
cerebro -w Office modules list
```

Create initializes and enables the 11 approved production modules and shared Graph
infrastructure. Timeline remains explicitly installable. Register preserves existing
workspaces without initializing missing modules. Neither command activates a workspace.
Use `workspace initialize --yes` for explicit initialization/retry and
`modules enable MODULE` / `modules disable MODULE` for availability without data loss.
See [A2 lifecycle and migration requirements](docs/WORKSPACES_A2.md). Existing module
installation and explicit directory arguments remain supported. For example:
`cerebro modules install contacts -d /absolute/path` or
`cerebro contacts -d /absolute/path list`. Direct and legacy group syntax support
this selection. Use an existing path without symbolic links or `..` components
and place workspaces under trusted parents. The workspace must be owned by
the current user and must deny write access to the group and other users.
Both `0700` and `0755` satisfy that mode requirement. Registration creates
`.cerebro` with mode `0700`. It must be user-owned with no group or other
permissions.

On first installation Cerebro displays the module and selected workspace and asks
whether to register and install. `y`/`Y`/`yes`/`YES` confirms, `n`/`N`/`no`/`NO`
or Enter cancels, and `d`/`D` asks for another directory before confirmation.
The default is No. EOF/unavailable input fails with `confirmation_required`.
For an already authorized operation, `--yes`/`-y` explicitly authorizes registration
and installation. A directory selection alone never grants consent.

After installation consent, registration creates local `.cerebro/profile.json`
with the canonical absolute `workspace_root`, compatible `root`, UID, UUID and
schema version. Existing valid legacy `root` registrations remain readable;
identity and additional registration metadata are preserved without rewriting.
All modules share this registration and keep separate `.cerebro/<module>/` storage. Registered
workspaces need no further registration prompt; repeated installation validates
and preserves data. Failed first installations roll back newly created managed
files and registration while preserving pre-existing data. Ctrl-C is handled;
power loss/SIGKILL may require inspection/retry. Existing registered workspaces
and Contacts databases retain their identity; explicit reinstallation migrates legacy storage safely. Invalid/copied/moved
registrations fail without fallback. Workspace selection and registration keep
normal operations in the selected workspace. They do not authenticate callers
or provide a security boundary between agents running under the same Unix UID.
See PRODUCT.md for the workspace isolation model.

Workspace operations wait up to five seconds for a contested lock and return
`workspace_busy` if it remains held. Retry after the other operation finishes.
Existing module receipts retain the legacy skills location used at installation.
For a new module, unset an inherited `HERMES_SKILLS_DIR` that points outside
the selected workspace. A supported legacy override points inside that workspace.

## Command reference

| Command | Purpose |
| --- | --- |
| `modules install companies [-d PATH] [--yes]` | Install Companies and its editable skill |
| `companies [-d PATH] --help` | Discover organization commands |
| `companies create --name NAME [--type TYPE] [--role ROLE]` | Record an organization and return its UUID |
| `companies list` / `companies find [--name TEXT] [--role ROLE]` / `companies get UUID` | List, search, or read organizations |
| `companies update UUID [--phone PHONE] [--clear FIELD]` | Edit fields and replace supplied collections atomically |
| `companies delete UUID [--yes]` / `companies restore UUID` | Move to Trash or restore the original record |
| `companies skill` | Read workspace-specific instructions for AI agents |
| `graph nodes resolve companies:company:COMPANY_UUID` | Resolve an organization to its Graph node |
| `modules install links [-d PATH] [--yes]` | Install Links and seed its editable skill |
| `links [-d PATH] --help` | Discover bookmark commands and filters |
| `links create --url URL --title TITLE [--category CATEGORY] [--tag TAG]` | Save a bookmark and return its UUID |
| `links list` / `links find [--title TEXT] [--tag TAG]` / `links get UUID` | List, search or read saved bookmarks |
| `links update UUID [--url URL] [--clear FIELD]` | Edit bookmark metadata atomically |
| `links delete UUID [--yes]` / `links restore UUID` | Move to Trash or restore the original record |
| `links observations --help` | Record, search and manage timestamped findings about a bookmark |
| `graph nodes resolve links:link:LINK_UUID` | Resolve a saved bookmark to its Graph node |
| `links skill` | Read editable Links instructions for AI agents |
| `modules install assets [-d PATH] [--yes]` | Install or upgrade Assets and register its records in Graph |
| `assets [-d PATH] --help` | Discover asset, type, custom property, and group commands |
| `assets groups create -n "Homelab"` / `groups list` / `groups get GROUP` | Create and inspect [Assets groups](#assets-groups) |
| `assets groups find --query TEXT` / `groups stats [--group GROUP]` | Find groups and count active members |
| `assets groups update GROUP` / `groups delete GROUP [-y]` / `groups restore GROUP` / `groups trash list` | Edit group metadata and manage recoverable Trash |
| `assets types create "Server"` / `types list` / `types get UUID` | Define and inspect workspace-local types |
| `assets types fields add TYPE NAME --type DATA_TYPE` / `fields list TYPE` / `fields get TYPE NAME` | Define and inspect [Assets custom properties](#assets-custom-properties) |
| `assets create "Raspberry Pi 5" --type Server [--group GROUP]` | Record one physical item with optional group membership |
| `assets list [--group GROUP\|--ungrouped] [--type TYPE] [--last N]` | List physical items with compact discovery and combined filters |
| `assets find --name Raspberry [--property NAME=VALUE]` / `assets search --group GROUP` | Search items with combined filters |
| `assets get UUID [--include-deleted]` | Read one asset by stable UUID |
| `assets update UUID [--group GROUP\|--clear-group]` | Change group membership, asset fields or custom properties |
| `assets delete UUID [--yes]` / `assets restore UUID` | Move to recoverable Trash and restore the same identity |
| `assets skill` | Read editable Assets instructions for AI agents |
| `calendar now [--timezone ZONE]` | Read the host clock with no workspace or Calendar requirement |
| `modules install calendar [-d PATH] [--yes]` | Install Calendar and seed its editable skill |
| `calendar today` / `tomorrow` / `week` / `month` / `upcoming` / `past` | Retrieve events overlapping a calendar period |
| `calendar create --title TITLE` / `list` / `find --query TEXT` | Store or search scheduled events |
| `calendar delete UUID --yes` / `restore UUID` / `trash list` | Manage recoverable events |
| `modules install notes [-d PATH] [--yes]` | Install Notes and seed its editable skill |
| `notes create --title TITLE --content TEXT` / `notes get UUID` | Save and read unstructured personal information |
| `notes list --last N` / `notes find --tags TAG` / `notes recent` | Discover notes by ID and title, with optional detailed views |
| `notes append UUID --content TEXT` / `notes update UUID --content TEXT` | Append literal text or replace selected fields |
| `notes pin UUID` / `notes unpin UUID` / `notes stats` | Organize and count active notes |
| `notes delete UUID --yes` / `notes restore UUID` / `notes trash list` | Manage recoverable Notes Trash |
| `notes skill` | Read the editable workspace Notes skill |
| `modules install shopping [-d PATH] [--yes]` | Install Shopping and seed its editable skill |
| `shopping create/list/get/find/update` | Manage and discover shopping lists and wishlists |
| `shopping add/edit/remove/buy/history` | Manage products and record confirmed purchases |
| `shopping delete/restore` / `shopping trash list` / `shopping skill` | Manage recoverable Trash and read the workspace skill |
| `modules install tasks [-d PATH] [--yes]` | Install Tasks and seed its editable skill |
| `tasks [-d PATH] --help` | Discover task and activity commands |
| `tasks create --title TITLE` / `tasks list` / `tasks find --query TEXT` | Plan, list, and search tasks |
| `tasks start UUID` / `tasks finish UUID` / `tasks reopen UUID` | Record activity times or reset the current execution cycle |
| `tasks stats [--group-by weekday\|hour\|activity]` | Query completion statistics |
| `tasks delete UUID --yes` / `tasks restore UUID` / `tasks trash list` | Manage recoverable Trash |
| `modules install bills [-d PATH] [--yes]` | Install Bills and seed its editable skill |
| `bills [-d PATH] --help` | Discover bill, category, provider, recurring and payment commands |
| `bills [-d PATH] providers --help` | Manage provider identities and recoverable deletion |
| `bills [-d PATH] recurring --help` | Manage templates, preview occurrences and generate bills explicitly |
| `bills [-d PATH] status` | Verify SQLite and Bills financial integrity read-only |
| `bills [-d PATH] payments add BILL_UUID --amount AMOUNT --date DATE [--idempotency-key KEY]` | Record a payment with optional replay protection |
| `bills [-d PATH] payments --help` | Record payments, view history and summarize the confirmed balance |
| `bills [-d PATH] statistics --help` | Query currency-separated payments or active obligations for a date interval |
| `bills [-d PATH] statistics compare --help` | Compare totals, counts and applicable payment metrics across two intervals |
| `modules install learning [-d PATH] [--yes]` | Install Learning foundation and editable skill |
| `learning status [--json]` | Validate Learning identity, schema history and database integrity |
| `learning skill` | Read editable Learning Markdown instructions |
| `learning concepts create NAME [--source-kind KIND] [--source-ref REF] [--request-id UUID]` | Create a concept with optional provenance and safe retries |
| `learning concepts show ID` | Read a concept's content revision, provenance and current verification |
| `learning concepts verify ID --expected-revision N --verifier LABEL [--note TEXT]` | Record explicit review of the given revision |
| `learning concepts verification-history ID [--limit N] [--offset N]` | Read a bounded page of verification events |
| `learning [-d PATH] areas --help` | Discover Knowledge Area CRUD, subtree moves and recovery |
| `learning areas list [--parent UUID] [--limit N] [--offset N]` | List one page of roots or direct children |
| `modules uninstall learning [-d PATH] [--dry-run]` | Remove managed Learning files; preserve its database and skill |
| `modules install contacts [-d PATH] [--yes]` | Register if needed; install module and database; discover instructions via CLI |
| `modules list [--json] [-d PATH]` | Discover catalog descriptions and local status, even without registration |
| `modules info contacts [-d PATH]` | Show module details and local status |
| `contacts create --name NAME [options]` | Create a contact |
| `contacts list [short\|standard\|full]` | List contacts as JSON; default `short` |
| `contacts find QUERY [--limit N]` | Substring/fuzzy search; default limit 50 |
| `contacts get ID` | Complete record and current names for its Contacts relationships |
| `contacts update ID [options]` | Partial update |
| `contacts stats` | Totals, groups/tags, last update |
| `contacts recent [--limit N]` | Recent activity; default limit 10 |
| `contacts delete ID` | Confirm exact target, move to recoverable Trash |
| `contacts trash list` | Deleted IDs, names and UTC deletion timestamps |
| `contacts restore ID` | Restore original record and relationships |
| `contacts audit` | Read successful DELETE/RESTORE history |
| `contacts skill` | Print the editable workspace-local Markdown instructions |
| `contacts export FILE` | Export active contact data to new CSV/JSON |
| `contacts import FILE` | Atomically import validated CSV/JSON contacts |
| `modules uninstall contacts [-d PATH] [--dry-run]` | Remove managed module files; preserve data and CLI skill customization |
| `uninstall [--dry-run]` | Remove the running Cerebro CLI installation |
| `service start/stop/enable/disable/status/uninstall` | Legacy service operations |
| `ps` | Legacy engine status shortcut |

`cerebro --help` shows workspace-independent navigation, module management and
Engine administration without resolving a workspace or opening databases.
Use `cerebro capabilities` or `cerebro modules list` to inspect the selected
workspace, and `cerebro MODULE --help` for domain commands. Explicit selectors
apply to operations, not help rendering. Use `cerebro calendar now` to read the
clock without registration or Calendar installation.

Read the [Cerebro Application Skill](docs/skills/cerebro-application/SKILL.md)
with `cerebro skill`. Search the selected workspace with
`cerebro search --query TEXT`, adding `--module MODULE`, `--entity-type TYPE`,
or `--limit N` as needed. Read a result with `cerebro entity get REFERENCE`.
Use `cerebro graph context --node REFERENCE` for recorded associations when
the type participates in Graph. Verify relevance by reading source records.

`cerebro capabilities` and `cerebro skill` work before registration. Use
`cerebro capabilities --module MODULE` to inspect supported operations and
prefer `cerebro MODULE search --query TEXT` for domain-specific filters.
See [preferred syntax and retrieval metadata](docs/CLI_DISCOVERY.md).
Use `cerebro modules list` to discover supported modules and workspace
installation status. An `available` module can be installed with
`cerebro modules install MODULE` after the required authorization.
`cerebro MODULE --help` documents syntax even before installation. Use
`cerebro MODULE skill` for local guidance once the module is installed.

Root help generation is read-only. Hidden commands remain registered and
still enforce their normal workspace and installation checks when invoked.
Help filtering affects presentation only and does not constitute a security
boundary.

In `contacts get ID`, `resolved_relations` includes only Contacts-native
relationships whose target contacts are active. Use the Graph CLI to list
Graph relationships separately. Replace `15` with the contact ID.

```bash
cerebro graph relations list --node contacts:person:15
```

### Common workflows

Run these examples in a disposable workspace. Replace placeholders with IDs
from the relevant command output.

```bash
cerebro contacts create --name Ana --surname Markovic
cerebro contacts find Ana
cerebro contacts update CONTACT_ID --favorite

cerebro learning concepts create "SQL joins"
cerebro learning evidence create "Join exercises" --type practical_task --at 2026-11-23T10:00:00Z
cerebro learning evidence add-concept EVIDENCE_UUID CONCEPT_UUID

cerebro bills create "Electricity" --amount-kind confirmed --amount 1200.00 --currency RSD
cerebro bills payments add BILL_UUID --amount 500.00 --date 2026-11-23 --idempotency-key electricity-001
cerebro bills payments summary BILL_UUID

cerebro bills recurring create "Internet" --frequency monthly --start-date 2026-12-01
cerebro bills recurring upcoming --from 2026-12-01 --through 2026-12-31 --template TEMPLATE_UUID
cerebro bills recurring generate --from 2026-12-01 --through 2026-12-31 --template TEMPLATE_UUID

cerebro graph relate create --from contacts:person:1 --to contacts:person:2 --type KNOWS
cerebro graph relations list
```

The Graph example requires two active contacts. Contacts accepts numeric IDs,
while Learning and Bills accept UUIDs. Graph accepts module-qualified references
such as `contacts:person:1` where the command asks for an entity reference.

Bills uses `confirmed` for a known final amount, `estimated` for a provisional
amount, and `unknown` when the amount is absent. Payment summaries calculate
a balance for confirmed bills. Estimated and unknown bills return
`remaining_amount: null`. A payment requires a known currency. For retries,
send the same payment fields and idempotency key. Use a new key for a new
payment. See [payment retries](docs/bills/B5.2.md) and [statistics](docs/bills/B4B.md).

Before a workspace migration, stop activity in the workspace and create a
backup at a new path outside it. Restore at the original canonical path.

```bash
cerebro-workspace backup --workspace "$workspace" --output "$backup" --offline
cerebro-workspace restore --workspace "$workspace" --backup "$backup" --offline
```

Restoring over an existing workspace requires `--replace`. Read the
[workspace recovery procedure](docs/testing/WORKSPACE_RECOVERY.md) before
replacing an existing workspace.
`cerebro modules contacts ...` remains a compatibility alias using the same
implementation. Known uninstalled modules return `module_not_installed` with
installation/discovery guidance; unknown root commands return `unknown_command`.
Nothing is installed by invoking a data command. Root help provides navigation;
Contacts and Learning command help remains accessible before installation.
`modules list` shows the bundled catalog. Planned Learning domain features are not advertised as commands.

Operation results use JSON stdout, errors JSON stderr and exit 1. Group usage
errors may use Click text and exit 2. Help and cancelled operations exit 0.
Contacts and Learning print skill Markdown directly. Other module skills
return it in `data.markdown`. Discovery is readable text.
Use `modules list --json` for machine-readable inventory.

### New in 0.3.0: Learning foundation

```bash
cerebro modules install learning --yes  # for an authorized installation
cerebro learning status
cerebro learning status --json
cerebro learning skill
```

Learning reuses the existing registration, module lifecycle and shared workspace
selection (including exact CWD/`-d`). Its independent database is `.cerebro/learning/learning.sqlite3`;
editable instructions are `.cerebro/learning/skills/skill.md`. Reinstallation
preserves identity and edits. Status validates without initializing or upgrading.
Current schema v5 includes concepts with Graph delivery, declared provenance,
revision-specific verification and workspace-local create request keys, plus
hierarchical Knowledge Areas and direct many-to-many concept classification
stored solely in Learning. Engine
installation does not migrate workspace databases. In the existing registered
workspace, check `cerebro learning status --json` using the new runtime and then
run `cerebro modules install learning` if an upgrade is required. Inventory
`installed` describes activation. Learning status checks schema readiness.
Install retains its `installation` field and reports the schema transition in
`schema_upgrade`. A future schema is rejected without disabling the module.
See the [Learning architecture](docs/learning/ARCHITECTURE.md#implemented--schema-maintenance).

Design: [architecture](docs/learning/ARCHITECTURE.md),
[database](docs/learning/DATABASE_DESIGN.md),
[future phases](docs/learning/DEVELOPMENT_ROADMAP.md).
Verification results are in the [Learning progress log](docs/learning/PROGRESS.md).

### New in 0.2.1: groups and shared relationships

`contacts groups list/create/add/remove/members/delete` manages registered groups,
including empty groups. Names are Unicode-aware and case-insensitive. For example:

```bash
cerebro contacts groups create "Clients"
cerebro contacts groups add "Clients" 1  # Use an actual contact ID.
cerebro contacts groups members "clients"
```

Repeated add/remove operations are successful no-ops. Group deletion requires
confirmation and removes memberships from active and Trash contacts, preserving
contacts and audit history. A cancelled deletion changes nothing.

Relationships are stored once per contact pair/type and appear from either side.
`contacts update ID --relations JSON` replaces all that contact's connections;
`--relations '[]'` clears them from both sides. `contacts remove-relation A B`
removes all types between those IDs, in either order; repeating it returns
`removed: 0`. Use `contacts find --relation ID --relation-type friend` to match
one connection; type matching ignores case. Other filters still combine with AND.
Existing databases migrate transactionally to schema v6, preserving identity,
contact data, Trash and audit history. Unknown/corrupt schemas are rejected.

A bundle filename alone does not update an installed Engine. Check
`cerebro --version`: this candidate is 0.2.1 and upgrades 0.2.0. Reinstalling
another 0.2.0 bundle would report `already_installed` and keep the old runtime.

### Contacts options and examples

List output has three detail levels, all using `{"status":"success","contacts":[...]}`:

- `cerebro contacts list` or `list short`: ID, name, surname and relations.
- `cerebro contacts list standard`: also middle name, nickname, phone numbers,
  email addresses, company, position, favorite status, groups and tags. Uses canonical
  `phone` and `email` keys without duplicate `mobile_phone`/`personal_email` aliases.
- `cerebro contacts list full`: every existing field, including aliases,
  notes, timestamps and metadata.

All levels omit null fields and empty arrays/objects. IDs, boolean `false` and
numeric `0` remain present when selected. Relations retain structured
`{"type":"friend","target_id":2}` objects. Field names and types are unchanged;
listing does not modify stored records. Empty databases return `contacts: []`.
Only `short`, `standard` and `full` are accepted (case-sensitive); other values,
including numbers, return JSON validation errors on stderr and a nonzero exit.
Use `cerebro contacts list --help` for details.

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
See PRODUCT.md for schema v6, migration, validation, and query semantics.

`contacts find QUERY` searches names, personal email, tags and directly related
active contacts' names in either direction (one hop). Direct matches rank first. Explicit filters use literal, Unicode case-insensitive substrings:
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

### Recoverable deletion and audit

```bash
cerebro contacts find --name Ana
cerebro contacts get 15
# Resolve ambiguous matches and obtain explicit user approval for the displayed ID first.
cerebro contacts delete 15
# JSON target preview on stderr: ID, name, surname, phone; answer y to move to Trash.
cerebro contacts trash list
cerebro contacts restore 15
cerebro contacts audit
```

Delete accepts one positive integer ID, never a name. The default confirmation
is No; Enter, refusal or an invalid response returns `status=cancelled`, exit 0.
EOF or unavailable/incomplete noninteractive input returns `confirmation_required`,
exit 1 without waiting for a pipe writer. Noninteractive callers must provide a
complete explicit response already available on stdin; no `--yes` bypass exists.
The target is revalidated inside the write transaction after confirmation. If it
changed, `contact_changed` requires another inspection and fresh approval.
This prompt does **not** independently authenticate a human or prove user approval.

Schema v4 adds nullable `deleted_at` (UTC ISO 8601 ending in Z), preserving full
records, IDs and stored relationships. List/get/find/recent/stats exclude Trash;
update rejects deleted contacts. Existing relations retain their target IDs;
get omits resolved names for deleted targets until restored. Trash never expires.
Delete/restore update `updated_at` through the existing trigger. Exact duplicate
identities in Trash stay reserved; restore rather than recreate them.

Repeated delete returns `already_deleted`; restore of an active contact returns
`already_active`. Missing IDs return `contact_not_found`, all exit 1 with no event.
Each successful change writes a DELETE/RESTORE event in the same SQLite transaction;
audit failure rolls back both. Events include UTC timestamp, module, contact ID,
and a minimal ID/name/surname snapshot, never phones/emails/notes. Audit update
and delete triggers reject history edits. No standard Contacts purge command exists.
CLI safeguards and triggers are application protections: an agent sharing the
user's Linux UID may directly access database files and can bypass them.

### Editable module skills and storage

```bash
cerebro contacts --help
cerebro contacts skill
# Edit the regular UTF-8 file using your preferred editor:
# .cerebro/contacts/skills/skill.md
```

Help describes executable syntax; skill explains agent workflows. Installation
copies the packaged `catalog/contacts/skillInit.md` only when the local Markdown
is absent. Every skill call reads fresh contents and touches no SQLite database.
Reinstallation and module removal preserve customized Markdown. Missing skills
are not regenerated by reads; restore the file or explicitly reinstall. There
are no skill import/export/edit commands. Markdown cannot grant permissions or
override application validation, confirmation or audit safeguards. Cerebro does
not configure Hermes or depend on it.

Persistent data belongs to `.cerebro/contacts/contacts.sqlite3`; registration stays
in `.cerebro/profile.json`. Code snapshots/receipts remain under
`.cerebro/modules/contacts/` and are never executed. On explicit reinstall, a
validated old `.cerebro/contacts.sqlite3` moves atomically under the workspace lock.
Known schemas migrate transactionally; IDs, relations, Trash, audit and profile
identity survive. Before reinstall, legacy databases remain usable in place.
If both database paths exist, stop and resolve manually; neither is selected or
overwritten. Same-UID hostile filesystem races remain outside the guarantee.

Existing legacy `skills/cerebro-contacts/SKILL.md` (or a receipt's workspace-local
HERMES_SKILLS_DIR location) is copied into the new Markdown only when absent;
the source stays intact. Legacy `.cerebro/contacts-skill.json` is preserved and
included as historical customization for manual review, not executed or silently
discarded. Legacy receipts/path validation remain compatible. Reinstall preserves the validated inert snapshot and its hash; current packaged
code runs the module. Modified snapshots remain protected.

### Contact data import and export

```bash
cerebro contacts export ./contacts.json
cerebro contacts export ./contacts.csv
cerebro contacts import ./contacts.json
```

Both formats use UTF-8; CSV includes a BOM for spreadsheets, a header, and JSON
arrays for groups/tags/relations. Empty optional cells mean null; favorite values
are true/false. Formula-like text and empty strings are JSON-string escaped with
column names in `_json_cells`, preserving values through Cerebro CSV round trips.
JSON format 1 is `{"format_version":1,"contacts":[{"id":1,"name":"Ana"}]}`.
Each record accepts the existing editable contact fields and an optional source
ID. It excludes workspace identity, audit, deletion state and timestamps; these
are local history, not portable contact data. All editable optional fields,
multiple phone/email fields, Unicode and internal relationships round trip.

Only active contacts are exported. Relationships to excluded/deleted targets are
omitted and counted as `omitted_relations`. Import assigns new IDs and returns
`id_map`; relation targets must be IDs inside the imported file, never IDs guessed
from the destination. Validation and insertion use one transaction. Exact
name/surname/phone duplicates, including Trash, reject the entire batch. Matching
names never merge; phone-less records have no reliable identity, so repeated
imports can create separate records. Obtain user intent before reimporting.

Limits: 10 MiB and 10,000 records per transfer. Duplicate JSON keys, unknown
fields, malformed CSV, invalid phones/arrays/relations and unsupported extensions
fail without partial imports. Existing export destinations are never overwritten;
publication is atomic. Traversal, symlink components and special files are rejected.
XLSX and Markdown exports remain future options.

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

Module removal deletes managed code and manifest; historical pre-transition
receipts may also remove their unchanged managed Skill. CLI-mode receipts preserve
legacy Skill files. Registration, database (including Trash/audit), imported guidance,
shared directories and unrelated files persist. Reinstallation restores access. Legacy database-only profiles remain readable;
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

## Calendar

```bash
cerebro calendar now --timezone Europe/Belgrade
cerebro modules install calendar -d WORKSPACE --yes
cerebro calendar -d WORKSPACE create --title "Birthday" --type birthday --all-day --start-date 2026-12-15
cerebro calendar -d WORKSPACE create --title "Dentist" --type appointment --start-at 2026-11-27T10:00:00+01:00 --end-at 2026-11-27T10:30:00+01:00 --timezone Europe/Belgrade
cerebro calendar -d WORKSPACE today
cerebro calendar -d WORKSPACE upcoming --days 7
cerebro calendar -d WORKSPACE skill
```

Calendar records scheduled occurrences and reserved time. Tasks tracks actionable
obligations and confirmed completed activities. Bills owns payment obligations
and deadlines. A Calendar birthday is a single occurrence, and dates stay fixed
across timezones. A timed event requires an explicit UTC offset. Each successful
`create` invocation records one event. Separate invocations may store identical
event content with distinct UUIDs. Installing in a new workspace requires
authorization. For the uninstall confirmation, Graph recovery, and timezone
rules, see the [Calendar CLI contract](docs/calendar/CLI.md).

## Notes

Use Notes for ideas, preferences, observations and unstructured references. It
stores literal UTF-8 text with a required title and optional category, tags and
pin. Each create returns a new UUID. Use the exact workspace CWD or pass `-d`.

```bash
cerebro modules install notes -d "$WORKSPACE" --yes
cerebro -d "$WORKSPACE" notes create --title "Server setup" --content "Runs Debian 12." --tags linux,server
cerebro -d "$WORKSPACE" notes list --last 5
cerebro -d "$WORKSPACE" notes find --tags linux
cerebro -d "$WORKSPACE" notes find --query "Debian" --tags linux --limit 10
cerebro -d "$WORKSPACE" notes append "$NOTE_UUID" --content "Added a 1 TB SSD."
cerebro -d "$WORKSPACE" notes get "$NOTE_UUID"
```

List, find and recent return IDs and titles by default. Use a specific,
searchable title to make selection easy, then use get for the relevant UUIDs.
Add `--view standard` for metadata and previews. Reserve bulk `--view full`
for tasks that need complete matching notes. `list --last N` means most
recently updated and cannot be combined with `--limit` or `--offset`.

Append retains existing text, and update with `--content` replaces it. For
multiline text, Markdown and literal shell expressions, use `--content-stdin`
with a quoted heredoc. Use
`notes:note:UUID` for optional Graph relationships. See the
[Notes CLI contract](docs/notes/CLI.md) for search, views, confirmations,
workspace lifecycle and Graph recovery.

## Shopping

Use an existing list or create a shopping list or wishlist. List, get and
find return compact, paginated records by default. Save the returned UUIDs
for edits and confirmed purchase recording.

```bash
cerebro modules install shopping -d WORKSPACE --yes
cerebro shopping -d WORKSPACE create -n Lidl
cerebro shopping -d WORKSPACE create -n Technology --type wishlist
cerebro shopping -d WORKSPACE add --list Lidl -n "Whole milk 2.8%" --quantity 2 --unit l
cerebro shopping -d WORKSPACE list --last 5
cerebro shopping -d WORKSPACE get Lidl
cerebro shopping -d WORKSPACE edit ITEM_UUID --quantity 3
cerebro shopping -d WORKSPACE buy --list Lidl --item ITEM_UUID --price 450 --currency RSD
cerebro shopping -d WORKSPACE history --list Lidl --last 10
```

Repeated additions of the same pending name, brand and unit return the
existing item. The buy command records the confirmed purchase offline.
List and item Trash, purchase history and Graph identities survive reinstall.
See the [Shopping CLI contract](docs/shopping/CLI.md) for selectors, full
views, monetary precision, Graph and Trash recovery.

## Tasks

Use an existing workspace that meets the ownership and permission
requirements above. Install Tasks with owner authorization.

```bash
cerebro modules install tasks -d WORKSPACE --yes
cerebro tasks -d WORKSPACE create --title "Buy yogurt" --activity-key shopping.yogurt
cerebro tasks -d WORKSPACE list
cerebro tasks -d WORKSPACE start TASK_UUID
cerebro tasks -d WORKSPACE finish TASK_UUID
cerebro tasks -d WORKSPACE create --title "Buy burek" --status finished --activity-key food.burek --completed-at "2026-11-24T07:00:00+01:00"
cerebro tasks -d WORKSPACE list --status finished
cerebro tasks -d WORKSPACE stats --from 2026-11-01 --to 2026-11-30 --timezone Europe/Belgrade --group-by weekday
cerebro tasks -d WORKSPACE skill
```

Use the UUID returned by create for later operations. Record completion only
when confirmed. A historical completion can be recorded directly with its known
time. Use Graph reference `tasks:task:TASK_UUID` to connect a task to another
entity. See the [Tasks CLI contract](docs/tasks/CLI.md) for search, updates,
deletion, recovery, statistics and Graph synchronization.

## Projects

Install Projects in an existing workspace directory. All project commands accept
`-d WORKSPACE` before the subcommand and otherwise use the exact current directory.

```bash
cerebro modules install projects -d WORKSPACE --yes
cerebro projects -d WORKSPACE create --name "Cerebro CLI" --type software --goal "Document local capabilities"
cerebro projects -d WORKSPACE list
cerebro projects -d WORKSPACE find --name Cerebro
cerebro projects -d WORKSPACE get PROJECT_UUID
cerebro projects -d WORKSPACE update PROJECT_UUID --description "Project registry" --status active
cerebro projects -d WORKSPACE update PROJECT_UUID --clear description
cerebro projects -d WORKSPACE delete PROJECT_UUID --yes
cerebro projects -d WORKSPACE trash list
cerebro projects -d WORKSPACE get PROJECT_UUID --include-deleted
cerebro projects -d WORKSPACE restore PROJECT_UUID
cerebro projects -d WORKSPACE skill
```

Names can be shared. Find matches a literal, case-insensitive substring. List
and find sort by creation time, newest first, and exclude Trash. Trash sorts by
deletion time, newest first. Successful single-project commands return the
project in `data`. Lists and search return `data.items`. Errors return a JSON
`code` and `message` on stderr with exit code 1.

Work statuses are `planned` (default), `active`, `paused`, `completed`, and
`archived`. The optional types are `software`, `hardware`, `automation`,
`research`, `personal`, and `other`. Creation and update accept `--description`,
`--type`, `--local-path`, `--repository-url`, `--documentation-path`, `--goal`,
and `--notes` for short project-level context. Repeat `--clear` with JSON field
names, such as `--clear project_type --clear documentation_path`, to set optional
fields to null. Names have a 200-character limit. Description, goal, and notes
each have a 4,096-character limit. Repository URLs have a 2,048-character limit
and use HTTP or HTTPS without embedded credentials. Absolute and relative paths
are literal references up to 4,095 UTF-8 bytes and are never accessed by Projects.

Delete asks for confirmation unless supplied with `--yes` or `-y`. Trash keeps
all project fields and marks the record with `deleted_at`. Restore clears that
timestamp and preserves the UUID, creation time, and work status. Module
uninstall preserves `.cerebro/projects/projects.sqlite3`, so a later reinstall
recovers active and deleted projects, records and revision history.

### Structured project records

```bash
cerebro projects -d WORKSPACE records create --project-id PROJECT_UUID --type decision --title "Database choice" --content "Use SQLite"
cerebro projects -d WORKSPACE records list --project-id PROJECT_UUID --type decision --limit 20 --offset 0
cerebro projects -d WORKSPACE records find --project-id PROJECT_UUID --query SQLite
cerebro projects -d WORKSPACE records get RECORD_UUID --include-deleted
cerebro projects -d WORKSPACE records update RECORD_UUID --expected-revision 1 --content "Use workspace-local SQLite"
cerebro projects -d WORKSPACE records update RECORD_UUID --expected-revision 2 --clear source
cerebro projects -d WORKSPACE records delete RECORD_UUID --yes
cerebro projects -d WORKSPACE records trash list --project-id PROJECT_UUID
cerebro projects -d WORKSPACE records restore RECORD_UUID
```

Run `cerebro modules install projects -d WORKSPACE` to upgrade an existing
Projects database to schema 3 and refresh the shipped skill when its contents
are unmodified. Each existing record starts at a migration baseline. Restore
a project from Trash before accessing its records. See the
[record CLI contract, validation and migration](docs/projects/RECORDS.md).

### Inspect history and roll back record content

```bash
cerebro projects -d WORKSPACE records get RECORD_UUID
cerebro projects -d WORKSPACE records history RECORD_UUID --view short --limit 10
cerebro projects -d WORKSPACE records revisions get REVISION_UUID
cerebro projects -d WORKSPACE records rollback RECORD_UUID --to-revision REVISION_UUID --dry-run
cerebro projects -d WORKSPACE records rollback RECORD_UUID --to-revision REVISION_UUID --expected-revision 3 --change-reason "Restore the verified decision"
cerebro projects -d WORKSPACE records get RECORD_UUID
```

Use the current revision number returned by the full record get whenever an
agent changes a record based on a prior read. Rollback requires that number,
a nonblank reason and explicit confirmation. Obtain owner authorization before
using `--yes`. Effective rollback adds a new current revision and preserves
the existing history and the record's identity and lifecycle. Delete and
restore manage Trash separately. Commands, URLs and file references remain
passive stored text. See the [history and rollback contract](docs/projects/RECORDS.md#revision-history).

### Retrieve project memory

```bash
cerebro projects -d WORKSPACE summary PROJECT_UUID
cerebro projects -d WORKSPACE stats PROJECT_UUID
cerebro projects -d WORKSPACE records recent --project-id PROJECT_UUID --limit 10
cerebro projects -d WORKSPACE records list --project-id PROJECT_UUID --types decision,constraint --from 2026-11-01 --view short
cerebro projects -d WORKSPACE context PROJECT_UUID --query SQLite --limit 20 --view standard --max-chars 12000
```

Recent orders current records by timestamp. Context and other project
retrieval commands use current record state. Use `records history` for
actual revisions. See the [retrieval contract](docs/projects/RECORDS.md)
for date boundaries, views and the character budget.

## Companies

Companies stores organizations. Contacts stores individual people. A Graph
relationship records a connection between entities, such as a person
recommending a company. An organization type describes what a company is
(for example, Bookstore). Roles describe how it works with the user (for
example, supplier and customer). Types and roles are user-defined.

Run commands from the workspace or use `cerebro companies -d PATH COMMAND`.
Installation in a new workspace requires explicit authorization. Installing
Companies does not require any other optional module.

```bash
cerebro modules install companies --yes
cerebro companies create --name Fenix --type Bookstore \
  --role supplier --role customer --phone 012-123-456 --phone '+381 12 123 457' \
  --email orders@example.com --email info@example.com --website https://example.com \
  --address 'Požarevac, Serbia' --working-hours 'Mon-Fri 08:00-19:00'
cerebro companies list
cerebro companies find --name Fenix
cerebro companies find --type bookstore --role supplier --role customer
cerebro companies find --phone 012 --address Požarevac
cerebro companies get COMPANY_UUID
cerebro companies update COMPANY_UUID --phone '+381 12 123 457'
cerebro companies update COMPANY_UUID --clear working_hours --clear emails
cerebro companies delete COMPANY_UUID --yes
cerebro companies list --status soft_deleted
cerebro companies get COMPANY_UUID --include-deleted
cerebro companies restore COMPANY_UUID
cerebro companies skill
```

Replace `COMPANY_UUID` with `data.id` from create or the matching record's `id`
from find. Same-name companies can coexist. List and find return `data.items` newest first with a UUID
tie-breaker. The default scope is active records. Use `--status all` for both
active and deleted records. Search uses case-insensitive substrings for name,
type, phone, email, website, and address. Roles match whole values ignoring case.
All filters, including repeated roles, use AND.

Update retains omitted fields. Repeated `--role`, `--phone`, and `--email`
options replace the supplied collection. Pass the values to keep when removing
individual entries. Use repeatable `--clear` with optional JSON field names
(`organization_type`, `roles`, `phones`, `emails`, `website`, `address`,
`working_hours`, `description`, `notes`). Setting and clearing a field together
is rejected. Values retain their spelling after trimming outer whitespace.
Duplicate roles and emails collapse using Unicode case-insensitive comparison.
Phone duplicates collapse when the trimmed text is identical. Phone formatting
is preserved. Email and HTTP/HTTPS website validation checks syntax offline.
Contact details and working hours are user-supplied.

The private database is `.cerebro/companies/companies.sqlite3` in the workspace.
Uninstall preserves its contents. Reinstall restores module availability.
Workspace selection scopes commands and provides no security boundary between
processes sharing a Unix UID.

### Companies in Graph

The Graph reference is `companies:company:COMPANY_UUID`. Use existing Contact
and Link IDs from the same workspace. Check the workspace type registry and
explicitly create `RECOMMENDED` if needed. Register distinct types for ownership
and employment when those meanings are needed.

```bash
cerebro graph nodes resolve companies:company:COMPANY_UUID
cerebro graph types list
cerebro graph types create RECOMMENDED --description 'The source person recommended the target organization.'
cerebro graph types get RECOMMENDED
cerebro graph relate create --from contacts:contact:CONTACT_ID --to companies:company:COMPANY_UUID --type RECOMMENDED
cerebro graph relate create --from companies:company:COMPANY_UUID --to links:link:LINK_UUID --type RELATED_TO
cerebro graph relations list --node companies:company:COMPANY_UUID
```

Updates, Trash, restore, and reinstall preserve the company UUID, creation time,
and Graph node and relationship identities. Trash hides the company and its
relationships from ordinary active results. Use `graph relations list
--include-inactive` to inspect retained relationships. Restoring the company
makes its relationships usable when both endpoints and the edges are active.

The company change and an outbox revision commit together. A
`graph_sync_pending` error reports the committed UUID in `id` and
`committed: true`. Run `cerebro graph sync` in the same workspace to deliver
pending changes, then verify the record with `companies get` or resolve its
reference with `graph nodes resolve`. Repeat sync safely if delivery was
interrupted.

## Links bookmarks

Run these commands from the workspace, or use `cerebro links -d PATH COMMAND`.
Installation in a new workspace requires explicit authorization.

```bash
cerebro modules install links --yes
cerebro links create --url 'https://docs.espressif.com/?lang=en#start' --title 'ESP32 Documentation' --description 'Official ESP32 documentation' --category Electronics --tag esp32 --tag documentation
cerebro links list
cerebro links find --title ESP32
cerebro links find --category electronics --tag ESP32 --tag documentation
cerebro links get LINK_UUID
cerebro links update LINK_UUID --title 'Espressif Documentation' --tag reference --tag esp32
cerebro links update LINK_UUID --clear description --clear category --clear tags
cerebro links delete LINK_UUID --yes
cerebro links list --status soft_deleted
cerebro links get LINK_UUID --include-deleted
cerebro links restore LINK_UUID
```

Replace LINK_UUID with `data.id` from create. Link records use the Cerebro
JSON success envelope. List and find return `data.items` newest first, with
UUID as a tie-breaker. Search matches URL, title and description by
case-insensitive substring. Categories are free-form and match the whole name
ignoring case. Tags are trimmed, Unicode-normalized and case-folded, and
duplicates collapse. All filters, including repeated tags, use AND. Update
replaces the tag set when `--tag` is supplied. Omitted fields retain their values.

HTTP and HTTPS URLs are stored and compared exactly, including case, query and
fragment. A duplicate returns `duplicate_url` for an active record or
`duplicate_deleted_url` for a record in Trash. The JSON error on stderr
includes `existing_link_id`; exit code is 1. Use that UUID to retrieve, edit or
explicitly restore the original bookmark. Ordinary list and find omit Trash.
Restore preserves the UUID, creation time and metadata.

Links stores data at `.cerebro/links/links.sqlite3` in the selected workspace.
All operations are offline. Run `cerebro links skill` for the workspace's editable
agent instructions.

### Links observations

A bookmark description summarizes the resource. An observation records a finding
from a particular review. Several findings can coexist on one bookmark, even if
they disagree. Cerebro stores them as text and does not verify them or fetch URLs.

```bash
cerebro links create --url 'https://www.raspberrypi.com/documentation/' --title 'Raspberry Pi Documentation'
cerebro links create --url 'https://docs.docker.com/' --title 'Docker Documentation'
cerebro links observations create --link ESP32_UUID --content 'Found the ESP32 hardware reference.'
cerebro links observations create --link PI_UUID --content 'Found the NVMe adapter guide.' --observed-at '2026-11-22T15:30:00Z'
cerebro links observations create --link DOCKER_UUID --content 'The Compose reference includes a services section.'
cerebro links observations list --link PI_UUID
cerebro links observations find --text 'NVMe'
cerebro links observations find --link PI_UUID --text 'NVMe'
cerebro links observations get OBSERVATION_UUID
cerebro links observations update OBSERVATION_UUID --content 'Found the official NVMe adapter guide.' --observed-at '2026-11-22T17:30:00+02:00'
cerebro links observations delete OBSERVATION_UUID --yes
cerebro links observations get OBSERVATION_UUID --include-deleted
cerebro links observations restore OBSERVATION_UUID
```

Use `data.id` from the corresponding create command for each UUID. Content must
be nonblank and can include line breaks. Stored UTF-8 content is limited to 16 KiB.
Supply an ISO 8601 date and time with seconds and a zone, using
`YYYY-MM-DDTHH:MM:SS[.ffffff]Z` or an offset such as `+02:00`. A fraction can
have one to six digits. The CLI stores UTC with six fractional digits and a
`Z` suffix. When omitted at creation, `observed_at` equals `created_at`. Update
preserves the UUID, parent and creation time, and advances `updated_at` when
either editable field changes.

List and find return `data.items`, ordered by observation time descending and
UUID ascending for ties. Find matches a case-insensitive literal content
substring and combines it with `--link` when supplied. Trash hides individual
observations from list and find. Deleting the parent Link preserves its
observations and hides them from results. Restore the parent before reading or
changing its observations. Restoring the parent reveals the previously active
observations. Observations individually moved to Trash need their own restore.

### Links in Graph

Every bookmark has a Graph reference of the form `links:link:<LINK_UUID>`. Use
the bookmark's `data.id` and existing Asset and Learning concept IDs from the
same workspace. Graph owns relationship records and stores node identity and
lifecycle timestamps. Links owns bookmark titles, URLs, tags and observations.
Use `cerebro links get LINK_UUID` for bookmark details. Observations stay in
Links SQLite and have no Graph references.

```bash
cerebro graph nodes resolve links:link:PI_UUID
cerebro graph relate create --from links:link:PI_UUID --to assets:asset:ASSET_UUID --type RELATED_TO
cerebro graph relate create --from links:link:DOCKER_UUID --to learning:concept:CONCEPT_UUID --type RELATED_TO
cerebro graph relate create --from links:link:ESP32_UUID --to links:link:PI_UUID --type RELATED_TO
cerebro graph relations list --node links:link:PI_UUID
cerebro graph sync
```

Updating, deleting, restoring or reinstalling Links preserves node and
relationship identities. Trash hides endpoints and their edges from normal
results. Use `graph relations list --node NODE_UID --include-inactive` for
retained history. Restoring a bookmark makes its edges usable when the edge
and both endpoints are active.

Bookmark writes commit along with a pending Graph revision. A
`graph_sync_pending` error includes the committed bookmark UUID in `id` and
`committed: true`. Recover with `cerebro graph sync` in that workspace. A read
with `graph nodes resolve` may report `graph_sync_required`; direct node
listings can show the last delivered snapshot until synchronization succeeds.
Relationship usability checks the authoritative source lifecycle.

To upgrade a Links 1.0.0 or 1.1.0 workspace, run
`cerebro modules install links -d PATH` with the new CLI. It migrates SQLite
to schema v3 and registers active and deleted bookmarks. If installation is
interrupted, retry the same install. Workspace selection scopes CLI commands.
Agents sharing a Unix UID have the same OS-level access, and workspace
selection provides no authentication boundary between them.

## Assets groups

A type describes what an item is. A group describes where it belongs by location
or purpose. A Raspberry Pi can have type Server and belong to Homelab. An asset
can have one primary group or be ungrouped.

```bash
cerebro assets groups list
cerebro assets groups create -n "Dnevna soba"
cerebro assets groups create --name "Radna soba" --description "Computers and office equipment"
cerebro assets types create Television
cerebro assets create "Samsung OLED TV" --type Television --group "Dnevna soba"
cerebro assets list --group dnevna --type Television --last 5
cerebro assets update ASSET_UUID --group "Radna soba"
cerebro assets update ASSET_UUID --clear-group
cerebro assets list --ungrouped
cerebro assets groups stats --group "Dnevna soba"
```

Group reads and assignments use UUID, exact Unicode case-insensitive name, or a
unique case-insensitive substring, in that order. When a partial match is
ambiguous, retry with a candidate UUID. Group updates, deletion and restoration
use UUIDs or exact names. Move or unassign active members before deleting their
group. Restore a deleted group before restoring an asset that belongs to it.

List, find and search return IDs and names by default, with 20 results per page.
Use `--view standard` for metadata, `--view full` for complete fields and
properties on each page, or `assets get ASSET_UUID` for a complete individual
record. See the [Assets CLI contract](docs/assets/CLI.md) for pagination,
statistics and Trash recovery.

## Assets custom properties

Workspace-local custom fields belong to an Asset Type. To upgrade an existing
workspace, run `cerebro modules install assets -d PATH`. Reinstallation migrates
Assets SQLite to v4 in a transaction. Existing items start ungrouped and retain
asset and type UUIDs, custom properties, timestamps, Trash, Graph identities,
and edits to the workspace skill. Back up the workspace before upgrading if
you need to return to an older schema.

Run `cerebro modules list -d PATH --json` and read
`modules[].integration.module_version` on the entry named `assets`. This is the
Assets version bundled with the running Engine. The same entry's `status` shows
whether Assets is installed in the selected workspace.

Run the examples within the registered workspace. Each type must exist before
you define fields for it.

```bash
cerebro assets types create Server
cerebro assets types fields add Server hostname --type text --description "Local DNS name"
cerebro assets types fields add Server ram_gb --type integer
cerebro assets create "Raspberry Pi 5" --type Server --property hostname=micasa --property ram_gb=8

cerebro assets types create Router
cerebro assets types fields add Router active --type boolean
cerebro assets create "Home router" --type Router --property active=false
cerebro assets find --type Router --property active=false

cerebro assets types create ESP32
cerebro assets types fields add ESP32 flashed_on --type date
cerebro assets create "Workshop sensor" --type ESP32 --property flashed_on=2026-11-23
cerebro assets get ASSET_UUID
cerebro assets update ASSET_UUID --clear-property flashed_on
```

Field names use 1–64 lowercase ASCII letters, digits, or underscores, starting
with a letter. Built-in names are reserved and names must be unique per type.
Use `types fields list TYPE` and `types fields get TYPE NAME` to inspect definitions.

| Type | Accepted values | JSON |
| --- | --- | --- |
| `text` | Up to 4096 Unicode characters, excluding NUL. Empty text is valid. | String |
| `integer` | Signed 64-bit decimal, up to 19 digits with an optional sign. | Number |
| `boolean` | `true` or `false` | Boolean |
| `date` | Valid calendar date in `YYYY-MM-DD` | String |

The Assets JSON envelope and existing fields remain available. Full asset
records include a `properties` object with assigned values. Missing keys indicate unset
fields, while `false`, `0`, and `""` are saved values. Creating or updating an
asset validates every supplied value before saving. An invalid value rejects
the entire operation, including built-in changes and clears. Clearing an
already unset field has no effect.

`find`, `search` and `list` combine repeatable `--property NAME=VALUE` filters with AND,
including any built-in filters. Text matching is case sensitive and exact.
Other values match by type. With no `--type`, each filter matches definitions
that accept its value. Unknown fields and values invalid for all matching
definitions produce errors. Trash is excluded unless requested with `--status`.

Properties survive Trash and restore. Clear all saved custom values in a
separate update before moving an asset to another type. Definitions cannot be
renamed, converted, or deleted. Use a dedicated secret store for credentials.

## Assets in Graph

Assets registers items as `assets:asset:ASSET_UUID` and groups as
`assets:group:GROUP_UUID`. Resolve either reference to find its stable Graph
node UID and lifecycle timestamps. Use Assets get commands to read
domain fields. Group membership is authoritative in Assets SQLite. Users can
create explicit Graph relationships between a group and other entities.

```bash
cerebro graph nodes list --module assets --entity-type asset
cerebro graph nodes resolve assets:asset:PI_UUID
cerebro graph nodes resolve assets:group:GROUP_UUID
cerebro graph relate create --from assets:group:GROUP_UUID --to notes:note:NOTE_UUID --type RELATED_TO
cerebro graph relate create --from assets:asset:PI_UUID --to assets:asset:ROUTER_UUID --type DEPENDS_ON
cerebro graph relate create --from assets:asset:PI_UUID --to learning:concept:DOCKER_UUID --type RELATED_TO
cerebro graph relations list --node assets:asset:PI_UUID
```

Use existing asset, group, note and concept UUIDs. Run `cerebro graph types list` for
relationship types registered in the selected workspace. Updates preserve the
node UID. Trash hides links from normal results. After restore, the same links
are usable if they and both endpoints are active. Uninstall makes Assets nodes
unavailable and preserves their links. Use `graph relations list --node NODE_UID
--include-inactive` for history. Reinstallation reactivates eligible nodes.

Assets commits its domain write and a pending Graph revision together, then
delivers the revision to Graph. If a command reports `graph_sync_pending`, its
error includes the committed record ID. Run `cerebro graph sync` in that workspace
before using Graph again. A resolve can report stale registration, and direct
node listings may show the last delivered snapshot until sync completes.
`cerebro graph reconcile` reports differences without writing. Reinstall
Assets first when upgrading an existing workspace. Installation registers
active and deleted items and groups. Repeat the same installation if Graph delivery
was interrupted during upgrade.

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

### Cerebro Next VM delivery

From this checkout, preview and transfer the DIST-1 x86_64 installation bundle
matching `.artifacts/next/current.json` to `ilija@192.168.122.86`:

```bash
./copy_to_vm.sh --print
./copy_to_vm.sh
```

The matching sealed bundle and its digest are read from
`.artifacts/dist1/candidates/<candidate>/release.json`. Missing or invalid DIST-1
artifacts stop delivery; there is no fallback or rebuild. Add `--legacy-next`
to either command to use the legacy Next testing bundle explicitly.

On the VM, install the published DIST-1 candidate using the `sha256` value
reported by `--print` (the expected digest of `SHA256SUMS`):

```bash
(cd /home/ilija/profiles/ilija/cerebro_next/bundle_for_testing &&
  ./cerebro-install --sha256 TRUSTED_BUNDLE_SHA256 --human)
```

Bundles produced before the rebrand use `./cerebro-next-install` and
`cerebro-next`. For newly built DIST-1 bundles, run `cerebro --version` from
any directory. The installer publishes the command in `~/.local/bin` and reports
when you need to open a new shell for its PATH setup to take effect.

Use `cerebro modules list` for the full workspace module catalog,
`cerebro MODULE --help` for module commands, and
`cerebro capabilities --json` for machine-readable discovery. Graph, global
search and canonical entity retrieval use the same managed workspace as the
Hermes tool groups. See the [CLI output convention](docs/CLI_OUTPUT.md)
for human-readable and JSON output. Run `cerebro workspace` to see that path or
`cerebro workspace --help` for offline backup and restore.

See the [Next delivery guide](docs/testing/NEXT_DELIVERY.md) for candidate
preparation, isolated paths, acceptance and rollback. Run legacy release
delivery from the separate `codex-cli` checkout on `release/cerebro`.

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

### NG5.1 tool integration manager

Use `cerebro tools` for the terminal menu or `cerebro tools list --json`
for integrations and active registry counts. Install with `cerebro tools
install hermes --directory PATH` or `--profile PROFILE`. Read access is the
default; `--allow-write` explicitly grants writes and `--yes` authorizes missing
module initialization. Existing groups and grants survive updates. See
[NG5.1 installation, trust and lifecycle](docs/TOOL_MANAGER_NG51.md) and the
[VM checklist](docs/testing/NG51_REAL_TEST.txt).

Run `cerebro mcp --help` for binding administration and client configuration.
New MCP configurations use the server name `cerebro`. Existing managed Hermes
entries keep their server key and grants.

Managed Hermes MCP setup: `cerebro mcp install --profile personal --workspace personal --allow-write --yes`.
Read-only is the default; profile and workspace names are independent. See
[A4 setup, supported formats and recovery](docs/HERMES_MCP_A4.md).
