# Cerebro CLI output

`cerebro` presents human-readable output by default, including when
redirected. Lists, inventories, and search results use tables. Detail, summaries,
and Graph diagnostics use labeled fields and sections. Empty collections and
available pagination information are shown explicitly. IDs are included for
follow-up commands.

Use `--json` for machine consumption.

```sh
cerebro modules list
cerebro modules list --json
cerebro notes search --query "review" --json
cerebro graph check --json
```

Structured commands retain their existing JSON keys, values, error codes,
exit statuses, and output streams. Successful JSON results go to stdout.
Explicit JSON output has no decorative text or color. BTS-UX-004
questions use the input terminal directly, even with redirected stdout and
stderr. Command-line diagnostics use stderr. Workspace
backup and restore retain the recovery parser's stderr diagnostics and
exit codes.

Help keeps the command-line help format. The workspace path and version are
plain in human mode. Their JSON objects contain `status` and `workspace` or
`version`. Skills and application documentation retain raw Markdown in human
mode. For text-only output without a preexisting schema, JSON returns
`{"status":"success","data":{"text":"..."}}`.

Forge and Workflows execution failures keep the original `failed` or
`interrupted` envelope on stdout and exit nonzero. The execution ID and
structured error are available in `data`.

The human `calendar today` view shows timed events in its effective timezone
with explicit offsets. JSON retains the stored UTC timestamps, and all-day
events retain their dates.

The default applies to Contacts, Companies, Bills, Calendar, Tasks, Shopping,
Assets, Projects, Learning, Notes, Links, Graph, global search, entity
retrieval, module management, and workspace management. The Next launcher
owns the presentation. The legacy `cerebro` entry point, offline candidate installer and
transfer helper follow their existing contracts. `cerebro native-tools`
and the older JSON Notes transport remain structured and separate from the
interactive CLI.
