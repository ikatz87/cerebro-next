# Discovering the Cerebro CLI

Run `cerebro --help`, then `cerebro skill` for the official Application Skill.
`cerebro capabilities` emits JSON with known modules, declared entity types,
installation status and module skill availability. It works before workspace
registration. Use `cerebro capabilities --module MODULE` for primary operations
and prerequisites. The result uses command tokens after `cerebro`. Use
`cerebro -d WORKSPACE ...` consistently when selecting a workspace from elsewhere.

## Discover and retrieve across modules

Run `cerebro skill`, then `cerebro search --query TEXT`. Copy a result's
`reference` into `cerebro entity get REFERENCE`. For Graph participants, use
`cerebro graph context --node REFERENCE` to inspect recorded associations.
Open the source records to assess their relevance. See the
[AI-Native Architecture](AI_NATIVE_ARCHITECTURE.md) for filters, coverage,
response fields and phase acceptance criteria.

## Preferred record commands

Use named fields for creation, a positional source record ID for exact reads,
and `search` to find records by text or relevant filters. Legacy commands
including `find`, Learning `concepts show`, and positional names for Assets,
Bills and Learning still work. Search filters are intentionally domain-specific.
All table entries are arguments after `cerebro`.

| Module | Create | Exact read | Search |
| --- | --- | --- | --- |
| Assets | `assets create --name NAME --type TYPE` | `assets get UUID` | `assets search --query TEXT` |
| Bills | `bills create --name NAME` | `bills get UUID` | `bills search --query TEXT` |
| Calendar | `calendar create --title TITLE --start-at START --end-at END` | `calendar get UUID` | `calendar search --query TEXT` |
| Companies | `companies create --name NAME` | `companies get UUID` | `companies search --query TEXT` |
| Contacts | `contacts create --name NAME` | `contacts get INTEGER` | `contacts search --query TEXT` |
| Learning | `learning concepts create --name NAME` | `learning concepts get UUID` | `learning search --query TEXT` |
| Links | `links create --url URL --title TITLE` | `links get UUID` | `links search --query TEXT` |
| Notes | `notes create --title TITLE --content TEXT` | `notes get UUID` | `notes search --query TEXT` |
| Projects | `projects create --name NAME` | `projects get UUID` | `projects search --query TEXT` |
| Shopping | `shopping create --name NAME` or `shopping add --list LIST --name NAME` | `shopping lists get UUID` or `shopping items get UUID` | `shopping search --query TEXT` searches items |
| Tasks | `tasks create --title TITLE` | `tasks get UUID` | `tasks search --query TEXT --status all` includes active and finished tasks |

These record operations emit JSON by default. Use `--json` where documented
for a command that otherwise uses a human display, such as `modules list --json`.
`skill` and `graph skill` print Markdown. Module skills preserve their existing
output format and workspace customizations. The capability catalog describes
primary operations. Use exact command help for complete option sets.

## Graph result navigation

1. Find a relevant result with universal search. Use its reference, such as
   `tasks:task:TASK_UUID`, to read the owning record.
2. Run `cerebro graph context --node tasks:task:TASK_UUID --depth 1 --limit 20`.
3. Read relevant nodes with `entity get REFERENCE`. For specialized reads,
   follow a node's `retrieval` metadata. Append arguments in order and then
   any `flags`. Pass each token as a separate process argument.
4. Use targeted domain reads for gaps and report facts separately from conclusions.

Before, a Contacts node in context exposed `module_key`, `entity_type`,
`node_uid`, and `entity_uid`. The Contacts integer was absent. Now a node can
also include the following fields, illustrated with disposable values.

```json
{
  "module_key": "contacts",
  "entity_type": "contact",
  "node_uid": "96029774a3af466faed689d18221b55a",
  "entity_uid": "f0eb06b4e0b74114a0565b327061e713",
  "local_id": 12,
  "reference": "contacts:contact:12",
  "retrieval": {
    "command": ["contacts", "get"],
    "arguments": [{"name": "contact_id", "type": "positive_integer", "value": 12}]
  }
}
```

`node_uid` is the workspace Graph node ID. `entity_uid` is the owner's stable
identity used for Graph registration. `local_id` is what the owning CLI takes.
Some source modules use the same value for `entity_uid` and `local_id`.
`reference` is the canonical percent-encoded Graph reference for the local ID.
A Learning concept's hint uses `learning concepts show UUID`. An Asset's hint
uses `assets get UUID`.

The added fields appear in `graph context`, `graph nodes resolve` and
`graph nodes get` when authoritative source IDs can be read. `graph nodes list`
remains a registry inventory. Use `nodes get NODE_UID` for targeted navigation.
Unavailable nodes have no retrieval hint. A metadata-only `nodes get` can
include `navigation_error` if source reads fail. A retained node may provide
`--include-deleted`. Completed Tasks remain active in Graph until moved to Trash.
If a record type is unsupported, continue with other relevant supported nodes.

## Error recovery

Previously, `cerebro tasks search router` had no public equivalent and the
corresponding incorrect `tasks find router` reported a missing option.
Now a missing query option reports its parameter and targeted help
(the original error and message strings are also present).

```json
{
  "status": "error",
  "code": "invalid_arguments",
  "expected": {"name": "query", "type": "text"},
  "recovery": {"command": ["tasks", "search", "--help"]}
}
```

An invalid Contacts ID identifies the positive integer and names the Graph
`local_id` as its source. Missing Asset Types point to `assets types list`.
An unavailable Graph adapter points to `capabilities` to check supported types
and local installation. Error codes and exit statuses for existing commands
are preserved. Use recovery hints in the selected workspace and obtain
authorization for installation or a synchronization write.

`unsafe_permissions` comes from a directory owner or mode check. Verify the
exact workspace is owned by the ordinary user, unwritable by group and other,
and that its existing `.cerebro` tree is private. Registration requests mode
0700 for new `.cerebro` storage. The shell installer checks its destination
ancestors independently, before workspace initialization. `invalid_skills_path` can
indicate an invalid `HERMES_SKILLS_DIR`, a symlink, unsafe permissions or a
path outside the selected workspace. New installations of bundled modules
that have no legacy skill import can use private skill storage when an
unrelated default `skills/` path is invalid. Explicit overrides, existing
receipts and Contacts legacy skill import retain validation. Existing paths and
permissions are preserved.

## Projects upgrade

Projects 1.4.0 adds schema 4 and the `project` Graph type. Schema 3 domain
records and history remain readable before backfill. Run
`cerebro modules install projects` to backfill, including in a project-only
workspace that has no Graph database. If Graph already exists, `cerebro graph sync`
also backfills Projects. A Project registry write can backfill as part of
delivery. Existing project IDs, records, revisions and Trash states persist.
Graph stores identity and lifecycle metadata and relationships. Project records
and revisions remain in module storage. Project restore retains the same
Graph node and its relationships. Use registered types such as `PART_OF`
from a Task to its Project or `USES` from a Project to an Asset.

Engine rollback selects the former executable. Schema 4 is a forward
Projects migration, so an older executable cannot open a migrated Projects
database. Keep a separate workspace backup if testing rollback. Graph
Protocol 1.0.0, existing identities, SDK payloads and Graph schema are unchanged.
