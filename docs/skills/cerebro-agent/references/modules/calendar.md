# Calendar

Own scheduled timed or all-day events. Historical process reconstruction
belongs to Timeline; a reminder/action can belong to Tasks as a distinct record.
`cerebro_calendar_search` accepts `kind` such as list/find/upcoming/today,
`query`, date bounds `from_date`/`to_date`, timezone and paging. Do not invent
timestamp-range arguments. Relative kinds return the exact period used.

Use returned ID as `event_id` for get/update/delete/restore. Create requires
`title` plus the selected mode's start fields: timed `start_at` or all-day
`start_date` with `all_day: true` and no timestamps/timezone. The timed end is optional. Omitting it creates
an instant. A supplied end must follow start. Timestamps normalize to UTC. Inspect schema descriptions for timezone and all-day end
semantics instead of guessing. `cerebro_calendar_now` supplies current date/time
metadata if a relative request needs it and context lacks a reliable clock.
Do not call it for an already explicit date. Changing modes requires the new
mode's start fields. Delete moves an event to Trash, preserving identity.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/calendar/SKILL.md); its CLI commands do not grant MCP authorization.
