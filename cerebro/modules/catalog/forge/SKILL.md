# Forge

Use `cerebro forge --help` and `cerebro capabilities --module forge`.
Commands accept `--request '{"target":"Tool Name"}'` or `--request @request.json`.
Create a draft with `name`, `description`, `source`, `inputs` and `outputs`.
The source defines `run(inputs)` and returns a dictionary of output ports.
Use `probe` with `inputs` and `expected` to compare results. The owner
reviews `show` and approves the precise `target`, `version` and
`fingerprint` at a local terminal. Revisions require a new approval.
