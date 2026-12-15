# NG9.1.1: local MCP stdio

The managed Next launcher executes application operations through `NativeToolEngine`
and a dedicated MCP `ToolRegistry` composition using the official `mcp==2.3.0` SDK. The adapter runs locally
over stdin/stdout; it starts no HTTP listener and requires no background service.
NG9.2 is **ACCEPTED / VERIFIED** following owner-confirmed independent VM and
Hermes functional acceptance with `gemma4:26b` on candidate
`ng-0b97ef2fa0f4cb574f062d78f4a91fc4ac643086`. See the
[acceptance checkpoint](testing/NG92_ACCEPTANCE_CHECKPOINT.md). The sealed
candidate is unchanged; NG6.2.1 acceptance remains frozen in its own scope.

## A6-R2 permission-aware workflows

A6-R2 adds MCP-only coverage while retaining the frozen Native inventory. Start
with `cerebro_capabilities` for effective effects/modules, binding scope/revision
and recovery instructions. It remains discoverable for valid bindings even if no
domain module is available. Initialization instructions give the same short policy;
clients that do not forward them can use capabilities as the portable fallback.

Persistent grants remain explicit. Installing a module never expands a grant or
removes previously authorized Graph functionality. Endpoint grants apply through
nested summaries, canonical references, node UIDs, relationship writes and bounded
traversal. Permanent authorization denial means stop and inform the user; do not
look for another tool or CLI execution path. Correct validation fields before a
corrected call. Inspect state before recovering pending/uncertain writes.

For cross-module work use `cerebro_search` for candidate source references,
`cerebro_entity_get` for exact records, and `cerebro_graph_context` for explicit
Graph edges with direction/type and direct/descendant provenance. Search matches
do not establish relationships. Bills and other non-Graph records have source
retrieval only.

Contacts listing: `cerebro_contacts_overview` with `{"detail":"list","limit":20,"offset":0}`.
Contacts literal `name` and filtered `query` also match joined full names; query
alone retains fuzzy ranking. Notes listing: `cerebro_notes_search` with no query.
Atomic append: `cerebro_notes_update` with `note_id` and `append`, omitting
replacement fields. `cerebro_notes_lifecycle` supports soft delete/restore.
Assets, Bills, Links and Shopping now expose their production domain workflows;
inspect each compact schema for kind/action-specific required fields.

Default fully granted MCP discovery is 119 read/write or 53 read-only tools;
explicit Timeline adds 9/6. [A6-R2 contracts, measurements and acceptance](testing/A6_R2_STABILIZATION_IMPLEMENTATION.md)
record local evidence and independent model gates. No model token savings are
claimed from tool counts or schema bytes.

## Start and select modules

Use an already installed managed launcher with its configured workspace:

```sh
cerebro mcp serve
cerebro mcp serve --module all
cerebro mcp serve --module notes
cerebro mcp serve --module notes --module tasks
cerebro mcp serve --allow-write
cerebro mcp serve --module notes --allow-write
```

For an unbound server, omitting `--module` or selecting `all` retains access to the pre-Places module set. Name `places` explicitly to authorize it. A persistent binding always uses its saved selection.
Repeat `--module NAME` to select several modules. `all` cannot be combined with
individual modules; unknown modules fail startup. Names above are examples,
not a fixed adapter inventory. New trusted Registry operations need no adapter
changes. Discovery reuses Registry names, descriptions and JSON input schemas.
Module selection is enforced again on every call, including direct calls to
tools absent from discovery.

The default grant is READ. `--allow-write` explicitly adds WRITE for this
process. Discovery hides operations outside the granted effects. Direct calls
to ungranted writes still go through Engine validation and authorization and
cannot perform the write. Selecting a module does not install it or authorize
workspace registration. Existing module availability rules remain in force.

The managed installation binds one workspace for the process lifetime,
independently of the client's working directory. There is no MCP `--workspace`
option, and tool arguments cannot change the workspace or expand grants.
Startup does not prompt, install modules, register workspaces, or run migrations.

## Configure a client

For clients that use an `mcpServers` configuration, use an absolute path to the
managed launcher for the intended installation. Replace this example path with
your actual launcher; do not point at the source checkout or a release's Python.

```json
{
  "mcpServers": {
    "cerebro": {
      "command": "/absolute/path/to/managed/bin/cerebro",
      "args": ["mcp", "serve", "--module", "notes"]
    }
  }
}
```

Add `--allow-write` to `args` only when this client should be allowed to write.
Clients with another configuration format should use the same command and
argument array in their stdio server settings. This is independent of the
existing Hermes native-tools adapter and does not configure Hermes automatically.

## Results, diagnostics and shutdown

Each call preserves the complete Engine result envelope in both
`structuredContent` and a JSON `TextContent`. `isError` is true whenever the
Engine status is not `ok`, including `rejected`, `commit_unknown`, and
`committed_pending_sync`. Validation, authorization, domain errors, canonical
Graph references and partial-commit details retain their existing meanings.
See [the native result contract](NATIVE_TOOLS_NG1.md).

Do not automatically retry uncertain or partially committed writes. Inspect the
returned state and follow the existing recovery instructions for the operation.
The adapter never retries writes. Synchronous Engine calls run serially in an
AnyIO worker; cancellation does not abandon an executing worker call. Client
disconnection is not proof that a write rolled back.

Stdout belongs exclusively to the MCP protocol. Help, argument errors and
ordinary handler diagnostics go to stderr; configure clients to capture stderr
separately. Complete the MCP initialization handshake before calling tools.
Wait for required responses before closing stdin; EOF ends the connection.

## Offline runtime and verification

Install the complete pinned runtime from `scripts/requirements-runtime.txt`,
using the existing offline Next installation workflow. The current wheel
inventory and hashes cover Linux x86_64 / CPython 3.12. Native wheels also impose
platform constraints, including the bundled cryptography wheel's glibc 2.34
minimum. This inventory does not certify other Python versions, architectures,
or older glibc. HTTP libraries are SDK dependencies; no HTTP transport is exposed.

Focused verification uses `tests/test_mcp_server.py`: real SDK stdio clients,
module/effect filtering, bound workspace isolation, errors and uncertain writes,
diagnostic output, EOF, and a fresh hash-verified offline installation with an
installed launcher outside the checkout. Adapter unit tests are separately
identified and do not substitute for transport checks. Local tests do not
certify a VM installation or an external model/client acceptance run.
