# Calendar C1 CLI contract

Calendar 1.0.0 uses workspace-local SQLite schema 1 and Graph Protocol 1.0.0.
Use Calendar to record scheduled occurrences and reserve time. Use Tasks for
actionable obligations, their deadlines, and confirmed completed activities.
Use Bills for financial obligations, payment deadlines, and payments. Use Contacts
for contact identities and personal contact information. One scheduled event needs
one Calendar record. A date on an obligation does not call for a second record.

## Workspace and authorization

Calendar stores its data in `.cerebro/calendar/calendar.sqlite3`. Select an
existing user-owned workspace outside the Engine installation and under trusted
parents. Workspace modes such as `0700` and `0755` are compatible with the
ownership and group/other write restrictions. The private `.cerebro` directory
must be user-owned and inaccessible to group and other users.

Use `cerebro modules install calendar -d WORKSPACE --yes` after authorization.
An unregistered workspace requires `--yes`, `-y`, or an explicit interactive
`Y` or `yes`. Closed stdin without authorization returns
`confirmation_required` without creating the workspace registry. Selecting
a directory is independent of authorization. An already registered workspace
can use the install command without `--yes`.

Use `cerebro calendar -d WORKSPACE COMMAND` for specific workspaces. The
default is the exact current directory. `-d` is a Calendar group option and
goes before the command. Data access and relationships are workspace-local.
Calendar emits JSON on success and structured errors on stderr.

Use `cerebro modules uninstall calendar -d WORKSPACE` and confirm with
`DELETE` on stdin. Module uninstall does not support `--yes`. For authorized
unattended use, pass the exact response with
`printf 'DELETE\n' | cerebro modules uninstall calendar -d WORKSPACE`.
Uninstall removes Calendar access and preserves events, Trash, timestamps,
Calendar UUIDs, Graph identities and relationships, and pending Graph delivery.
Reinstall to regain access to the preserved records.

## Host clock and timezone

```bash
cerebro calendar now
cerebro calendar now --timezone Europe/Belgrade
```

Use `now` from any directory, including an unregistered workspace. It reads
the operating system clock without initializing workspace or Calendar storage.
Results depend on the host clock's accuracy. The response provides local date,
local time, offset-aware local datetime, UTC datetime, IANA timezone and source,
weekday name and ISO number, ISO week and week-year, calendar year, month, day
and weekend indicator.

An explicit `--timezone` has priority. Cerebro currently has no workspace
timezone setting. Calendar checks `TZ`, the canonical `/etc/localtime`
symlink, and a zone in `/etc/timezone` verified against `/etc/localtime`.
UTC is the fallback. An invalid explicit timezone produces `invalid_timezone`.
The `timezone_source` values are `explicit`, `system`, and `utc_fallback`.
On create and update, `--timezone` specifies a timed event's timezone metadata.
On queries it specifies the timezone used to construct the query period.

## Event contents

| Field | Meaning |
| --- | --- |
| `id` | Immutable UUIDv4. Distinct events can share a title. |
| `title` | Required nonblank event title of up to 200 characters. Surrounding whitespace is trimmed. |
| `description` | Optional text of up to 10,000 characters. Preserves Unicode and line breaks. |
| `event_type` | `birthday`, `anniversary`, `appointment`, `meeting`, `holiday`, `work_shift`, `vacation`, or `event` (default). |
| `all_day` | True for calendar-date occurrences and false for timed occurrences. |
| `start_at`, `end_at` | Timed event start and optional end, normalized to UTC. |
| `start_date`, `end_date` | All-day first date and exclusive end date. |
| `timezone` | Optional IANA timezone for a timed event. |
| `location` | Optional passive text of up to 500 characters. Preserves Unicode and line breaks. |
| `created_at`, `updated_at`, `deleted_at` | Creation, last effective change, and nullable Trash timestamps. |

A timed event requires `--start-at`. Use
`YYYY-MM-DDTHH:MM[:SS[.ffffff]]` followed by `Z` or `±HH:MM`. When an IANA
event timezone is also supplied, the input offset must agree with that zone at
each supplied instant. Explicit offsets can distinguish the two occurrences
of a repeated local time. Naive datetimes and nonexistent local times with
an inconsistent timezone/offset are rejected. Supply `--end-at` for an
interval. The end must be strictly later than the start. An omitted end
creates a point occurrence.

