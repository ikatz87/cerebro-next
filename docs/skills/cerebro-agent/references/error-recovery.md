# Validation and recovery

Parse the MCP structured result (also serialized as text). Success normally has
`status: "ok"`; inspect `data.outcome` where supplied. A selection request,
cancellation or partial result is not proof of the requested mutation. Errors
carry `code`, `message`, `stage`, `retryability`, `recovery` and sometimes `field`
and details. Preserve unfamiliar codes instead of translating them into success
or an empty result.

| Classification | Action |
| --- | --- |
| Authorization; `retryability: "never"` | Stop immediately. Owner authorization is required; no alternate execution path. Other `never` errors require inspection, not automatic replay. |
| Validation; `after_correction` | Read `field`, message and actual schema. Correct the named requirement before a corrected request. If it remains unclear, ask; do not vary random arguments. |
| Known pre-execution temporary failure; `later` | A bounded later retry is appropriate only when the response establishes that execution did not begin. A timeout alone does not prove rollback. |
| `inspect_state` or lost write response | Treat commitment as uncertain. Inspect exact authoritative state, retain original identities/request keys and follow supported recovery. Never blindly repeat a write. |

Timeline example: creating a Branch without `timeline_id` produces a field-specific
validation error. Supply the selected owning Timeline UUID; `parent_id` is an
optional Branch UUID, not a substitute. Event creation additionally requires
historical `occurred_at`. Unknown arguments are rejected; inspect the schema
instead of inventing aliases.

For `graph_sync_pending` with committed source data, preserve the returned ID/ref,
read the source if necessary and report pending Graph delivery separately. MCP has
no Graph sync tool. Request owner synchronization through trusted administration;
do not run CLI as a workaround for a denied operation. Do not repeat the create.

For `context_incomplete`/`context_uncertain`, inspect `data`:
`entity_ref`, `domain_outcome`, `request_id` and `next_action`. If a reference is
known, read it exactly. Otherwise search once using original identifying fields;
ambiguous absence is not permission for a new create. An explicit supported
recovery may replay `cerebro_context_contacts` with the identical original
`request_id`, context, mode, relationship type and payload after state inspection
and with authorization still valid. Never switch to ordinary Contacts create or a
new request ID. Learning keyed concept creation has its own `request_id`; do not
add that argument to ordinary Contacts or other unkeyed create tools.

For Bills payments, retain a stable `idempotency_key` and identical payment fields.
Inspect `cerebro_bills_overview` with `detail: "payments"`, `bill_id` for balance
and `cerebro_bills_search` with `kind: "payment"`, `bill_id` for payment records
as needed before an explicit supported replay. For an uncertain Shopping purchase,
inspect the item and purchase history; do not buy a second item to compensate. For unkeyed writes
without conclusive state, report uncertainty and request owner review.

On `revision_conflict` or changed lifecycle guards, read the current record and
reassess the intended edit; do not merely replace the guard and overwrite new
work. Use `expected_revision` for Projects records based on a previous read,
`expected_updated_at` where required, and exact reviewed revisions for Learning
verification. An atomic Notes append uses `append` alone alongside `note_id`;
never emulate it with read/replace. Avoid verification loops: one sufficient
readback or clear mutation response ends the operation.
