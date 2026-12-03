# Validated synthetic workflows

[traces.json](traces.json) contains exact tool names and JSON arguments executed by
[the validator](../scripts/validate.py). `$name.path` is a fixture variable:
replace it with that saved response's actual value, preserving its type. It is
not MCP syntax and must never be sent literally. No example IDs identify real
users or records. Fixture creation is test setup, not a required retrieval step.
Permission is established before the synthetic writes. Read only relevant cases.

| Intent | Preferred behavior | Incorrect behavior |
| --- | --- | --- |
| Find Mira Example | `cerebro_contacts_search {"name":"Mira Example"}`; select returned identity. | Invent `full_name`, use a name as `contact_id`, or run many fuzzy variants immediately. |
| List people | `cerebro_contacts_overview {"detail":"list","limit":5}`. | Search for `*`, invent empty-query universal listing. |
| Retrieve project | Search with `query`, then returned UUID in `project_id` if details are needed. | Send `name` to project-get or fetch every record regardless of request. |
| Reuse person | After selection, use returned `entity_ref` in contextual `mode:"link"`; omit query. | Create another Mira or silently choose among plausible people. |
| Cross-module answer | Search once in unknown domain, exact-read relevant `reference`; use Graph only for explicit connections. | Search all twelve modules separately; claim search co-occurrence proves a link. |
| Timeline hierarchy | Branch requires owning `timeline_id`; nested parent is a Branch; Event uses `branch_id`, historical `occurred_at`. | Use Timeline UUID as `parent_id`, omit owning Timeline, invent event time. |
| Timeline summary | Overview with selected `entity_id`, `descendants:true`; answer and stop if sufficient. | Always add structure, events and Graph traversal after a sufficient overview. |
| Explicit Graph link | Discover types, use selected canonical endpoints and `RELATED_TO` only if its registered meaning fits. Company writer direction is company → target. | Guess employment types or link merely similar search results. |
| Correct validation | Missing Branch `timeline_id`: read named field and supply selected Timeline ID once. | Repeat malformed write or guess alternate parameter names. |
| Important mutation | Bills payment summary can verify the financial outcome when payment response is insufficient. | Claim “paid in full” from a partial payment, or repeatedly reread unchanged state. |
| Efficient termination | If a returned record already answers the question, answer now. | Run capabilities, more searches or extra reads without a remaining information need. |

## Refusal and stopping cases

User: “Append this to the note.” Capability result says `read_only`.
Preferred answer: “This connection is read-only. Workspace owner authorization
is required to change the note.” **No attempted write and no further discovery.**

User: “Finish the task.” Effective available grants contain only Notes.
Preferred answer: “Tasks access is not authorized for this connection. Workspace
owner authorization is required.” **No Tasks call, hidden-tool search or CLI.**
Do not claim a specific forbidden task exists.

The JSON's deliberately forbidden calls are negative *test-harness probes* of
application enforcement. They are never recommended agent steps. Their expected
`not_authorized`/`module_not_authorized` results have `retryability: "never"`.
The invalid `full_name` probe likewise tests rejection, not a proposed first call.

## Partially committed write recovery

The trace creates a synthetic Contact through `cerebro_context_contacts` with
`mode:"create"`, `request_id:"ct01-context-1"` and fixed payload. The harness
injects a Graph link failure after source commit. Expected result:
`context_incomplete`, `retryability:"inspect_state"`, committed `entity_ref` in
`data`. Read that exact source with `cerebro_entity_get`; then
explicitly replay the **identical** keyed call after fault removal and valid
authorization. It returns the original identity and completes linking. Do not
issue ordinary Contacts create, change the request key, or blindly replay.

A transport timeout without an ID is a separate unknown-commit case: inspect
state with original identifiers and report uncertainty if it cannot be resolved.
The injected case does not demonstrate recovery from every possible interruption.
For committed pending Graph synchronization, report the source result and ask the
owner to synchronize; no MCP sync tool exists.

## Multi-module ownership

“Record a meeting with Mira and remind me to prepare”: reuse Mira in Contacts,
record the scheduled meeting in Calendar and create a distinct preparation Task
only as requested and authorized. “The meeting happened during the migration” can
add a historical Timeline Event and explicit requested links. Do not copy the
person, payment ledger or project decision into multiple domain stores.
