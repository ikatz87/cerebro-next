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
identity. Contact-to-Contact relations are domain-owned symmetric free text;
`cerebro_contacts_relations_replace` uses parallel `target_ids` and
`relation_types` arrays and replaces the collection. Preserve unrelated
pairs. For a colleague relationship write once and verify reciprocal IDs
and type with two exact reads. Graph types are separate.
For contextual reuse use `cerebro_context_contacts` with `mode: "link"`, selected
`entity_ref`, `context_ref`, no `query`. Creation modes require a stable
`request_id`; see error recovery. Do not interpret `company` text as an explicit
Company Graph link.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/contacts/SKILL.md); its CLI commands do not grant MCP authorization.
