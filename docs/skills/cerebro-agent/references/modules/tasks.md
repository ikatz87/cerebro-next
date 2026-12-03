# Tasks

Own actionable obligations and their completion. A scheduled meeting belongs to
Calendar; preparing for it can be a distinct Task. `cerebro_tasks_search` lists
active tasks by default and accepts `query`, priority, activity key, due bounds,
status and pagination. Use `status: "finished"` for completion history,
`status: "all"` for both; Trash is separate via `deleted`.

Use returned UUID as `task_id` for get/update/start/finish/reopen. Create requires
`title`; due dates use schema-supported `due_at`, never invented `due_date`.
`cerebro_tasks_finish` records completion; repeating finish is a no-op.
`cerebro_tasks_reopen` clears start and completion timestamps. A note saying
“done” does not finish a Task. Exact get exposes current history, not an audit log.
Delete is soft deletion with a current timestamp guard where required, not
completion. Use stats only for an actual statistics question.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/tasks/SKILL.md); its CLI commands do not grant MCP authorization.
