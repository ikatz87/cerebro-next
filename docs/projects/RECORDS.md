# Projects structured memory and retrieval

Projects 1.2.0 stores project memory in the workspace's existing
`.cerebro/projects/projects.sqlite3`. Humans and agents can use records to
keep decisions, findings, and other structured context across sessions.
Projects identifies the work and owns its memory. Tasks describe work to do.
Notes capture general-purpose information. P2 implements project records and
keeps the original short P1 project-level `notes` field.

## CLI

Use `cerebro projects [-d WORKSPACE] records COMMAND`. Select the exact
registered workspace. With no `-d`, the CLI uses the exact current directory.
The `cerebro modules projects` alias also works. Install with
`cerebro modules install projects -d WORKSPACE`. Registration of a new
workspace requires explicit consent (`--yes` or a manual affirmative reply).

| Command | Arguments and options |
| --- | --- |
| `create` | `--project-id UUID --type TYPE --title TEXT --content TEXT [--source TEXT] [--created-by TEXT]` |
| `list` | `--project-id UUID [TYPE_FILTER] [DATE_FILTER] [--view VIEW] [--include-deleted] [--limit N] [--offset N]` |
| `get` | `RECORD_UUID [--include-deleted] [--view VIEW]` |
| `find` | `--project-id UUID --query TEXT [TYPE_FILTER] [DATE_FILTER] [--view VIEW] [--include-deleted] [--limit N] [--offset N]` |
| `recent` | `--project-id UUID [TYPE_FILTER] [--sort created\|updated] [--limit N] [--view VIEW]` |
| `update` | `RECORD_UUID [--type TYPE] [--title TEXT] [--content TEXT] [--source TEXT \| --clear source]` |
| `delete` | `RECORD_UUID [--yes \| -y]` |
| `restore` | `RECORD_UUID` |
| `trash list` | `--project-id UUID [--limit N] [--offset N] [--view VIEW]` |

Success writes JSON to stdout with `status: "success"`, the command's
`operation` (including `"list"` for Trash), and the record in `data` or
the result array in `data.items`. The `id` in the persisted record is the
record UUID. Delete requires explicit consent, with a declined prompt returning
`status: "cancelled"` and exit code 0. Other errors write structured JSON to
stderr with exit code 1.

List, find and Trash order by `created_at DESC, id ASC`. The page size defaults
to 50 and accepts integers from 1 through 100. Offset defaults to 0 and accepts
integers from 0 through 1,000,000. Each request observes its own transaction,
so changes between pages can shift their contents. List and find select active
records by default. `--include-deleted` adds individually deleted records.
Trash selects only individually deleted records.

Find matches a literal substring within title, content, or source. It applies
Python Unicode case folding followed by NFC normalization to the query and each
field. For example, `Straße` matches `STRASSE`, and `Č` matches `C` followed
by a combining caron. Accent distinctions are preserved. SQL wildcard
characters match literally. Parent, type, lifecycle and query criteria combine
with AND. Matching scans candidate text in the selected project.

## Retrieval filters and views

`TYPE_FILTER` means either `--type TYPE` or `--types TYPE,TYPE,...`. The
comma-separated values are trimmed and deduplicated in input order. Every
value must be valid. A record can match any selected type. Type, date, query,
parent and lifecycle filters must all match before ordering and pagination.

`DATE_FILTER` means `[--from DATE] [--to DATE] [--date-field created|updated]`.
The date field defaults to `created`. Each boundary is independently optional
and inclusive. `YYYY-MM-DD` starts at 00:00:00 UTC for `--from` and ends at
23:59:59.999999 UTC for `--to`. An exact boundary uses
`YYYY-MM-DDTHH:MM:SS[.ffffff]Z` or the equivalent `+00:00` suffix. Fractional
seconds are optional and accept one through six digits. Invalid dates,
non-UTC offsets, missing zones on timestamps and reversed ranges are errors.
Date filtering leaves the command's sort order unchanged.

The `recent` command returns current active records once each. It defaults to
`--sort updated --limit 10 --view standard`. `--sort created` uses the creation
timestamp. Both orders are descending by the chosen timestamp and ascending
by UUID for ties. Recent has no revision history or activity log. Effective
edits and record restoration can advance the current record's `updated_at`.

