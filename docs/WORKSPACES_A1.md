# A1 multi-workspace management

Implementation status: **IMPLEMENTED; independent VM acceptance pending**.
Architecture: [frozen ARCH-1](ARCH1_BASELINE.md). A2 now extends initialization and availability; see [A2 lifecycle](WORKSPACES_A2.md). A3 adds [persistent MCP bindings](WORKSPACES_A3.md) on its task branch; A4–A6 remain unimplemented.

## Storage and names

One application installation serves multiple independent workspace directories.
The registry and active CLI selection are one private atomic JSON document:
`$XDG_STATE_HOME/cerebro/workspaces.json`, defaulting to
`~/.local/state/cerebro/workspaces.json`. Default new workspace directories are
`$XDG_DATA_HOME/cerebro/workspaces/<name>`, defaulting to
`~/.local/share/cerebro/workspaces/<name>`. Empty XDG variables use these defaults;
relative, noncanonical or symlinked XDG paths fail. Explicit custom workspace
locations are supported. No existing data is moved, copied or automatically indexed.

Names contain 1–64 ASCII characters, start with a letter, and allow letters,
digits, single spaces, `_`, `.` and `-`; surrounding whitespace, trailing dots
and UUID spellings are rejected. Names are unique case-insensitively within the
current user's registry. One root and one UUID have one name; rename/removal are
outside A1. Names do not replace UUID identity or authorize operations.

Registry schema 1 contains `schema_version`, `workspaces` (entries with `name`,
`root`, `profile_id`, `uid`) and `active` (a registered UUID or null). Existing
workspace-local `.cerebro/profile.json` remains authoritative for UUID, owner,
canonical root and schema. Its compatible `root` form, UUID spelling, additional
metadata, databases and skills are preserved. Every selected indexed workspace
must still match the registry. Registry files must be private owned regular files
without links; the registry directory is private, mode 0700.

## Commands

Examples use the standalone CLI; replace `cerebro` with `cerebro-next` for the
shared managed installation. Neither interface requires a model or daemon.

```sh
cerebro workspace create Personal --yes
cerebro workspace create Office -d /absolute/custom/office --yes
cerebro workspace register Existing -d /absolute/existing --yes
cerebro workspace list
cerebro workspace activate Personal
cerebro workspace activate <workspace-uuid>
cerebro workspace activate -d /absolute/existing
cerebro workspace status
cerebro --workspace Personal modules install notes --yes
cerebro -w Personal notes create --title Example --content 'Workspace-local text'
cerebro -w Personal notes list
cerebro -d /absolute/existing notes list
```

At a local terminal, explicit creation at a new path or in a verified
empty private directory runs directly. Registering an existing directory
or initializing an existing workspace requires literal `yes`. Enter cancels.
Only authorized non-interactive calls can use `--yes`/`-y` in place of input.
Without it, non-terminal input returns `confirmation_required`.
Before consent, no directories, registration, database or activation are written.
Create requires a new or empty directory. Register uses an existing directory,
creating local registration only when absent. Existing Cerebro data without a
profile requires explicit recovery; registration will not invent a replacement identity.
Registration does not initialize modules; A2 creation initializes the approved
production set. Neither operation
activates a workspace. Directory/name selection alone grants no registration
consent. Existing module installation retains its shared confirmation gate.

Registering an existing valid registration adds only the registry entry. A root
already named cannot acquire a different name; another root cannot reuse its
name or UUID. Matching retries are idempotent and validate identity first.

## CLI resolution and compatibility

Selection order for both CLIs is:

1. Explicit `--workspace`/`-w` name or UUID, or `--directory`/`-d` directory.
2. One unambiguous local layout: `CWD/workspace/`, CWD containing `.cerebro/`, or CWD
   itself named `.cerebro/` (resolve its parent). Legacy registrations need not
   be indexed in the named registry.
3. Persisted active CLI workspace.
4. `workspace_not_registered` for domain/status operations with no registration.

The local probes run in the listed order, but no layout wins over a conflicting
local candidate. All three supported layouts are considered before selection.
More than one candidate root returns `workspace_local_conflict`, including when
one candidate is invalid. An explicit selector bypasses implicit discovery and
disambiguates the choice. Conflict detection precedes registration/initialization
validation; a single invalid candidate still fails without global fallback.

Candidate entries are probed with `lstat`, including symlinks, dangling symlinks
and nondirectories. Existing canonical-path validation rejects symlinked selected
paths and symlinked metadata. CWD uses the physical directory returned by the OS:
entering through a shell symlink resolves the canonical physical workspace root.
Explicit aliases and noncanonical paths retain their existing rejection behavior.

