# Tasks

Own actionable obligations and their completion. A scheduled meeting belongs to
Calendar. Preparing for it can be a distinct Task. `cerebro_tasks_search` lists
active tasks by default and accepts `query`, priority, activity key, due bounds,
status and pagination. Use `status: "finished"` for completion history,
`status: "all"` for both. Trash is separate via `deleted`.

Use the returned UUID as `task_id` for get/update/start/finish/reopen. Create
requires `title`. Check the live authorized schema for TASKS-001 support.

- On `cerebro_tasks_create` or `cerebro_tasks_update`, use `due_date` for a
  calendar day (`2028-02-29`) or `due_at` for an instant with Z or an offset.
  Never send both values or invent midnight. Omission means no initial deadline
  or preserves the current one on update. Setting either replaces the other.
  Send `null` for the stored field to clear it. Equal values are a no-op.
- Search uses inclusive `due_date_after` / `due_date_before` for dates or
  `due_after` / `due_before` for instants. Each excludes the other kind and
  undated tasks before pagination. Page separately for both kinds.
- On `cerebro_tasks_get` and search, supply `timezone` (e.g. `Europe/Belgrade`)
  for derived `overdue`. An active task is late after that local day ends or
  its exact instant passes. Omission gives no flag. Verify linked Timeline
  summaries by task ID. Deadlines schedule no reminders or Calendar changes.
- On a migration or Recovery blocker, stop dependent work and refer the
  same workspace to its local owner. Never attempt CLI migration, grant changes
  or replay after a possibly committed write.

`cerebro_tasks_finish` records completion. Repeating finish is a no-op.
`cerebro_tasks_reopen` clears start and completion timestamps. A note saying
“done” does not finish a Task. Exact get exposes the current cycle only.
Delete moves the task to Trash without finishing it. Supply the current
timestamp guard where required. Use stats only for a statistics question.

For domain semantics see the [Tasks contract](../../../../tasks/CLI.md).
CLI instructions confer no MCP authorization.