Use `--all-day --start-date YYYY-MM-DD` for a date-based event. With an
omitted `--end-date`, the end is the following date. Date ranges stay fixed
across query timezones, and the end date is exclusive and must be representable.
Leave `--timezone` out when storing an all-day event. July 15 through July
25 inclusive uses `--start-date 2027-07-15 --end-date 2027-07-26`. Supply only
date fields for all-day events and only timestamp fields for timed events.
Each record describes one occurrence. Enter another event for a birthday next
year. The birthday date carries no inferred birth year or age.

Titles, descriptions, and locations are passive content. Calendar operations
store and retrieve them without opening URLs or files, executing instructions,
contacting people, sending invitations, scheduling notifications, performing
tasks, making payments or issuing network requests. An elapsed event records
its scheduled time without confirming it took place.

## Create and reschedule

One successful `create` invocation records one event. Separate invocations
may intentionally create events with identical content and distinct UUIDs.

```bash
cerebro calendar -d WORKSPACE create --title "Birthday" --type birthday --all-day --start-date 2026-12-15
cerebro calendar -d WORKSPACE create --title "Dentist appointment" --type appointment --start-at 2026-11-27T10:00:00+01:00 --end-at 2026-11-27T10:30:00+01:00 --timezone Europe/Belgrade
cerebro calendar -d WORKSPACE create --title "Planning meeting" --type meeting --start-at 2026-11-27T14:00:00+01:00
cerebro calendar -d WORKSPACE create --title "Night shift" --type work_shift --start-at 2026-11-27T22:00:00+01:00 --end-at 2026-11-28T06:00:00+01:00
cerebro calendar -d WORKSPACE create --title "Summer vacation" --type vacation --all-day --start-date 2027-07-15 --end-date 2027-07-26
cerebro calendar -d WORKSPACE update EVENT_UUID --start-at 2026-11-28T10:00:00+01:00 --end-at 2026-11-28T10:30:00+01:00
```

Update validates the complete resulting event and keeps omitted fields. Move
both bounds when the old end would conflict with a new start. A timezone-only
update changes display metadata while preserving the stored UTC instants.
To change the scheduled instants, send replacement offset-bearing timestamps.
Repeat `--clear description`, `--clear location`, `--clear end-at`, or
`--clear timezone` to clear optional fields. Clearing a timed end makes the
event a point occurrence. Convert explicitly with `update EVENT_UUID --all-day
--start-date DATE [--end-date DATE]` or `update EVENT_UUID --timed
--start-at TIME [--end-at TIME]`. Conversion clears the previous mode's
temporal fields and uses the same end defaults as creation. Outside a
conversion, an omitted end keeps its stored value. Supply at least one
change. A no-op preserves `updated_at`. Rescheduling preserves UUID and
creation time. If a create response is uncertain, use find or get before retrying.

## Retrieve by period or text

```bash
cerebro calendar -d WORKSPACE today
cerebro calendar -d WORKSPACE tomorrow
cerebro calendar -d WORKSPACE week --timezone Europe/Belgrade
cerebro calendar -d WORKSPACE month
cerebro calendar -d WORKSPACE upcoming --days 7
cerebro calendar -d WORKSPACE past --days 30
cerebro calendar -d WORKSPACE list --from 2026-12-01 --to 2026-12-31
cerebro calendar -d WORKSPACE find --query "Dentist" --type appointment --timed
cerebro calendar -d WORKSPACE get EVENT_UUID --view full
```

`today` and `tomorrow` select local dates. `week` selects the ISO week from
Monday through Sunday and `month` selects the local calendar month.
`upcoming` starts at the captured reference instant and runs until the same
local wall time the requested number of calendar days later, including
ongoing events. `past` ends at the reference instant and begins the requested
number of calendar days earlier. Defaults are 7 and 30 days respectively.
`--days` accepts 1–366. If the shifted wall time is repeated, Calendar uses
its earlier instant. If a clock change skips it, Calendar moves it forward
by the offset gap. Each shortcut captures a single reference instant.
The response contains `reference_date`, `reference_datetime`, `timezone`,
`timezone_source`, a `period` with timed `start` and `end` plus `start_date`
and `end_date_exclusive`, `matching_count`, `returned_count`, and `items`.

