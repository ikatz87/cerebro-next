# Timeline

Own historical processes, Branch hierarchy and historical Events. Tasks own
obligations, Calendar owns scheduled events, Projects owns structured project
memory. A history may connect these existing records without copying them.

`cerebro_timeline_search` defaults to listing Timelines; use `kind: "all"` and
`query` for flat discovery with contextual paths. For a summary, use
`cerebro_timeline_overview` with selected UUID as `entity_id` and
`descendants: true`. It includes structure, counts, recent history and explicit
connected summaries. Do not add Graph traversal when this suffices. Read omitted
sections with structure/events/context and their independent pagination.
`cerebro_timeline_structure` takes `timeline_id`; the other reads take `entity_id`.
Inspect `truncated`, `next_offset` and output budgets.

Create rules: Timeline needs `kind: "timeline"`, `title`; Branch needs
`kind: "branch"`, `title`, owning `timeline_id`, optional parent Branch
`parent_id`; Event needs `kind: "event"`, `title`, `timeline_id`, `occurred_at`,
optional Branch `branch_id`. Only Timeline accepts `status`. Event forbids
`parent_id`, status/start/end fields. Preserve date-only precision; do not invent
a time or timezone. Root Branch omits/nulls `parent_id`.

Use returned IDs/references. Deletion requires `expected_updated_at` and refuses
active children/events. Restore ancestors first. Contextual Contacts linking and
keyed creation follow live MCP schemas; older packaged CLI skill statements about
unavailable creation modes do not override the A6-R2 MCP implementation.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/timeline/SKILL.md); its CLI commands do not grant MCP authorization.
