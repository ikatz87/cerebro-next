# Tasks CLI contract

TASKS-001 in internal `1.0.0a5` uses Tasks SQLite schema 2 and Graph
Protocol 1.0.0. Check the installed command help for availability.

## Workspace installation

Select an existing canonical directory owned by the current user, outside the
Engine installation and under trusted parent directories. The workspace must
deny write access to the group and other users. Both `0700` and `0755` satisfy
the workspace mode check. The `.cerebro` directory must be user-owned with no
group or other permissions. Registration creates it with mode `0700`.

Tasks is built in. With owner authorization, run `cerebro init` in a new
workspace. Individual module install/uninstall is unavailable for built-ins.
Use enable/disable for availability. Selection grants no authority. Examples
assume the intended registered directory or an explicit workspace selector.
Schema 1 stays untouched by installation, init, enable and reads. The local
owner starts with `cerebro workspace migrate --module tasks --preview --json`.
See [protected migration and resume](../WORKSPACES_A2.md#tasks-schema-1-to-2).

## Records

| Field | Meaning |
| --- | --- |
| `id` | Immutable UUIDv4, also used as the Graph entity identity. |
| `title` | Required nonblank single-line text, up to 200 characters. Surrounding whitespace is trimmed. Duplicate titles are allowed. |
| `description` | Optional text, up to 4,000 characters. Unicode, line breaks, and tabs are preserved. |
| `priority` | `low`, `normal`, or `high`. Defaults to `normal`. |
| `activity_key` | Optional exact, case-sensitive classification of up to 64 ASCII characters. Each dot-separated segment matches `[a-z][a-z0-9_-]*`. Examples include `shopping.yogurt` and `maintenance.backup`. |
| `due_date` | Optional calendar day, `YYYY-MM-DD`, with no time or zone. |
| `due_at` | Optional instant, normalized to UTC. |
| `started_at` | Optional time the activity actually started. |
| `completed_at` | Actual completion time, or null while active. |
| `created_at` | Immutable insertion time. |
| `updated_at` | Time of the most recent effective change. |
| `deleted_at` | Trash timestamp, or null. |

Task content is passive. A lifecycle command records state and performs no
external activity described by the task. Multiple tasks can share a key.
Unclassified tasks stay distinct and do contribute to overall statistics.
Status is derived from completion and remains independent of Trash.

Use ISO-8601 timestamps with an explicit timezone such as
`2026-11-24T07:00:00+01:00` or `2026-11-24T06:00:00Z`. The format is
`YYYY-MM-DDTHH:MM[:SS[.ffffff]]` followed by `Z` or an offset `±HH:MM`.
Cerebro returns UTC with six fractional digits. Historical activity times may precede insertion. If a start is
known, completion must be at or after it. Elapsed duration is calculated from
both activity timestamps and represents elapsed clock time.

## Commands

| Command | Behavior |
| --- | --- |
| `create --title TEXT` | Optional `--description`, `--priority`, `--activity-key`, `--due-date DAY` or `--due-at TIME`, `--status active\|finished`, `--started-at TIME` and `--completed-at TIME`. Active is the default and excludes completion time. Finished creation defaults completion to now. Each create is distinct. Check uncertain results before retrying. |
| `list` / `find --query TEXT` / `search --query TEXT` | Support `--status active\|finished\|all`, `--priority`, exact `--activity-key`, deadline filters, `--timezone`, `--limit`, `--offset` and `--view short\|standard\|full`. Defaults are active and standard. Query is optional on list. |
| `get ID` | Full record by default. Supports `--view`, `--timezone` and `--include-deleted`. |
| `update ID` | Supply at least one of `--title`, `--description`, `--priority`, `--activity-key`, `--due-date`, `--due-at` or repeatable `--clear description\|activity-key\|due-date\|due-at`. |
| `start ID [--started-at TIME]` | Active task only. Defaults to current UTC. A repeated start retains the recorded start. |
| `finish ID [--completed-at TIME]` | Defaults to current UTC. Finishing works with an unknown start. A repeated finish retains the recorded completion. |
| `reopen ID` | Clears both activity timestamps, preserving UUID, creation time and task metadata. Reopening removes the former completion from statistics. T1 keeps the current execution cycle, so create another task to record a separate real-world occurrence. |
| `delete ID --yes` | Move a task to Trash. Use `--yes` or `-y` for authorized unattended deletion. A local terminal command runs directly. |
| `restore ID` | Restore directly with closed stdin. Preserves activity timestamps, metadata and the previous active or finished state. |
| `trash list` | Same filters and page options as list, with status defaulting to all. |
| `stats` | Query current task statistics. Date and grouping options are described below. |
| `skill` | Read the workspace's installed Tasks skill. |

Results use newest creation time first, then ascending UUID. Text queries
rank matches first. Pages include `items`, `limit`, `offset`, and `next_offset`. Advance using
`next_offset` until it is null. Concurrent changes can shift offset-based pages.
The default limit is 50, with a range of 1 to 100 and a maximum offset of
1,000,000. Short shows identity, title, priority, status, deadline and Trash
timestamp. Standard adds activity and audit fields with a 512-character
description preview and truncation flag. Full returns the complete description.
Filters combine with AND. Searches match a literal case-insensitive substring
in titles and descriptions.
Next CLI defaults to human output. Request `--json` for structured results.

## Deadlines and review

```sh
cerebro tasks create --title "Send proposal" --due-date 2028-02-29
cerebro tasks list --due-date-after 2028-02-29 --due-date-before 2028-02-29 --limit 5
cerebro tasks get TASK_UUID --timezone Europe/Belgrade --json
cerebro tasks update TASK_UUID --due-at 2028-02-29T15:00:00+01:00
cerebro tasks update TASK_UUID --clear due-at
```

Use the returned UUID. A task has one date, one instant or no deadline.
The example matches the whole leap day, replaces it with `14:00Z` and then
removes the instant. Omission preserves the deadline on update. Use
`--clear due-date` for a date, or send `null` for the corresponding field
on an authorized application update. Repeating a value returns `changed=false`
and preserves `updated_at`. An impossible date, two supplied deadlines or
setting and clearing the same field rejects the entire edit.

On list, find, search and trash list, choose inclusive `--due-date-after` /
`--due-date-before` for days or `--due-after` / `--due-before` for instants.
Either bound can stand alone. Mixing families or reversing a range fails.
Filters exclude undated tasks and the other kind before limit and offset.

On get and these lists, `--timezone` accepts an IANA zone. JSON and authorized
get/search operations include derived `overdue` only with an explicit zone.
Human review defaults to the resolved local zone. If resolution falls back
to UTC, review is omitted unless a zone such as `--timezone UTC` is explicit.
An active date becomes overdue when the local date advances past it, including
across DST. An instant becomes overdue strictly after it passes. Finished and
undated tasks return false during review. Reading changes no stored fields.

`cerebro timeline overview TIMELINE_UUID` reflects a linked task's current
deadline, including replacement or clearing. Dates retain day precision.
Deadlines schedule no reminders, create no Calendar events and change no status.

## Statistics

```bash
cerebro tasks -d WORKSPACE stats --activity-key shopping.yogurt \
  --from 2026-11-01 --to 2026-11-30 --timezone Europe/Belgrade --group-by weekday
```

The calculation uses current records outside Trash. Finished tasks are counted
by completion time. `--from` and `--to` are inclusive local calendar dates
(`YYYY-MM-DD`). Each bound is optional. Cerebro reports UTC search bounds with
an inclusive start and exclusive end. In zones where a clock change crosses
midnight in reverse, the exact local completion date determines membership.
Use an IANA timezone name. The default is UTC. The active count is current and
independent of the completion period. An activity filter applies to both
populations.

Results include the applied filters, timezone, effective period, counting rules
and the earliest and latest eligible completion times, or null when empty.
Counts are `active_count` and `finished_count`, with
`known_duration_count`, `unknown_duration_count`, `finished_by_activity`, and
`unclassified_finished_count` describing the finished population.
`average_elapsed_seconds` averages the finished records with a known start and
completion. It is null when none has a known duration.
A recorded start equal to completion counts as a known zero duration.

Use `--group-by weekday`, `hour`, or `activity`. Weekday and hour include
zero-count buckets. A repeated local hour during a daylight-saving transition
counts both occurrences in that hour bucket. A skipped local hour has no
completions for that transition date. Durations use UTC elapsed time.
Statistics are computed from authoritative records on demand. Confirmed
completion and restoration of finished records add eligible completions.
Reopening and moving to Trash remove completions from the calculation.

## Graph and recovery

Each record has a stable reference `tasks:task:TASK_UUID`. Finished tasks are
active Graph entities while outside Trash. Existing links are preserved when a
task moves to Trash or Tasks is disabled. A link is available in ordinary
Graph results when the link and both endpoints are active and available.

`graph relate create` accepts a full entity reference or a standalone Graph
`node_uid` for each endpoint. Resolve a reference with `graph nodes resolve`
and read `data.node_uid`. The local part of `contacts:contact:CONTACT_ID`
is a positive integer returned by Contacts. A task reference uses the UUID
returned by Tasks. A Graph node UID identifies an endpoint. Use the
`relationship_uid` returned by creation to inspect the edge.

```bash
cerebro graph -d WORKSPACE nodes resolve tasks:task:TASK_UUID
cerebro graph -d WORKSPACE nodes resolve contacts:contact:CONTACT_ID
cerebro graph -d WORKSPACE relate create --from TASK_NODE_UID --to CONTACT_NODE_UID --type DEPENDS_ON
cerebro graph -d WORKSPACE relations get RELATIONSHIP_UID
cerebro graph -d WORKSPACE relate create --from tasks:task:TASK_UUID --to assets:asset:ASSET_UUID --type RELATED_TO
cerebro graph -d WORKSPACE relations list --node tasks:task:TASK_UUID
```

Directed types such as `DEPENDS_ON` retain `--from` as the source and `--to`
as the target. Use `graph context --node NODE_UID --direction out|in` to
inspect one traversal direction. For symmetric types such as `RELATED_TO`,
the stored and returned endpoint order is lexical by node UID. Either input
order addresses the same edge, and traversal works in both directions.
Use `graph types get TYPE` to check the type. See the
[Graph relationship guide](../graph/RELATIONSHIPS.md).

An ordinary task requires no relationships. Workspace initialization uses the shared
Graph initialization and synchronization procedure. Once installed, Tasks can
commit records when Graph is unavailable. When `graph_sync_pending` reports
`committed: true`, preserve the returned UUID, check it through Tasks, and run
`cerebro graph -d WORKSPACE sync` once Graph is available. Repeating an already
committed create would make a duplicate. Graph lifecycle writes use a durable
delivery revision and the shared full-module synchronization mechanism.

For missing Graph storage or `tasks_registration_pending`, stop and inspect
workspace and Recovery status. Never use Graph sync to complete migration.
