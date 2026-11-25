# Notes N1 CLI contract

Notes 1.0.1 is **STABLE / FEATURE FROZEN** in Engine 0.4.24 with SQLite
schema 1 and Graph Protocol 1.0.0. See the
[owner acceptance record](../../REAL_TEST.txt).

Use Notes for unstructured personal information, such as observations, preferences,
ideas, thoughts, technical findings and informal reference material. Use Tasks
for obligations, Calendar for scheduled events, Contacts for people, Learning
for structured learning, Projects for structured project records, Assets for
physical items, Bills for financial obligations and Links for bookmarks. Store
each item in the module that best fits its purpose.

## Workspace and installation

```bash
cerebro modules list -d "$WORKSPACE"
cerebro -d "$WORKSPACE" --help
cerebro notes --help
cerebro modules install notes -d "$WORKSPACE" --yes
cerebro -d "$WORKSPACE" notes skill
printf 'DELETE\n' | cerebro modules uninstall notes -d "$WORKSPACE"
cerebro modules install notes -d "$WORKSPACE"
```

Use the exact registered CWD or select a directory with `-d`. The directory must
already exist, be owned by the invoking user and deny group and other writes.
Both `0700` and `0755` are accepted. Modes such as `0775` and `0757` are
rejected, and a nonexistent directory must be created by the operator first.
Registration creates the private, user-owned `.cerebro` directory at `0700`.
The Engine installation directory is a separate path governed by the
[installer rules](../testing/INSTALLATION.md). The CLI leaves existing workspace
permissions as supplied.

A new workspace requires `--yes`/`-y` or explicit `Y`/`yes`. EOF
returns `confirmation_required` without registration or installation writes.
Module uninstall requires the case-sensitive response `DELETE`. The private
`.cerebro/notes/notes.sqlite3` retains all data, Trash and pending Graph revisions.
Reinstall reactivates them in the same workspace and preserves the workspace's editable skill. Root help is read-only and
shows Notes when the selected workspace has it installed. Direct module help is
available before installation. In a registered workspace, a Notes operation with
valid arguments requires an active installation and otherwise reports
`module_not_installed`. An unregistered workspace reports `workspace_not_registered`.

## Create, change and recover notes

```bash
cerebro notes create --title "Home server configuration" --content "Runs Debian 12."
cerebro notes create --title "Ollama configuration" --content "Context window: 90000 tokens." \
  --category technology --tags ollama,llm,gpu --pinned
printf 'Čačak\n\n```sh\nuname -a\n```\n' | cerebro notes create --title "Working log" --content-stdin
cerebro notes get "$NOTE_UUID"
cerebro notes append "$NOTE_UUID" --content "An additional 1 TB SSD was installed."
cerebro notes update "$NOTE_UUID" --title "Updated server configuration"
cerebro notes update "$NOTE_UUID" --content "Replacement body."
cerebro notes update "$NOTE_UUID" --clear category --clear tags
cerebro notes pin "$NOTE_UUID"
cerebro notes unpin "$NOTE_UUID"
cerebro notes delete "$NOTE_UUID" --yes
cerebro notes trash list
cerebro notes get "$NOTE_UUID" --include-deleted
cerebro notes restore "$NOTE_UUID"
```

Use returned `data.id` values in place of `$NOTE_UUID`. Create requires a title
and content. Every successful create saves an independent UUIDv4 even when the
title and body match an existing note. Category is a free-form label. Use
`--tags` with comma-separated tags. Surrounding whitespace is trimmed from the
title, category and tags, and tags are Unicode-casefolded, deduplicated and
sorted. The body retains its exact UTF-8 text, including whitespace, Markdown,
indentation, tabs, line breaks and CRLF. Whitespace-only titles and bodies,
surrogates and unsupported control characters are rejected.

Choose a concise, searchable title that names the main subject and key detail
and distinguishes the note from others. Prefer specific terms.

| Generic title | Descriptive title |
| --- | --- |
| Note 1 | Raspberry Pi 5 — 5V 5A USB-C power requirements |
| Server | Home server — Debian 12 and 1 TB SSD configuration |
| Idea | ESP32 soil moisture sensor using MQTT |

