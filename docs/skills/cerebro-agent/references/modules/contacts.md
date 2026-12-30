# Contacts

Own people, not organizations. `cerebro_contacts_search` accepts literal full
names in `name`, separate `first_name`/`surname`, and combined filters. `query`
alone uses fuzzy ranking. Dedicated `phone` and `email` match primary fields;
do not assume secondary values or accent normalization. A name is not an identity.
Use `cerebro_contacts_overview` with `detail: "list"`, `limit`, `offset` to browse;
follow `next_offset`. `cerebro_contacts_get` requires numeric `contact_id`.

Before create, search and select existing candidates; ask on ambiguity. Create
requires `name`; surname is separate. Update supplies `contact_id` and changed
fields. `groups`/`tags` collections replace prior values. Group deletion uses
`cerebro_contacts_group_update` with `confirm: true`; membership uses `name`,
`contact_id`, `action: "add"` or `"remove"`.

Read namesakes by ID and compare only the necessary distinguishing facts.
Birthplace does not establish residence. Never put it in `city`. Personal
`email` and `business_email` are separate. A brief result may omit the latter.
Check the exact record. If the requested value is missing, wait for it and
then update only that field on the rechecked ID.

Contact lifecycle delete requires current `expected_updated_at`; restore preserves
identity.

## Retained Contacts data in UX011

On `migration_required`, pause dependent work and explain the blocker.
There is no MCP migration tool. A transport invocation, even one with
unrestricted access, cannot perform the owner preview or apply. Keep the
binding and permissions unchanged. Do not switch to shell or direct storage.

Refer the local owner to the [existing workspace procedure](../../../../WORKSPACES_A2.md#migration-requirements)
or [Serbian manual](../../../../user-guide/WORKSPACE_MIGRATION.sr.md).
The owner starts with `cerebro workspace migrate --module contacts --preview`
in that exact workspace. Only validated schema 9 can be converted to 10.
Built-in reinstall, initialization and enable are not migration procedures.
Sorted IDs do not identify the source of a directed relationship. Leave
unclear meanings, explicit type declarations and the final terminal decision
to the owner. A complete preview grants no authority. Never supply an answer.

If publication is pending, report possible committed changes and stop.
Do not replay business operations or drain queued effects. Once protection
and readiness are confirmed, use authorized reads to verify the original
records and both directions before resuming outstanding work.

## Relationships in UX009

Check live discovery and access first. Use `cerebro_contacts_relation_types`
to inspect the selected workspace's vocabulary. Read
`cerebro_contacts_relations` with `contact_id` and `target_id` in both
directions. Use the first contact's role or its registered inverse.
Reuse the active type. Ask for a decision before registering a new type
with `cerebro_contacts_relation_register`. A label or alias is never a
new identity. “Partner” and “student” require clarification before writing.
Do not infer gender or related family links.

Add one role with `cerebro_contacts_relation_add` and `relation_type`.
For a clear transition use `cerebro_contacts_relation_replace` with both
IDs, `old_type`, `new_type` and the current relationship's `id` as
`expected_id`. Do not ask the same question again. Preserve independent
roles. To end one role use `cerebro_contacts_relation_end` with the pair,
`relation_type` and `expected_id`. Omit unknown event dates. Recheck both
directions after a change or conflict. Use `history: true` only for an
authorized historical read. A preview of proposed exclusions authorizes no
relationship changes. Recheck conflicts and revision before activation.

`cerebro_contacts_relations_replace` uses parallel `target_ids` and
`relation_types` arrays for the **whole collection**. Omitted roles end.
`cerebro_contacts_relations_remove` ends **all** roles for a pair. Never
use either for one incidental addition or transition. Graph types are separate.

## Context links

For contextual reuse use `cerebro_context_contacts` with `mode: "link"`, selected
`entity_ref`, `context_ref`, no `query`. Creation modes require a stable
`request_id`; see error recovery. Do not interpret `company` text as an explicit
Company Graph link.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/contacts/SKILL.md); its CLI commands do not grant MCP authorization.
