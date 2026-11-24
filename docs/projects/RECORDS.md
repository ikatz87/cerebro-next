# Projects P2 structured memory

Projects 1.1.0 stores project memory in the workspace's existing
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
| `list` | `--project-id UUID [--type TYPE] [--include-deleted] [--limit N] [--offset N]` |
| `get` | `RECORD_UUID [--include-deleted]` |
| `find` | `--project-id UUID --query TEXT [--type TYPE] [--include-deleted] [--limit N] [--offset N]` |
| `update` | `RECORD_UUID [--type TYPE] [--title TEXT] [--content TEXT] [--source TEXT \| --clear source]` |
| `delete` | `RECORD_UUID [--yes \| -y]` |
| `restore` | `RECORD_UUID` |
| `trash list` | `--project-id UUID [--limit N] [--offset N]` |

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
semantic search, context assembly, import/export, attachments and permanent
deletion remain outside P2.

## Upgrade from Projects P1

From Engine 0.4.17 run `cerebro modules install projects -d WORKSPACE` for each
P1 workspace. The existing Core installation lifecycle validates the P1 schema,
workspace binding and integrity before it changes installation metadata.
Within a SQLite write transaction, Projects adds the record table, indexes
and triggers and advances `user_version` from 1 to 2. Project rows, identities,
metadata, statuses, timestamps and Trash are retained. A failure rolls back
the migration. A new workspace starts at schema 2. Repeated installs retain
existing data. Before reinstall, existing schema-1 workspaces report
`projects_schema_upgrade_required`. A P1 engine cannot open schema 2.

The installer replaces the shipped P1 skill when it has its original bytes.
Customized workspace skills are preserved. The bundled default P2 skill is
available in the application package.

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