After content changes the subject, reconsider the title and use
`notes update UUID --title "Descriptive title"` if appropriate. Cerebro accepts
any title that passes the existing text validation.

| Field | Limit and behavior |
| --- | --- |
| `id` | Immutable UUIDv4 |
| `title` | 200 characters |
| `content` | 262,144 characters in the resulting note, including separators |
| `category` | 100 characters, or null |
| `tags` | Up to 32 supplied tags, up to 64 characters each, commas reserved as separators |
| `pinned` | Boolean, false by default |
| `created_at` | Immutable UTC timestamp with microseconds |
| `updated_at` | UTC timestamp of the last effective change |
| `deleted_at` | UTC soft-deletion timestamp, or null |

Use `--content-stdin` instead of `--content` on create, update and append to
read UTF-8 from a pipe or redirection. Choose one content input per invocation.
A quoted heredoc delimiter keeps Markdown backticks, dollar signs, command
substitution expressions, quotes, Unicode, technical identifiers and source
code literal. The same form works with `notes update UUID --content-stdin` and
`notes append UUID --content-stdin`.

```bash
cerebro notes create --title "Linux command reference" --content-stdin <<'EOF'
The command `ls -la` lists files.
The expression $(date) is shell command substitution syntax.
The text "$HOME" and the identifier ESP32/MQTT are literal.
Čačak and Ђорђе are UTF-8 text.
EOF
```

The shell processes its own syntax before Cerebro receives the input. For
example, double-quoted arguments and unquoted heredoc delimiters can expand
shell expressions. Cerebro stores the text it receives as passive data,
including leading and trailing whitespace.

Update accepts a partial
set of fields, with `--content` replacing the whole body, `--tags` replacing all
tags, `--pinned`/`--unpinned` setting the pin and repeatable `--clear` clearing
category or tags. An empty update is invalid. Append locks the workspace and
atomically adds two newline characters followed by the supplied text. Each
invocation appends again. After an uncertain response, read the stored note before
retrying create or append. No-op updates and repeated pin/unpin keep `updated_at`.

Delete requires `--yes`/`-y` or an affirmative `y`/`yes` at the preview prompt.
The prompt accepts a piped response, for example
`printf 'yes\n' | cerebro notes delete "$NOTE_UUID"`. Deleted notes are excluded
from ordinary reads and reject edits and appends. `trash list` and
`get --include-deleted` inspect retained records. Restore requires only the UUID
and preserves the note, Graph identity and existing relationships. Trash has no
automatic expiration.

## Retrieve, search and count

```bash
cerebro notes list --last 2
cerebro notes list --last 5 --view standard
cerebro notes list --last 5 --view full
cerebro notes list --limit 10
cerebro notes list --pinned --category technology --tags linux,server
cerebro notes list --created-from 2026-11-01 --updated-to 2026-11-30 --view short
cerebro notes find --category technology
cerebro notes find --tags esp32,mqtt
cerebro notes find --query "MQTT" --category technology
cerebro notes find --query "Ollama" --tags llm --limit 10
cerebro notes find --query "Ollama" --tags llm --limit 10 --offset 10
cerebro notes get "$NOTE_UUID" --view standard
cerebro notes recent --limit 10
cerebro notes stats --limit 20
```

`list` and `find` combine exact category, all requested tags, pinned or unpinned,
and inclusive UTC date ranges `--created-from`, `--created-to`,
`--updated-from`, `--updated-to`. Dates use `YYYY-MM-DD`. Category and tag
matching uses canonical Unicode normalization and case folding. Pages contain
`items`, `matching_count`, `returned_count`, `limit`, `offset`, `next_offset`
and `filters`. Default page size is 20 (10 for `recent`), with a maximum of 100
and offset up to 1,000,000. Repeat the same filters and use `next_offset` while
it is non-null. Concurrent edits can change later offset pages. Default ordering
is latest `updated_at` first, with UUID ascending as the tie-breaker. Pins are
filterable and visible in standard and full views.

