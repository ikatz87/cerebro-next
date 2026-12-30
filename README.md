# Cerebro — Overview

Cerebro is a local-first knowledge and productivity application for Linux. It
keeps contacts, notes, tasks, projects and other records in independent workspaces
that you can use from a terminal or expose selectively to an AI agent.

Cerebro was built to give people and their assistants a shared, persistent source
of structured information under the user's control. It suits individuals managing
personal knowledge, developers keeping project context, and operators who want
to automate record keeping with an MCP-compatible client.

## Contents

- [Key Features](#key-features)
- [Available Modules](#available-modules)
- [Architecture](#architecture)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [AI Agent Integration](#ai-agent-integration)
- [Backup and Recovery](#backup-and-recovery)
- [Security and Privacy](#security-and-privacy)
- [Extending Cerebro](#extending-cerebro)
- [Project Status](#project-status)
- [Contributing and License](#contributing-and-license)

## Key Features

- **Local-first data ownership.** Workspaces and SQLite databases live on your
  filesystem. Core operations run offline without a Cerebro account or daemon.
- **Independent workspaces.** Use separate records, settings and module
  availability for different projects or areas of your life.
- **Modular storage and commands.** Enable or disable built-in modules per
  workspace. Modules own their schemas and records.
- **CLI and AI integration.** Use the CLI directly, connect an MCP client over
  local stdio, or integrate the Native Tools interface from a trusted host.
- **Knowledge Graph.** Link supported records across modules and traverse
  explicit relationships for context. Cross-module search also covers registered
  search providers whose records have no Graph nodes.
- **Automatic snapshots and recovery.** Managed workspace changes publish
  validated recovery generations stored outside the workspace.

## Available Modules

Run `cerebro init` in a new workspace directory to initialize all
built-in modules and the shared Graph. Inspect their status with
`cerebro modules list`. Use `cerebro modules disable timeline` or
`cerebro modules enable timeline` to change Timeline availability.
For retained Contacts data reporting `migration_required`, start with the
[read-only migration preview](#retained-contacts-data).

| Module | Setup | What it manages |
| --- | --- | --- |
| [Assets](docs/assets/CLI.md) | Default | Physical items, groups, item types and custom properties. Keep equipment or household inventories. |
| [Bills](docs/bills/B5.2.md) | Default | Bills, providers, recurring templates and payment history. Track obligations and review totals by currency. |
| [Calendar](docs/calendar/CLI.md) | Default | Scheduled events and date-range views. Review upcoming appointments and commitments. |
| <a id="companies"></a>[Organizations](docs/skills/cerebro-agent/references/modules/companies.md) | Default | Organizations, roles, confirmed central and branch contacts, and employment. Use `cerebro organizations`. |
| [Contacts](docs/skills/cerebro-agent/references/modules/contacts.md) | Default | People, contact details, groups and relationships. See the [relationship walkthrough](docs/user-guide/CONTACT_RELATIONS.sr.md) for UX009. |
| [Learning](docs/learning/ARCHITECTURE.md) | Default | Concepts, knowledge areas, study sessions and evidence. Organize study and track review progress. |
| <a id="links-bookmarks"></a>[Links](docs/skills/cerebro-agent/references/modules/links.md) | Default | Bookmarks and timestamped observations. Collect research sources and record findings about them. |
| [Notes](docs/notes/CLI.md) | Default | Free-form notes, tags and pins. Capture ideas, drafts and reference material. |
| [Places](docs/skills/cerebro-agent/references/modules/places.md) | Default | Physical places, searchable cities and optional coordinates. Use `cerebro places`. |
| [Projects](docs/projects/RECORDS.md) | Default | Projects, structured records and revision history. Preserve decisions and project context. |
| [Shopping](docs/shopping/CLI.md) | Default | Shopping lists, wishlists and purchase history. Plan purchases and track what was bought. |
| [Tasks](docs/tasks/CLI.md) | Default | Tasks, priorities and activity timestamps. Track work from planning through completion. |
| [Timeline](docs/user-guide/TIMELINE.sr.md) | Default | Chronologies, branches and historical events. See also [contextual linking](docs/TIMELINE_TL2.md). |

In UX010, `cerebro timeline overview UUID`, `events` and `context` include
descendants by default. Use `--no-descendants` for the previous direct events
and context scope. Read `complete`, `incomplete_sections` and `continuations`
in JSON. Context offsets page edges only. Continue the history preview through
`events --recent`. A single authorized Branch or Event placement change inside
its Timeline requires the current `--expected-updated-at` from `get --json`.

<a id="assets-custom-properties"></a>
<a id="assets-in-graph"></a>

Assets property definitions belong to an asset type. Define a field before
assigning it, and use `--property NAME=VALUE` on create or update.
Supported field types are `text`, `integer`, `boolean` and `date`. See the
[Assets CLI guide](docs/assets/CLI.md) and
[Assets agent reference](docs/skills/cerebro-agent/references/modules/assets.md).

## Architecture

```mermaid
flowchart TD
    CLI["Cerebro CLI"] --> Engine["Engine and workspace lifecycle"]
    Agent["AI client or trusted host"] --> Tools["MCP stdio / Native Tools"]
    Tools --> Engine
    Engine --> Modules["Registered modules"]
    Modules --> Data[("Module-owned SQLite databases")]
    Modules -->|Entity lifecycle via Graph Protocol| Graph["Workspace Knowledge Graph"]
    Graph --> Index[("Graph SQLite database")]
    Engine -->|Managed changes| Recovery["Recovery"]
    Data --> Recovery
    Index --> Recovery
    Recovery --> History[("Recovery generations outside the workspace")]
```

The Engine resolves the workspace, coordinates module lifecycle, and routes
commands and tool calls. Modules own authoritative domain data. The Graph
maintains entity identities, lifecycle state and explicit relationships using
adapters that follow [Graph Protocol v1](docs/graph/PROTOCOL_V1.md). Recovery
captures module data, Graph and workspace metadata together.

Clients call structured operations through MCP or Native Tools. Model selection,
inference and conversation handling belong to the client. Cerebro can run from
the CLI without a model, and integrations can choose their own model and agent
framework. [Architecture documentation](docs/AI_NATIVE_ARCHITECTURE.md)

## Installation

### Internal BTS 1.0.0a5 offline trial

The following clean-install procedure belongs to the earlier A5 trial.
For UX011 use the [current tester handoff](docs/testing/NEXT_TESTER_README.md).
Ilija owns product decisions. Hermes performs VM checks and installation.
Use one clean Linux x86_64 target with glibc 2.34 or newer. If any Cerebro
installation exists, stop and preserve it and its data. This trial excludes
upgrades and side-by-side versions.

Use the extracted bundle from the approved delivery. Obtain the expected
SHA-256 of `SHA256SUMS` independently from Ilija through a trusted channel.
Follow the [tester procedure](docs/testing/NEXT_TESTER_README.md) to
authenticate the bundle, including the installer, before executing it.
Replace the example path and digest below. Run as the ordinary installing
user from any directory.

```sh
/putanja/do/linux-x86_64/cerebro-install --sha256 OCEKIVANI_SHA256 --human
```

The installer checks the manifest digest before loading the bundled runtime
or installer code. It installs offline under `~/.cerebro/app`. If the short
commands are unavailable on PATH, publishing system launchers via `sudo`
requires separate administrator approval. Stop on missing approval, a
conflict or any error. Preserve diagnostics and any private installation
left by failed activation.

After success, expect `cerebro --version` to report `1.0.0a5` and
`cerebro-manage status --human` to report `Application installed.`
Only with separate workspace approval, run `cerebro init` in the chosen
private directory. Verify the absolute path first. In BTS-UX-004 source, a new
empty private directory runs directly. For existing contents, type `yes` at the terminal.
Its files enter Recovery. See [workspace initialization](docs/WORKSPACE_INIT.md)
and the [Serbian guide](docs/user-guide/README.sr.md#čista-instalacija-internog-bts-paketa).

### Other delivery paths outside the internal trial

The Git, online, general offline and legacy procedures below are independent
of the internal 1.0.0a5 trial. Do not combine them or install a second version.

#### BTS Linux x86_64 candidate from Git

From a clean, full checkout on `delivery/bts-installer-001` (ordinary
`git clone -b delivery/bts-installer-001`, with all remote branches), run:

```sh
sh ./install.sh --from-git --human
```

Use a regular user on Linux x86_64 with glibc 2.34 or later, Git, Python 3.12
with venv and ensurepip, and standard shell utilities. Put `$HOME/.local/bin`
on the PATH inherited by new processes before installing. The script first
fetches locked wheels from PyPI and the locked private Python archive from
GitHub. It builds and verifies a bundle in a temporary private directory,
then installs from that bundle offline and removes the temporary files.
The application and dependencies live under `~/.cerebro/app`. The installer
publishes `cerebro` and `cerebro-manage` in `~/.local/bin` on the supported
user PATH. A new process with that PATH can run `cerebro --version`.

Use the user PATH above for a private installation. System launcher
publication is a separate privileged operation documented in the
[A5 installation guide](docs/INSTALLATION_A5.md). No global pip, system Python
changes or shell profile edits are needed. This candidate awaits independent
acceptance. For a separately delivered verified bundle, use the A5 offline
command with its trusted checksum manifest digest.

#### Managed distribution

The managed distribution supports **64-bit Linux on x86_64 and aarch64
(ARM64)** with glibc 2.34 or newer. Bootstrap verification requires system
Python 3.11 or newer. Online installation also needs `curl`, `openssl` and
`sha256sum`. The installed application uses a bundled private
Python 3.12 runtime. Installation runs as an ordinary user and requires disk
space for retained releases and workspace recovery generations. Windows and
macOS are outside the supported installation scope.

The online installer uses the same command for a clean install and for an
upgrade. After the official endpoint is published, use its base URL in
`CEREBRO_INSTALL_URL`:

```sh
curl -fsSL "$CEREBRO_INSTALL_URL/install.sh" | sh
curl -fsSL https://github.com/ikatz87/cerebro-next/releases/download/v1.0.0-alpha.4/install.sh | sh -s -- --version v1.0.0-alpha.4
```

The second command shows how to select an exact published tag, including an
Alpha tag. Add `--prefix /absolute/path` for an existing custom installation
or `--verbose` for diagnostic output. A fresh BTS installation defaults to
`~/.cerebro/app`. The installer can publish commands in the supported
user directory `~/.local/bin`. If the short command is inactive on PATH,
use the absolute private command printed by the installer. Check the
[public distribution guide](docs/PUBLIC_DISTRIBUTION.md) for publication
status and offline options.

For offline installation, obtain an approved bundle for your architecture and the expected SHA-256
of its `SHA256SUMS` file through a trusted channel. Substitute that digest before
running these commands from the extracted bundle directory.

```sh
printf '%s  SHA256SUMS\n' 'TRUSTED_BUNDLE_SHA256' | sha256sum --check --strict &&
  sha256sum --check --strict SHA256SUMS &&
  ./cerebro-install --sha256 TRUSTED_BUNDLE_SHA256 --human
```

Continue only after both checksum checks report success. Use the launcher
reported by the installer for the following commands. See the
[installation guide](docs/INSTALLATION_A5.md).

```sh
cerebro-manage status --human
cerebro --version
```

| Operation | Command |
| --- | --- |
| Upgrade from another verified bundle | `cerebro-manage upgrade --bundle /path/to/verified-bundle --sha256 TRUSTED_BUNDLE_SHA256 --human` |
| Select the previous retained application release | `cerebro-manage rollback --human` |
| Recover an interrupted application installation | `cerebro-manage recover --human` |
| Verify installed runtimes | `cerebro-manage verify-runtimes --human` |
| Uninstall the application | `cerebro-manage uninstall --human` |

The digest for an upgrade must match the new bundle. Application rollback
selects application code and leaves workspace data and schemas in place.
Uninstall removes managed public launcher links and preserves workspaces
and the private recovery manager. See the
[installation lifecycle guide](docs/INSTALLATION_A5.md#upgrade-rollback-recovery-and-uninstall)
for recovery and custom prefixes.

Source checkouts with a prepared offline wheelhouse can also use the legacy
`bash install.sh` workflow, which requires system Python 3.12+ with
`venv` and pip. See [legacy installation](docs/testing/INSTALLATION.md).

## Quick Start

Run from an owner-controlled directory outside any registered workspace, using
an unused name and destination. The example creates a new workspace and keeps
all operations explicitly scoped to it.

```sh
cerebro workspace create Demo --directory "$PWD/demo-workspace" --yes
cerebro -w Demo contacts create --name Avery --surname Morgan
cerebro -w Demo contacts list
cerebro -w Demo contacts get CONTACT_ID

cerebro -w Demo tasks create --title "Plan the workshop"
cerebro -w Demo notes create --title "Workshop outline" --content "Draft the agenda."
cerebro -w Demo search --query workshop
```

Replace `CONTACT_ID` with the ID from Contacts and `NOTE_UUID` with the ID
returned by Notes. In a new UX009 workspace, read the Contacts vocabulary with
`cerebro -w Demo contacts relations types --json`. Use
`cerebro -w Demo contacts relations list CONTACT_ID --json` for current roles
and `history` for an explicit historical view. A Contacts role creates no
Graph edge. To link the person to the note, create an explicit Graph link
and inspect the contact's Graph relationships.

```sh
cerebro -w Demo graph relate create \
  --from contacts:contact:CONTACT_ID \
  --to notes:note:NOTE_UUID \
  --type RELATED_TO
cerebro -w Demo graph relations list --node contacts:contact:CONTACT_ID
```

Next CLI commands use the exact current directory or one explicit selection.
Use `-d DIRECTORY` for a path or `-w NAME_OR_UUID` for a registry entry.
The CLI does not search parent directories or fall back to a previously
activated workspace. Check the root and UUID before making changes.

| Source shown by the CLI | Example |
| --- | --- |
| `EXPLICIT` | `cerebro -w Demo workspace status` |
| `LOCAL` | `(cd demo-workspace && cerebro workspace status)` |

Use `--directory` for explicit path selection and `--json` for machine-readable
operation results. See [workspace initialization](docs/WORKSPACE_INIT.md) and
[Graph relationships](docs/graph/RELATIONSHIPS.md).

### Retained Contacts data

In UX011 source, the local owner can move a validated Contacts schema 9
workspace to schema 10 in place. From the existing registered directory,
start with read-only commands.

```sh
cerebro workspace status --json
cerebro workspace migrate --help
cerebro workspace migrate --module contacts --preview
cerebro workspace migrate --module contacts --preview --json
```

Check the exact target and the relationships that need decisions. Use
`--details` for full IDs and labels. Sorted legacy endpoints cannot tell
you who held which role. Follow the [Serbian user guide](docs/user-guide/WORKSPACE_MIGRATION.sr.md)
or the [proposal and Recovery procedure](docs/WORKSPACES_A2.md#migration-requirements)
before proceeding. Even an all-safe plan requires a private mapping file,
a separate review and local owner confirmation. Preview makes no changes.
Verified source protection precedes conversion. Recheck status and both
directions afterward.

`--module contacts` is required. Current schema 10 returns `changed=false`.
Other versions and damaged sources are refused. Individual built-in install
and uninstall remain unavailable. Neither `init` nor `modules enable` migrates
retained Contacts. Keep the original workspace intact.

### Read results in the Next CLI

In BTS-UX-005 source (1.0.0a5), ordinary lists put names, status, deadlines
and amounts first. For example, check the next appointment in a registered
workspace, then obtain its full ID if you need to open the record.

```sh
cerebro calendar upcoming --timezone Europe/Belgrade
cerebro calendar upcoming --timezone Europe/Belgrade --details
cerebro calendar upcoming --timezone Europe/Belgrade --json
```

Both timed endpoints use the view timezone. A winter start at 07:30 UTC
appears at 08:30 in Belgrade. All-day dates stay fixed. A single event uses
its known zone or the existing system/UTC fallback. Stored instants and JSON
stay in UTC. `--details` shows IDs and technical fields supplied by that
command and view. It does not fetch more records, repeat the action or grant
permission. You can also put it before the module or subcommand. `--json`
takes precedence when both flags are present.

Use the complete ID from creation, search or a detailed list. For example,
`cerebro projects context PROJECT_UUID --type decision` reports matching and
returned counts, omissions by limit or character budget, and truncated
previews. Use `--view full` for full record text within the same budget.
Timeline remains the history view. See the [user guide](docs/user-guide/README.sr.md).

### Local Inbox

Use the Inbox in a registered workspace to leave a message for a later CLI
invocation. The title and body must each contain at least one non-whitespace
character. Both are stored as literal text, including whitespace and line breaks.

```sh
cerebro inbox add --title "Follow up" --body "Review the synthetic example." --json
cerebro inbox list --unread
cerebro inbox get MESSAGE_ID
cerebro inbox mark-read MESSAGE_ID
```

Each message has a UUID, a UTC creation time, and a status of `unread` or
`read`. Listing shows the newest messages first. Reading a message leaves its
status unchanged. Marking it read is idempotent, and the message remains in the
unfiltered list. Use `cerebro inbox --help` for command discovery and pass
`--json` to any of the four commands for structured output.

## AI Agent Integration

Use `cerebro MODULE --help` for domain commands and `cerebro modules --help`
for module administration. Agent onboarding uses `cerebro mcp --help` and
explicit workspace grants. The former `cerebro tools` commands now report
`native_tools_retired`.

Manual configuration is the primary way to connect an MCP client. After
[installing Cerebro](#installation), create or select a workspace. For the Demo
workspace from [Quick Start](#quick-start), authorize a read-only Notes binding.

```sh
cerebro mcp binding create --workspace Demo --client-profile manual:demo --module notes --yes
cerebro mcp binding show BINDING_UUID
cerebro mcp config --binding BINDING_UUID
```

Replace `BINDING_UUID` with the creation response's `data.id`. Merge the
exported launcher, arguments and environment into your client's configuration,
then start the client and verify that it discovers `cerebro_notes_search`.
Creating a binding authorizes access without editing or starting the client.

The [MCP integration guide](docs/MCP_INTEGRATION.md) covers generic JSON, manual
Hermes YAML, optional managed Hermes setup, testing and binding administration.
After a clean reinstall, use the [stale binding procedure](docs/MCP_INTEGRATION.md#revoke-a-stale-binding)
to permanently revoke obsolete grants before creating replacements.
See also the separate [Native Tools integration](docs/NATIVE_TOOLS_NG62.md).

## Backup and Recovery

### Shared Recovery in internal 1.0.0a5

The local owner can manage [user-defined modules](docs/modules/DECLARATIVE_DEFINITIONS.md)
with `cerebro definitions`. After initialization, run the local terminal command
`cerebro definitions prepare-recovery` once per workspace. Grant rights
for each module and confirm activation separately. Keep automatic backup
enabled. Ordinary writes, including Notes edits, are refused without it
after enrollment, even before the first activation.

For example, update a note and a user-defined record in the same workspace,
then run `cerebro recovery snapshot --workspace "$PWD"` from its root.
The new generation covers both changes and Graph state. See the
[worked example](docs/user-guide/TUTORIAL.sr.md#prva-priprema-i-prvi-zapis).
Restore for enrolled workspaces is internal only, offline, owner-approved
and limited to the absent original path and one restore lineage with exact
retries. Never remove a workspace to attempt it.

### Workspaces without user-module enrollment

Managed changes publish full recovery generations that include the workspace
registration, module databases, Graph, pending Graph deliveries and supported
workspace files. An existing workspace receives a baseline before its first
protected write when it has no valid generation. Reads and no-op operations
publish no mutation generation unless they perform a persistent change.

The recovery store is outside the workspace and indexed by workspace UUID.
If the workspace directory is accidentally deleted, surviving generations can
restore it to its original canonical path under the original Unix user. Stop
all writers before restoration and select a generation by ID to restore a
historical state. Record the workspace UUID outside the workspace so you can
locate its history after deletion.

Use the same Unix account and XDG state environment as the original workspace.
Discover its UUID, inspect storage and effective settings, and select a
generation from the verified history.

```sh
cerebro recovery catalog
cerebro recovery status --workspace-id WORKSPACE_UUID
cerebro recovery list --workspace-id WORKSPACE_UUID
cerebro recovery snapshot --workspace /absolute/workspace
cerebro recovery restore --workspace-id WORKSPACE_UUID \
  --generation-id GENERATION_UUID --offline --yes
```

If the original workspace still exists, `--replace` explicitly authorizes
replacement and preserves the prior directory at the reported path. The original
parent directory must exist.

Automatic backup is enabled by default. The workspace owner can disable it,
continue creating manual snapshots, and re-enable it with a fresh baseline.
Retention cleanup is disabled by default. Use `cerebro recovery cleanup` to
preview exact generation IDs and review the plan before authorizing deletion.
See [workspace backup and retention](docs/RECOVERY_RETENTION.md) for settings,
manual protection, reprotection and the dedicated policy command. Keep a separate
[offline backup](docs/testing/WORKSPACE_RECOVERY.md) for disk loss.

## Security and Privacy

Workspaces use a private `.cerebro/` directory. Registration and managed
databases validate the workspace identity, canonical path and Unix owner.
Cerebro checks ownership and permissions on managed files and rejects unsafe
layouts. Workspace resolution selects where commands operate. It does not isolate
processes running under the same Unix account.

MCP checks the binding and its grants when listing or invoking tools. Revoking
or changing a grant invalidates the running process's saved binding revision.
Permissions apply to calls made through Cerebro. A client with terminal or
filesystem access may have separate access, and a client configured with a
remote model can transmit data it reads. Workspace databases and recovery
archives are unencrypted. External writes, external exports and application
or MCP configuration changes fall outside automatic workspace mutation
protection. [Workspace boundaries](docs/WORKSPACES_A1.md) ·
[MCP authorization](docs/WORKSPACES_A3.md)

## Extending Cerebro

Production modules are bundled and explicitly registered in trusted Python
composition. A module owns its database, migrations and domain operations.
The Engine supplies workspace lifecycle and exposes adapters through the public
`cerebro.module_sdk`. CLI and agent tools have explicit composition points.
Production storage also needs to participate in the managed mutation and
recovery contracts.

Start with the [module authoring guide](docs/modules/MODULE_AUTHORING.md) and
[Graph Protocol v1](docs/graph/PROTOCOL_V1.md). The
[example inventory module](tests/protocol_v1/example_inventory.py) is a
test-only Graph reference. For production work, verify lifecycle authorization,
schema upgrades, Graph identity, recovery behavior and packaged execution in
a disposable workspace. Follow the [development workflow](WORKFLOW.md).

## Project Status

UX011 is implemented in internal `1.0.0a5` source. Focused VM checks used
synthetic workspaces. Final source review, package and installation checks,
owner decisions and migration of the existing test workspace remain open.
Earlier results below apply only to their respective checkpoints.

Cerebro is in pre-Alpha development. The rebrand checkpoint has manual VM
acceptance for clean managed installation, workspace and Graph identity
preservation, repeat installation and automatic snapshots. Recovery stabilization
also has recorded VM and independent Hermes MCP coverage within its tested scope.
Cross-version upgrade acceptance and final release verification remain open.
Published tool coverage varies by module and interface.
[Roadmap and acceptance history](ROADMAP.md)

## Contributing and License

Read [AGENTS.md](AGENTS.md) and [WORKFLOW.md](WORKFLOW.md) before changing code.
Use a task branch, preserve existing workspace and protocol contracts, and run
focused tests for the paths you change. Obtain owner approval for integration
and release publication.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip install --require-hashes -r scripts/requirements-runtime.txt
.venv/bin/python -m pytest -q tests/protocol_v1/
.venv/bin/python -m ruff check
```

Use trusted local wheels for offline development. Installation tests need a
prepared runtime wheelhouse as described in the
[development workflow](WORKFLOW.md).

<a id="cerebro-next-vm-delivery"></a>

For maintainer-managed VM delivery, follow the
[Next delivery procedure](docs/testing/NEXT_DELIVERY.md). The documentation
index lists the domain guides and test procedures. [Documentation index](docs/README.md)

This repository does not declare a project license. Contact the project owner
for reuse or redistribution terms.

### Forge and Workflows

Use `cerebro forge` for reviewed local scripts and `cerebro workflows` for
saved manual triggers and linear execution plans. See the
[Forge and Workflows guide](docs/modules/FORGE_WORKFLOWS.md) for CLI requests,
examples, approval and offline executor requirements.