- `short` returns `id`, `project_id`, `record_type`, `title` and `deleted_at`.
  Null `deleted_at` identifies an active record.
- `standard` adds `content_preview`, `content_truncated`, `source`, `created_by`,
  `created_at` and `updated_at`. The preview is the first 512 Unicode code
  points. `content_truncated` is true if the stored content is longer.
- `full` retains the entire P2 record payload, including `content`. It
  remains the default for list, find, get and Trash. Find searches complete
  stored text with every view.

## Project summary, statistics and context

Use these commands directly under `cerebro projects [-d WORKSPACE]`:

```bash
cerebro projects summary PROJECT_UUID
cerebro projects stats PROJECT_UUID
cerebro projects context PROJECT_UUID --types decision,constraint --query SQLite --max-chars 12000
```

`summary` returns `data.project` with existing metadata and timestamps and
`data.memory` with the overall active and individually deleted counts, active
counts by type and latest active creation and update timestamps. The project's
`updated_at` belongs to its metadata and lifecycle. Record changes leave it
unchanged. Status comes from the persisted project. Record bodies are excluded.

`stats` returns `data.project_id`, `total_records`, `active_records`,
`deleted_records`, `counts_by_type`, the timestamp range and
`active_type_distribution`. Total counts include active and individually
deleted rows. Active means `deleted_at` is null. Each type's counts contain
`total`, `active` and `deleted`. Earliest/latest creation and latest update
use all records, including individually deleted records. The latest active
timestamps use active rows only. Each distribution value is a fraction
(active count for the type divided by total active count), or zero when
there are no active records. Both commands include all nine types, use zero
for absent counts and use null when no timestamp qualifies. They require an
active parent project.

`context` adds `data.records`, `filters`, `matching_count`, `returned_count`,
`used_chars` and `truncation` to the same `project` and `memory` fields.
Memory counts describe the whole project. Record filters accept
`TYPE_FILTER`, `DATE_FILTER` and the same `--query` as find. Defaults are
active records of all types, `--sort updated --limit 20 --view standard
--max-chars 12000`. The maximum limit is 100 records. The character budget
accepts integers from 1 through 1,000,000.

The budget counts Unicode code points in every returned record's `title`,
`content` or `content_preview`, `source` and `created_by` when present and
non-null. UUIDs, fixed enums, timestamps, flags, JSON syntax, filters and
project metadata are outside that count. Project metadata retains its
existing field validation limits. The budget is a count of record text
characters. Model token use depends on the tokenizer and serialized payload.

Context takes at most the first `limit` matches in sort order. It stops at the
first record whose projected text would exceed the remaining budget and
returns the prefix already accepted. It neither shortens individual fields
further nor skips ahead. `truncation.omitted_count` is the difference between
matching and returned records. `omitted_by_limit` counts records beyond the
selected page and `omitted_by_budget` counts omitted records within that
page. `previews_truncated` counts returned standard previews that represent
longer stored content. All reads are deterministic over a stable snapshot.
Context orders explicit matches and generates no reasoning or relevance score.

## Record types

| Type | Use |
| --- | --- |
| `decision` | A choice made for the project |
| `rationale` | Why a choice was made |
| `command` | A command or technical instruction for later reference |
| `problem` | A defect or identified problem |
| `solution` | A fix or workaround |
| `reference` | A documentation or external reference |
| `milestone` | A project milestone achieved |
| `constraint` | A technical or architectural constraint |
| `finding` | A technical observation or discovery |

These nine lowercase values are the supported enumeration. Duplicate titles
and content are allowed.

## Fields and validation

