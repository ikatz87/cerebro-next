# NG6.2 Tasks and Calendar native tools

Two independent groups extend the production registry to 84 tools (17 new).
The universal plugin, generated manifest and installed tool manager discover the
registry dynamically; no installer or provider-specific tool list changes apply.
Host-selected workspace and explicit read/write grants remain mandatory.

| Group | Read tools | Write tools |
| --- | --- | --- |
| tasks (10) | get, search, stats | create, update, start, finish, reopen, delete, restore |
| calendar (7) | now, get, search | create, update, delete, restore |

Names are `cerebro_<group>_<operation>`. Discover schemas before calling.
Use returned UUIDv4 IDs for domain tools; use returned `entity_ref` verbatim for
Graph operations (`tasks:task:...`, `calendar:event:...`). Entity responses,
including pages, writes and lifecycle results, include canonical references.
Statistics and clock metadata are not Graph entities. A committed pending sync
returns only the verified local identity; inspect it before retrying writes.

Tasks search defaults to active, with `status=finished|all`, exact activity key,
priority, literal title/description query, inclusive `due_after`/`due_before`
instants, Trash selection and bounded pagination. Get defaults full; search
standard. `start`/`finish` default to now and repeat without changing the task.
Reopen clears start/completion timestamps. Existing history consists of these
fields, finished-task retrieval and completion/activity statistics; there is no
separate audit log or retained sequence of reopen/completion cycles.
Statistics use inclusive completion dates in the requested IANA timezone (UTC
by default); current active counts are independent of that completion period.
Free-form activity keys follow the existing lowercase segmented syntax; no
activity registry or new domain vocabulary is introduced.

Calendar `now` requires read permission but no module installation. Event calls
require Calendar. Timed events require `start_at`; `end_at` is optional and must
follow it. ISO timestamps require explicit offset or Z, normalize to UTC, and
must match an optional supplied IANA timezone (including DST). All-day events
use inclusive `start_date` and exclusive `end_date` without timestamps/timezone;
omitted end on creation means the next day. Updates preserve omitted fields;
mode conversions need the corresponding start fields.

Calendar search supports `list`, `find`, `trash_list`, `today`, `tomorrow`, `week`,
`month`, `upcoming`, `past`, literal text, event type, timed/all-day selection and
bounded pagination. Date bounds (`YYYY-MM-DD`) are inclusive query dates;
events match by overlap. Upcoming/past use exact current instants and a bounded
day horizon (upcoming defaults 7, past 30). Other relative periods use local
calendar boundaries. Relative kinds ignore explicit date bounds; `days` applies
only to upcoming/past. Response `period`, timezone/source and relative reference
clock describe the effective range. Query/clock timezone defaults to the system
zone with UTC fallback. The existing service has no arbitrary timestamp-range
query; no new domain filtering is added. Event timestamp fields and relative
instant windows expose the supported time semantics.

Delete is reversible soft deletion; restore preserves identity. Optional
`expected_updated_at` protects deletion from stale confirmation. No purge,
scheduler, background worker, recurring events or new domain features are added.
Graph Protocol v1 and all pre-existing native and CLI contracts remain unchanged.