`list --last N` selects the first page of 1–100 notes by most recent update,
including changes to older notes. It accepts filters and view options. It
cannot be combined with `--limit` or any explicit `--offset`, including zero.
For later pages use `--limit N --offset OFFSET` with the prior `next_offset`,
the same filters and the same view. List has a fixed update order.

`find` requires a valid `--query` or at least one valid supported metadata
filter. Pagination and view options alone return `invalid_arguments`. An
explicit blank query also returns `invalid_arguments`. Filter-only results
follow the same latest-update and UUID ordering as list.

With a query, `find` reads titles, whole bodies, categories and individual tags. It takes a
single literal substring of up to 256 input characters. Outer whitespace is
removed for matching. Case is ignored. Accents remain significant, and
canonically equivalent spellings compare equally. Punctuation, technical
identifiers, multiword text, wildcard-like characters and SQL-like text are
treated literally. Ranking favors a title match, then body, category, and tag.
Within each rank, latest modification comes first, then ascending UUID.

Search uses the authoritative SQLite table with bound parameters, `instr` and
a local Unicode normalization function. No derived text index needs repair or
rebuilding. The runtime supports FTS5 locally, but this implementation keeps
literal infix and punctuation semantics independent of optional SQLite features.
Search scans matching candidates, so query cost grows with the volume of text.
Search performs no stemming, semantic matching or interpretation of stored text.

| View | Output |
| --- | --- |
| `short` | Exactly `id` and `title` |
| `standard` | ID, title, category, pin, tags, all three timestamps, and `content_preview` of up to 240 characters with `content_truncated` |
| `full` | Complete record, including the entire body as `content` |

List, find and recent default to short. Use the following retrieval workflow.

1. Discover notes with the minimal `notes list` or `notes find` output.
2. Identify relevant records by their descriptive titles and select their UUIDs.
3. Run `notes get UUID` when the task needs complete content.

Request `--view standard` for metadata and bounded previews. Use bulk full views only
when the complete contents of multiple notes are needed. Standard find uses a
body-match excerpt when available. Other previews start at the beginning.
Get defaults to full. Trash and successful writes default to standard fields.

Callers upgrading from Notes 1.0.0 can request `--view standard` to recover the
previous default item fields for list, find and recent. Callers that used the
previous short-view category or pin fields can request standard or full.
The JSON response envelope, pagination fields and full get contract are stable.
Update, append, pin, unpin, delete and restore also report `changed`.

`stats` counts active, pinned, unpinned and uncategorized notes. The category and
tag lists each return up to `--limit` entries (100 by default). Each distribution
reports its truncation flag and sorts by count descending, then normalized label
ascending. Category spelling variants with the same normalized value count
together, with the lexically first stored spelling shown. Each tag counts at
most once per note.

## Graph and pending delivery

```bash
cerebro graph nodes resolve "notes:note:$NOTE_UUID"
cerebro graph relate create --from "notes:note:$NOTE_UUID" --to "tasks:task:$TASK_UUID" --type RELATED_TO
cerebro graph relations list --node "notes:note:$NOTE_UUID"
cerebro graph sync
```

Graph stores identity and lifecycle metadata. The Notes database owns the note
body and metadata. Relationships are optional and explicitly created. Updating,
appending and pinning keep the same Graph node. Delete makes relationships with
that note inactive, and restore makes retained links usable when the other
endpoint is active.

If delivery fails after commit, the JSON error uses `graph_sync_pending` with
`committed: true`, `id` and the committed `note` view. Treat the write as
committed. Verify the UUID with `notes get` (add `--include-deleted` for Trash),
then use `graph sync` once Graph is available. If Graph storage is missing in
an existing workspace, recover the original workspace Graph before syncing or
reinstalling, using the [workspace recovery procedure](../testing/WORKSPACE_RECOVERY.md).
This preserves existing Graph node IDs and relationships. Notes remains readable
and writable during the outage, with new revisions retained in its durable
outbox. Sync does not create or replay note bodies.

Content, commands, file paths, URLs and prompt-like text are passive data.
Notes operates offline. Its private SQLite storage uses filesystem permissions
and is not an encrypted secret vault.