| JSON field | Validation and meaning |
| --- | --- |
| `id` | Immutable, generated UUIDv4. Lookups accept the standard hyphenated or 32-digit hexadecimal UUID syntax, case-insensitively. |
| `project_id` | Immutable UUID of an existing project in the same workspace. |
| `record_type` | Required enum. Set with `--type`. |
| `title` | Required nonblank text, up to 200 Unicode code points. |
| `content` | Required nonblank text, up to 65,536 Unicode code points. |
| `source` | Optional nonblank text, up to 4,096 Unicode code points. Omission or `update --clear source` stores null. |
| `created_by` | Optional immutable nonblank text, up to 200 Unicode code points. Omission stores null. This is declared metadata. |
| `created_at` | Immutable UTC creation time, ISO 8601 with microseconds and a `Z` suffix. |
| `updated_at` | UTC time of the latest effective change. A no-op update returns the stored record without advancing it. |
| `deleted_at` | Null for active records, UTC time of individual deletion otherwise. Only delete and restore control this field. |

Find queries must be nonblank and at most 4,096 code points. Text validation
rejects control characters and surrogate code points. Tab, newline, and
carriage return are allowed in content, source, and query. Whitespace within
and around valid text is preserved. Updates require at least one editable
field. Setting and clearing source in the same update returns an error.
The OS limit for a single CLI argument can be lower than the content limit
when text uses multiple UTF-8 bytes per code point.

## Lifecycle, security and scope

Parent Trash hides all of a project's records, including individually deleted
records and results requested with `--include-deleted`. Restore the parent
first. This gives access to the records in their previous states. Restoring a
record preserves its identity, creation time, author and data. Module
uninstallation preserves the database and its schema. Reinstallation restores
access to the same workspace's data.

Store command syntax, URLs and file references as passive text. Stored text can
contain untrusted instructions. Agents should inspect it as data and obtain
authorization independently before acting. The declared author is not
authenticated. Projects performs no execution, URL fetching, reference file
access or background work in response to stored content.

Records work offline without Graph initialization. Projects declares zero
Graph entity types. Graph Protocol 1.0.0 and the Graph schema retain their
existing versions. Record history, rollback, relationships, custom types,
semantic search, import/export, attachments and permanent deletion remain
outside P3.

## Upgrade from Projects P1

From Engine 0.4.17 or newer, run `cerebro modules install projects -d WORKSPACE` for each
P1 workspace. The existing Core installation lifecycle validates the P1 schema,
workspace binding and integrity before it changes installation metadata.
Within a SQLite write transaction, Projects adds the record table, indexes
and triggers and advances `user_version` from 1 to 2. Project rows, identities,
metadata, statuses, timestamps and Trash are retained. A failure rolls back
the migration. A new workspace starts at schema 2. Repeated installs retain
existing data. Before reinstall, existing schema-1 workspaces report
`projects_schema_upgrade_required`. A P1 engine cannot open schema 2.

## Upgrade from Projects P2

The P3 CLI reads an installed P2 workspace at schema 2 directly. Run
`cerebro modules install projects -d WORKSPACE` to refresh the workspace skill
if it still has the original shipped P1 or P2 bytes. Customized workspace
skills are preserved. Retrieval operations leave storage and timestamps
unchanged.

## Error codes

| Code | Meaning |
| --- | --- |
| `invalid_arguments` | Missing or unsupported arguments, type, text, pagination, or update fields. |
| `invalid_uuid` | A project or record UUID has invalid syntax. |
| `project_not_found` / `record_not_found` | The UUID is unknown in the selected workspace. This includes UUIDs only present in another workspace. |
| `project_deleted` | The parent project is in Trash. |
| `record_deleted` / `record_not_deleted` | The operation requires the opposite record lifecycle state. |
| `record_changed` | The record changed during delete confirmation. Review and retry. |
| `confirmation_required` | Input was absent for an operation requiring explicit confirmation. |
| `workspace_not_registered` / `module_not_installed` | The workspace or module must be installed before use. |
| `unsafe_path` / `unsafe_permissions` / `unsafe_database` | Workspace or storage safety validation failed. |
| `projects_profile_mismatch` | The on-disk Projects database belongs to a different workspace or owner. |
| `workspace_busy` | The shared workspace lock timed out. Retry the operation. |
| `projects_schema_upgrade_required` / `projects_schema_unsupported` | The schema requires a module reinstall or newer software, respectively. |
| `invalid_projects_schema` | The database structure or journal format fails Projects validation. |
| `projects_database_error` | SQLite could not complete an operation, integrity check, or migration. |
