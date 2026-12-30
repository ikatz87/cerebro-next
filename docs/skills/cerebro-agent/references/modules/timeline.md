# Timeline

Own historical processes, Branch hierarchy and historical Events. Tasks own
obligations, Calendar owns scheduled events, Projects owns structured project
memory. A history may connect these existing records without copying them.

`cerebro_timeline_search` defaults to listing Timelines; use `kind: "all"` and
`query` for flat discovery with contextual paths. Start with
`cerebro_timeline_overview` and the selected `entity_id`. In UX010 overview,
events and context include descendants by default. Set `descendants: false`
for the previous direct events/context scope. An Event always selects itself.
Inspect `scope` and `filters` even on empty pages. Events default to oldest
first. Future search bounds are valid. A date includes its entire UTC day
as an upper bound, a zoned timestamp denotes an exact instant. Never write a
future occurrence, start or end.

Check `complete` and `incomplete_sections` across all requested sections at
the supplied offsets. Follow each `continuations` entry with its registered
`operation` and exact `arguments`, including `output_budget`. A larger
budget can be needed even at offset zero. Keep section `next_offset` values
separate. `cerebro_timeline_structure` uses `timeline_id` and optionally
`branch_id` for a subtree. `cerebro_timeline_context` pages only explicit
external relationships. Never concatenate its repeated history preview.
Continue history or recent_events with `cerebro_timeline_events` and
`recent: true`. Report limited connections as unknown. Direct scope covers
only one source. Choose a smaller Branch if needed. Above 100 edges on one
source, use authorized Graph pagination if available or report the limit.

Create rules: Timeline needs `kind: "timeline"`, `title`; Branch needs
`kind: "branch"`, `title`, owning `timeline_id`, optional parent Branch
`parent_id`; Event needs `kind: "event"`, `title`, `timeline_id`, `occurred_at`,
optional Branch `branch_id`. Only Timeline accepts `status`. Event forbids
`parent_id`, status/start/end fields. Preserve date-only precision; do not invent
a time or timezone. Root Branch omits/nulls `parent_id`.

Use returned IDs/references. For one explicitly requested placement correction
within the same Timeline, read the current record and send its `updated_at`
as `expected_updated_at` to `cerebro_timeline_update` with the new Branch
`parent_id` or Event `branch_id`. Null clears placement. Existing write
permission is required. Reassess stale revisions. A committed pending sync
requires inspection and authorized synchronization. Never replay that write.
Deletion requires `expected_updated_at` and refuses
active children/events. Restore ancestors first. Contextual Contacts linking and
keyed creation follow live MCP schemas; older packaged CLI skill statements about
unavailable creation modes do not override the A6-R2 MCP implementation.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/timeline/SKILL.md); its CLI commands do not grant MCP authorization.