Timed intervals overlap a period when they start before its exclusive end
and end after its inclusive start. A point matches when it is on or after
the period start and before its end. Day-based boundaries follow local
calendar transitions, including daylight saving changes. All-day events
match by overlap with the returned date bounds. For `upcoming` and `past`,
the lower date is the local date of the start instant, and the exclusive
upper date is the date following the last included local instant. A period
ending exactly at midnight therefore normally excludes the new date.

When an offset rollback crosses midnight and produces disjoint ranges for
a date-based query, `period.start` and `period.end` give the outer bounds.
The optional `period.timed_ranges` gives the exact half-open ranges. An event
overlapping several ranges is returned once.

For list, find, and Trash, `--from` and `--to` are individually optional and
inclusive local dates. Cerebro internally uses the beginning of the day
after `--to` as its exclusive boundary. Filters combine with AND. Search
matches a literal Unicode case-insensitive substring of up to 200 characters
in title, description or location. Use `--type`, `--all-day`, or `--timed` to narrow matches.
Ordinary queries exclude Trash.

Results sort by the query-local start date. On the same date, all-day events
come first, followed by timed events in ascending UTC start order. Past
reverses date, event mode, and UTC start order. UUIDs break ties in ascending
order. The page size defaults to 50. Use `--limit` from 1 to 100 and page
with `--offset` up to 100,000 using the response's `next_offset` until it
is null. Concurrent changes can shift pages.

Relative queries default to `short`, list/find/Trash to `standard`, and
get to `full`. `--view short` provides UUID, title, classification,
all-day flag and start/end values. Standard includes event timezone, location,
audit timestamps, and a description preview of up to 512 characters. Full
includes the complete record and is used by mutation responses.

## Trash and Graph

```bash
cerebro calendar -d WORKSPACE delete EVENT_UUID --yes
cerebro calendar -d WORKSPACE trash list
cerebro calendar -d WORKSPACE get EVENT_UUID --include-deleted
cerebro calendar -d WORKSPACE restore EVENT_UUID
```

Authorize deletion with `--yes` or `-y` for non-interactive use, or confirm
the displayed record interactively. Restore needs no confirmation and accepts
no `--yes`. It preserves content, UUID, creation time and relationships. There
is no purge.

```bash
cerebro graph -d WORKSPACE nodes resolve calendar:event:EVENT_UUID
cerebro graph -d WORKSPACE nodes resolve contacts:contact:CONTACT_ID
cerebro graph -d WORKSPACE relate create --from calendar:event:EVENT_UUID --to contacts:contact:CONTACT_ID --type RELATED_TO
cerebro graph -d WORKSPACE relations list --node calendar:event:EVENT_UUID
cerebro graph -d WORKSPACE relations get RELATIONSHIP_UID
```

`EVENT_UUID` is Calendar's returned local ID and is used in
`calendar:event:EVENT_UUID`. `CONTACT_ID` is Contacts' returned local ID.
The full references resolve to Graph endpoints. The Calendar UUID and the
resolved Graph `data.node_uid` are distinct identifiers for the same logical
event. Use either the full reference or the `node_uid` as a Graph endpoint.
`relationship_uid` identifies the edge and is returned by relationship
creation. Calendar also connects explicitly to supported entities in Companies,
Assets, Learning, Links and Tasks. Use `graph types list` to discover the
existing relationship types. Directed types such as `DEPENDS_ON` retain
`--from` as the source and `--to` as the target. Symmetric types such as
`RELATED_TO` accept either order and canonicalize endpoints by node UID.
Ordinary relations require active available endpoints. Graph preserves the
edge through event rescheduling, Trash and restoration.

Relationships are optional. Calendar can commit domain records when Graph is
unavailable. For `graph_sync_pending` with `committed: true`, use the returned
UUID with `calendar get`, then run `cerebro graph -d WORKSPACE sync` when Graph
is available. The event is already committed. Do not retry `create`. Installation
uses shared Graph initialization and synchronization.
See [Graph relationships](../graph/RELATIONSHIPS.md).

Use `cerebro calendar -d WORKSPACE skill` and command-specific `--help` for
discovery. Except for the installation, uninstall and deletion confirmations
described above, commands can run non-interactively with closed stdin.
