# Local workspace initialization

Run `cerebro init` in the exact directory that will hold the data. In the
BTS-UX-004 source CLI a verified empty, private (0700) directory needs no
second decision at a local terminal. For existing contents, review the
absolute path and Recovery scope. Type exactly `yes` and press Enter once.
Enter alone, any other answer, EOF or an interrupt cancels the operation.
An unverifiable directory stops the command before initialization.

Use `cerebro init --yes` for previously authorized non-interactive use.
The flag cannot skip a terminal question. Without it a pipe or file,
including one containing `yes`, returns exit 1 and `confirmation_required`.
With `--json`, that error includes `workspace.root` on stderr. A terminal
decline returns `{"status":"cancelled","root":"…"}` on stdout with exit 0.
Neither case initializes the workspace. The question goes to the input
terminal separately from both output streams.

The directory may already contain ordinary user files. They stay in place and
are included in full-workspace Recovery snapshots. Unsupported entries such as
symbolic links prevent first initialization. Select a user-owned directory
outside application and Recovery storage.

A group-writable target such as mode 0775 is rejected with
`unsafe_permissions`. A private child under a group-writable ancestor is
rejected with `recovery_initialization_failed`. Someone with write access
to the ancestor could replace the child directory entry. The diagnostic
identifies the selected workspace and the directory that failed the check.

To use a different workspace, select an existing directory you own outside
the rejected tree, with trusted ancestors and no group or other write access.
Change to it, verify the absolute location with `pwd -P`, and run
`cerebro init`. Its contents will enter Recovery. To use the original
location, the owner must first decide whether to restrict write access on
the offending directory, which affects everyone who shares it. Keeping
shared write access there leaves that location unsupported.
If the rejected directory also protects per-user storage (for example, a
group-writable home), its owner must resolve that path before any workspace
can use the affected storage.

Workspace identity, SQLite databases, Graph and module files live in the
selected directory's `.cerebro/`. Initialization prepares Assets, Bills,
Calendar, Companies, Contacts, Learning, Links, Notes, Projects, Shopping,
Tasks and Timeline. Repeating it preserves the UUID, existing records and
module availability. An interrupted initialization with a valid identity can be
retried. An unidentifiable partial workspace, missing previously ready database
or schema requiring migration needs owner recovery before initialization.
If the local identity is missing but Recovery already records this path,
initialization stops and reports the retained UUID for inspection.

```sh
cerebro workspace status
cerebro modules list
cerebro modules disable notes
cerebro modules enable notes
```

For a change in module availability, check the displayed module and
workspace and type exactly `yes` once. Disabling hides the module from
existing integrations. Enabling restores access under existing grants.
Both actions preserve data. There is no non-interactive approval flag.

CLI data commands use the current directory, or an explicit `-d DIRECTORY`
or `-w REGISTERED_NAME_OR_UUID`. They do not search parents, a child named
`workspace`, or a globally active space. An optional name can be assigned in
the initialized directory with `cerebro workspace register NAME`. Confirm
registration with `yes` after checking the selected directory.
The owner can access a retained Alpha 4 workspace at its original path.

New per-user resources are under the private directory `~/.cerebro/`:

| Path | Contents |
| --- | --- |
| `app/` | Default application installation and runtime |
| `recovery/` | Recovery catalogs and generations by workspace UUID |
| `workspaces.json` | Optional registry of named workspaces |
| `mcp/bindings.json` | Explicit installation and workspace grants |

Existing XDG registry, Recovery history and MCP bindings are selected in place
for each resource. If both locations contain the same resource, the operation
reports a conflict and requires an owner decision. No data migration is part
of initialization. An existing grant, including an earlier `all` grant,
keeps its recorded module set. Installing or enabling Timeline does not
grant access to an existing binding. Data calls on a binding use MCP stdio.
An MCP client must use its granted tools. Shell commands, the owner CLI and
direct SQLite access are outside that grant. The owner CLI continues to
operate on the workspace selected by the owner.

On a fresh installation, configure an explicit MCP binding for an initialized
workspace. The legacy Hermes Native Tools bridge requires the managed workspace
recorded by an older installation. It cannot select a local workspace on a new
installation.
