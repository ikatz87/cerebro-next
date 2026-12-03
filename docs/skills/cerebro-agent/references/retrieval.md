# Efficient retrieval patterns

Inspect live schemas for unfamiliar operations. The following are choices, not a
mandatory sequence. Omit any call whose information is already sufficient.

| Request | Smallest useful route |
| --- | --- |
| Specific person | `cerebro_contacts_search` with `name: "Ana Petrović"` for literal full-name matching; select by returned identity. Use `cerebro_contacts_get` only for missing details. `query` alone uses fuzzy ranking. |
| Existing records | Direct list/search with omitted query where supported. Contacts use `cerebro_contacts_overview` with `detail: "list"`; Notes use `cerebro_notes_search {}`. Page only as needed. |
| Project | Known UUID: `cerebro_projects_get`. Otherwise `cerebro_projects_search` with `query`. For project memory choose `cerebro_projects_context` or filtered `cerebro_projects_record_search`; do not confuse record context with Graph context. |
| Historical Timeline | Discover with `cerebro_timeline_search`; summarize with `cerebro_timeline_overview` using returned `id` as `entity_id` and `descendants: true`. It includes structure, counts, recent events and explicit connected summaries. |
| Complete Timeline details | Continue only omitted sections with `cerebro_timeline_structure`, `cerebro_timeline_events` or `cerebro_timeline_context`; each has its own pagination. Overview itself has no `limit`/`offset`. |
| Connected entities | `cerebro_graph_context` with returned canonical reference as `node`, usually `depth: 1`, `limit: 10`. Follow relevant returned `entity_ref` with `cerebro_entity_get` only if source detail is needed. |
| Outstanding obligations | Tasks: `cerebro_tasks_search` with `status: "active"`, optional due bounds. Bills: `cerebro_bills_search` for existing obligations, then `cerebro_bills_overview` with `detail: "payments"` and `bill_id` to establish unpaid balance when needed. Calendar is scheduling, not proof of unpaid debt. |
| Cross-module question, unknown starting domain | `cerebro_search` with meaningful `query`, then exact source retrieval for relevant `reference` values. Use existing Graph context when the question asks about recorded connections. |
| Incomplete information | Report what the sources establish and what is missing. Refine a search only to resolve a concrete ambiguity or truncation; ask the user when multiple candidates remain plausible. |

Universal search accepts `query`, optional `modules`/`entity_types` arrays and
`limit` (1–50). It has no offset. Narrow a truncated search or use domain paging
instead of inventing an offset. Its `modules` outcomes distinguish searched,
skipped and failed providers; inspect `truncation.has_more`. Search is scoped to
authorized modules; absence of a hit is not proof about unauthorized records.

Domain result envelopes differ: Contacts search returns `data` as an array;
universal search returns `data.items` with `reference`. Universal exact read wraps
the source in `data.record`. Do not assume every
operation returns the same page shape. Preserve returned references verbatim.
Offset pages can shift under concurrent changes; qualify completeness accordingly.

An exact read is useful for full content, revision guards or financial balance.
It is unnecessary when a result already contains every fact requested. Overview
connections are explicit evidence: do not repeat the same Graph traversal just to
confirm them. A search hit without an edge must be described as a potentially
relevant result, never an established relationship. No retrieval workflow creates
links automatically.
