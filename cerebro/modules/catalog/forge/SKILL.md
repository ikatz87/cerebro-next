# Forge

For unfamiliar fields use `cerebro capabilities --module forge --schema --json`.
Commands accept `--request '{"target":"Tool Name"}'` or `--request @request.json`.
Use `list` with optional `query` to find a tool, or `show` with its known
`target` and optional `version`. Check the existing source and ports first.
Create a draft with `name`, `description`, `source`, `inputs` and `outputs`.
The source defines `run(inputs)` and returns a dictionary of output ports.
Read back the exact draft with `show`. A `probe` with `target`, `inputs`
and `expected` runs code and requires separate authority. The owner
reviews `show` and approves the precise `target`, `version` and
`fingerprint` at a local terminal. Revisions require a new approval.
Check approval again on that version. Verify a requested run with
`execution` and the returned `run_id`. Investigate interrupted runs before retrying.
