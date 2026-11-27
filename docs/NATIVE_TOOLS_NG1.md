# NG1 native tools

NG1 adds an optional in-process Python interface for an explicitly registered
Cerebro workspace. The host selects tools to advertise, supplies workspace and
permission configuration, and forwards decoded function-call names and arguments.
The same interface can be used without a model.

## Architecture

`Native tool → application operation → Notes domain service → SQLite + Graph`

- [`cerebro/native_tools.py`](../cerebro/native_tools.py) exposes the registry,
  function-calling definitions, and the dispatcher.
- [`cerebro/application/operations.py`](../cerebro/application/operations.py)
  owns workspace context, parameter validation, operation registration, effect
  authorization, and result translation.
- [`cerebro/application/notes.py`](../cerebro/application/notes.py) registers
  the four tools explicitly. It calls the existing Notes `service` and
  `queries` functions directly.
- Notes still owns its SQLite transactions, IDs, visibility rules, and Graph
  delivery. The Notes row and outbox revision commit in one source transaction.
  Notes then attempts Graph delivery through the existing SDK.

## Registry and dispatcher

`list_tools()` returns definitions ordered by name. `list_tools(group="notes")`
filters by the registered group and returns an empty tuple for an unknown group.
`get_tool(name)` returns a single definition or `None`. Discovery depends only
on registration, so a discovered tool may still be denied or unavailable in
that workspace. Each definition includes `name`, `description`, `group`,
`effect`, and `input_schema`. `as_function_tool()` exports the standard
`{"type": "function", "function": {"name": ..., "description": ..., "parameters": ...}}`
envelope. The host can adapt this shape to its own function-calling API.

`ToolRegistry.register(Operation(...))` registers a trusted Python handler
with its name, group, effect, and parameter declarations. Names are unique
across groups. The registry rejects duplicate names. Each definition exposes
an object JSON Schema with named properties, required fields, and
`additionalProperties: false`. The declarations drive both discovery and
runtime validation. Notes applies its domain rules after structural validation,
including UUIDv4 parsing, nonblank text, prohibited characters, and tag
normalization. The built-in engine registers only the four tools below.

`execute(name, arguments)` takes a tool name and a decoded JSON object. It
rejects unknown names, unexpected fields, missing fields, and invalid types or
bounds. The application checks the operation effect before accessing workspace
state. It then calls the handler with the configured workspace and validated
arguments and returns a dictionary that can be encoded as JSON.

## Workspace and authorization

The host supplies one explicit path when constructing an engine. Relative
paths bind to the construction-time working directory. Native calls accept
no workspace, profile, filesystem path, or permission override. Cerebro's
existing workspace checks enforce a canonical directory, ownership, and
registration. Notes requires a valid installation receipt and verifies the
storage's workspace binding. For an installed Next candidate, use its managed launcher and discover the
active release interpreter from the installation status:

```sh
cd /home/ilija/profiles/ilija/cerebro_next
prefix="$PWD/testing/install"
"$prefix/bin/cerebro-next" --version
"$prefix/bin/cerebro-next" workspace
"$prefix/bin/cerebro-next" setup-notes --yes
python3 -I "$PWD/bundle_for_testing/next_install.py" status --prefix "$prefix"
```

The VM install also publishes `~/.local/bin/cerebro-next`. The absolute
launcher path works before a new shell picks up PATH changes. Run the Python
example using the absolute `python` field from status with `-I`, and use the
`workspace` field as the engine path. Query status again after an upgrade or
rollback when invoking that interpreter directly.

`Effect.READ` grants get and search. `Effect.WRITE` grants create and update,
including the Graph delivery attempted by those operations. Grants are
independent and empty by default. The caller controls which grants to give an
engine or model interaction. A grant does not create or install workspace
resources. The effects govern tool calls inside the host process. Operating
system permissions still govern other code running under the same user.

Get and search use the existing Notes SQLite read-only connection. They do
not register or initialize a workspace, install or migrate Notes, repair
storage, synchronize Graph, or drain a pending outbox. Reads can succeed when
Graph storage is unavailable. Normal OS access-time behavior may still apply.

## Tools and JSON Schema parameters

All tools belong to `notes`. `get` and `search` include visible notes only.

| Tool | Effect | Required fields | Optional fields | Result data |
| --- | --- | --- | --- | --- |
| `cerebro_notes_create` | `write` | `title`, `content` | `category`, `tags`, `pinned` | Note ID, metadata, and preview |
| `cerebro_notes_get` | `read` | `note_id` | None | Full note and metadata |
| `cerebro_notes_search` | `read` | `query` | `limit`, `offset` | Ranked previews, counts, and next offset |
| `cerebro_notes_update` | `write` | `note_id` and at least one editable field | `title`, `content`, `category`, `tags`, `pinned` | Note ID, metadata, preview, and `changed` |

