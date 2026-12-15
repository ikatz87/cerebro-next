# Organizations

Own organizations. People belong to Contacts. `cerebro_companies_search`
accepts `name`, organization type, primary details and `roles`; omit filters to
list. Names can be shared. Use returned UUID as `company_id` for
`cerebro_companies_get` and updates. Roles describe business relationships and
are separate from organization type.

Create requires `name`. Updates preserve omitted fields; `roles`, `phones`,
`emails` replace whole supplied collections. Use schema-supported null values
for clearing fields. Lifecycle delete requires `expected_updated_at` from get.

For explicit connections, `cerebro_companies_relationships` with
`detail: "types"` discovers types, direction and endpoint constraints.
`cerebro_companies_relate` takes `company_id`, `target`, `relation_type`;
directed source is this company. Do not invent an employment type or reverse an
edge to fit the available writer. Read relationships only when the request needs
them. Missing Graph delivery does not justify recreating the organization.

The public CLI is `cerebro organizations`. MCP keeps its existing operation names and the `companies` grant. Discover the workspace definitions for
`EMPLOYS` (organization to Contact) and `HAS_BRANCH_AT` (organization to Place).
Use `cerebro_companies_employ` or `cerebro_companies_branch_link` with confirmed
IDs. End and restore a link by organization, kind and the same relationship UID.

For addresses, `cerebro_companies_branches` returns all matches, optionally by city.
For a complaint, `cerebro_companies_complaint_contact` returns all candidates when the branch
is ambiguous. Ask for a selection even when only one candidate has an email. With a selected
UID, report its local channel or its absence. Label any central contact as central. Send nothing.
Branch reads and writes require both Companies and Places. Employment requires Companies and
Contacts. For pending links inspect the selected pair before resuming with the same IDs.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/companies/SKILL.md); its CLI commands do not grant MCP authorization.