Never recursively search ancestors or descendants. The literal child name
`workspace` triggers discovery even without registration; invalid candidates
fail closed. Local resolution validates identity, registration, permissions and
initialization using existing contracts. Legacy `not_requested` initialization
remains supported; malformed or incomplete requested initialization fails.
Resolution never creates, registers, initializes or activates a workspace.
An unregistered nested directory
may use an explicitly activated workspace; it does not inherit its parent's
registration. A present but broken local candidate never redirects to active state.
An invalid explicit or active target fails; there is no fallback. UUID/owner/root,
permission, link, schema or registry validation failures are not repaired.

Compatibility entry points are retained: standalone discovery can inspect an
unregistered exact directory, and authorized module installation can register it.
Without an explicit selection, local candidate or active choice, the managed
launcher retains its original installation workspace destination, including the
existing `user_workspace` testing layout. Its path-only `cerebro-next workspace`,
`setup-notes`, and `workspace backup/restore` remain available. Recovery may
restore the original missing managed directory; an invalid active selection still
fails. Existing domain commands, aliases, arguments, skills and result envelopes
are preserved; the root workspace command and `-w` are additive.

Human-readable Next operation output identifies the bound workspace as
`Workspace: NAME [LOCAL|GLOBAL|EXPLICIT]` (one source, no pipe characters).
Unnamed legacy workspaces use the root directory name. `GLOBAL` refers only to
the current OS user's persisted active CLI selection, never a shared database.
The compatibility fallback with no active selection uses `LOCAL`.
Existing JSON operation payloads are unchanged; structured `workspace status`
adds the `workspace.source` field. MCP uses explicit profile resolution and does
not participate in local CLI discovery or source presentation.

Use `--json` for scripted operation responses: no workspace header is added to
JSON stdout or stderr. Raw workspace path queries and skill documents retain
their existing formats. Root help is a workspace-independent navigation view;
it does not resolve selectors or inspect registration, module state or databases.
Use `capabilities` and `modules list` for workspace availability. Version output,
Application/Graph skills, module help and `calendar now` remain independent too.

Administrative create/register/list and explicit activation retain their existing
contracts. Activation without selectors retains exact-CWD/active semantics rather
than operation-routing discovery. Authorized `workspace initialize --yes` can
retry incomplete initialization; ordinary implicit operations still reject it.

Local discovery is a routing convenience, not an authorization or security
boundary. It cannot prevent an agent with unrestricted filesystem or terminal
access from discovering or accessing other workspaces. Workspace security and
cross-interface authorization are outside this change's scope.

Selectors may appear at existing directory argument levels. Different directory
values conflict. Combining a name/UUID selector with a directory conflicts even
when both refer to the same root. For create/register, use their directory option
(or root `-d`); `-w` cannot name an unregistered destination. Activate accepts a
positional name/UUID, root `-w`, or directory; conflicting inputs fail.

CLI selection is pinned for the operation. Activation from another process does
not redirect a running command. Destructive interactive confirmation identifies
the selected canonical workspace root and UUID. Existing explicitly authorized
non-interactive `--yes` operations retain their semantics. A terminal question
still requires typing `yes` even when the command includes `--yes`.

MCP, Native Tools and Hermes Notes startup continue to use their existing managed
workspace and grants. They read neither CLI activation nor CWD fallback. The tools
integration manager retains its existing managed destination. A1 creates no new
MCP binding or Hermes configuration and changes no Graph/domain protocol.

## Atomicity and recovery

Cooperating operations serialize on the registry directory before workspace
locks; bounded contention returns `workspace_busy`. Readers do not create state.
Writes fsync a complete private temporary file, atomically replace the registry,
then fsync the directory. Registry membership and activation are one snapshot;
parallel registration does not lose entries. A failure before publication retains
the previous registry and activation. Interruption at publication exposes one
complete snapshot, never partial JSON; a directory-fsync failure attempts to restore the previous snapshot under the same
lock. If both publication and rollback fail, `workspace_registry_recovery_required`
explicitly requires inspecting `workspace list` before retrying.

Local registration and the XDG registry are separate filesystem resources. If an
interruption publishes `.cerebro/profile.json` before indexing it, repeat
`workspace register NAME -d PATH --yes`; this preserves the published UUID. For
an interrupted create, use register on the retained directory. No automatic cleanup
removes user data, profiles or the previous active workspace. Unsafe/moved or
identity-mismatched targets require deliberate owner investigation, not automatic
repair. Same-UID processes are not a security isolation boundary.

## Acceptance

[Implementation evidence](testing/A1_IMPLEMENTATION_REPORT.md) separates local
checks from independent acceptance. Bundled `REAL_TEST.txt` contains the current
VM checklist. Read candidate identity from `candidate.json`; do not infer it from
an older accepted bundle. Integration into develop requires owner authorization.
