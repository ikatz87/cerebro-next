# Cerebro Projects

Run `cerebro projects -d WORKSPACE --help` for command options. Install in an
existing directory using `cerebro modules install projects -d WORKSPACE --yes`
once the owner authorizes installation. Without explicit directory selection,
Cerebro uses the exact current directory.

Use `create --name NAME` to register a project. The default work status is
`planned`. Use `list` for all projects outside Trash and `find --name TEXT` for
case-insensitive substring matching. Names can be shared. Use each result's
`id` with `get`, `update`, `delete`, and `restore`. Use `update UUID --clear FIELD`
to clear an optional field. Paths are stored as literal references. Repository
URLs must use HTTP or HTTPS without embedded credentials.

Before deletion, confirm the target UUID with the owner. After approval, run
`delete UUID --yes`. Use `trash list`, `get UUID --include-deleted`, and
`restore UUID` to inspect and recover deleted projects. Work status is preserved.

Successful commands write JSON to stdout. `list`, `find`, and `trash list`
return records in `data.items`. Record operations return the project in `data`.
Errors write JSON to stderr and exit with code 1.