| Parameter | JSON Schema constraints |
| --- | --- |
| `note_id` | Nonempty string. The Notes service requires a UUIDv4. |
| `title` | String of 1–200 characters. |
| `content` | String of 1–262,144 characters. Line breaks are preserved. |
| `category` | String of 1–100 characters, or `null`. |
| `tags` | Array of up to 32 strings, each 1–64 characters, or `null`. |
| `pinned` | Boolean. |
| `query` | String of 1–256 characters. Search uses case-insensitive literal matching in title, content, category, and tags. |
| `limit` | Integer from 1 to 100. Defaults to 20. |
| `offset` | Integer from 0 to 1,000,000. Defaults to 0. |

Create defaults to no category, no tags, and `pinned=false`. Update leaves
omitted fields unchanged. `category: null` clears the category. `tags: null`
and `tags: []` both clear all tags. A supplied tags array replaces the prior
array. Tags must be nonblank, without commas or control characters, and at
most 64 characters before and after normalization. Notes trims surrounding
whitespace, normalizes Unicode to NFC, applies Unicode case folding, and
normalizes to NFC again. It removes duplicates after normalization and sorts
the resulting tags lexicographically. For example, `[" Work ", "WORK", "Café"]`
is stored as `["café", "work"]`. `title`, `content`, and `pinned` reject `null`. A no-op update returns
`changed: false` and keeps the note timestamp and identity.

## Result contract

Every call returns a `status`. `ok` includes `data`. Other statuses include
`error.code`, `error.message`, and `error.stage`. `committed_pending_sync`
also carries the Notes result in `data` when available. Stages are `lookup`,
`validation`, `authorization`, and `execution`.

| Status | Meaning |
| --- | --- |
| `ok` | Completed. A write may be a no-op, as indicated by `changed: false`. |
| `rejected` | The tool, input, permission, or known domain precondition was rejected. This call did not commit a write. |
| `committed_pending_sync` | Notes committed and Graph delivery or acknowledgement is pending. The code is `graph_sync_pending`. Keep the returned Note ID and reconcile Graph separately. |
| `internal_error` | Execution failed internally in a non-writing path. |
| `commit_unknown` | A write failed without enough evidence to determine whether it committed. Verify workspace state before considering a retry. |

Known errors retain domain codes such as `invalid_uuid`, `note_not_found`,
`note_deleted`, `module_not_installed`, and `notes_database_error`. The result
uses sanitized messages in place of raw exception text, filesystem diagnostics,
or Python tracebacks. An outbox revision can remain pending after Graph already
applied it if acknowledgement failed. Notes reads still reflect the source
transaction. A no-op update can surface an older pending revision for that note.
The dispatcher never retries writes. Existing Graph sync can be run separately
through `Graph(workspace).sync("notes")` by the trusted host or through the CLI.

## Minimal Python example

```python
from cerebro.native_tools import Effect, NativeToolEngine

engine = NativeToolEngine("/absolute/path/to/workspace", allowed_effects=(Effect.READ, Effect.WRITE))
functions = [tool.as_function_tool() for tool in engine.list_tools(group="notes")]

created = engine.execute("cerebro_notes_create", {"title": "Lab log", "content": "First observation."})
if created["status"] == "ok":
    note = engine.execute("cerebro_notes_get", {"note_id": created["data"]["id"]})
    print(note)
else:
    print(created)
```

## Open architectural decisions

Cross-module transaction semantics and coordination across database boundaries
remain open. NG1 uses the existing Notes outbox and Graph delivery and adds no
cross-module write path. Fine-grained grants, per-call approval policy,
operation idempotency, and provider-specific adapters remain host or future
interface decisions.

## Independent verification

See the [accepted NG1 VM checkpoint](testing/NG1_ACCEPTANCE_CHECKPOINT.md).

Run `python -m pytest -q tests/test_native_tools.py tests/test_notes.py tests/protocol_v1/`
and `python -m pytest -q` in a development environment with the repository's
dependencies. For an offline package, install its `requirements.txt` with
`pip install --no-index --find-links BUNDLE/wheels --require-hashes -r BUNDLE/requirements.txt`
in a disposable virtual environment. From outside the source checkout, install
Notes in two disposable workspaces. Check discovery and exported schemas, run
the example, search and patch the note, repeat the read from a new engine, and
check that the second workspace cannot retrieve the ID. Repeat create with a
read-only engine and check that it rejects the call. On a disposable workspace,
induce a Graph delivery failure, confirm the distinct pending status and the
visible source record, then restore delivery and sync Graph. Record results
with the tested source commit and application wheel SHA-256.
