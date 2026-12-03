# Links

Own stored internet references and observations about them. A URL in a Link is
stored, never fetched. Notes own unrelated free-form information.
`cerebro_links_query` with `action: "list"` lists/filters Links by stored fields
such as title/url/category/tags. It has no `query` argument. Exact read uses
`action: "get"`, `link_id`, optional `include_deleted`, no list filters.

`cerebro_links_save` create requires `action: "create"`, `url`, `title`;
update requires `action: "update"`, `link_id` and changes. Reuse an existing
matching Link when appropriate rather than duplicate it.

Observations have separate UUIDs and source readers, not Graph nodes.
`cerebro_links_observations` lists with optional `link_id` and `text`, or gets
with `action: "get"`, `observation_id`. Observation-save create requires
`link_id` and `content`; update requires `observation_id` and content/time.
Link lifecycle and observation lifecycle use separate tools. Preserve original
identities on Trash/restore; never treat an observation ID as a Link ID.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/links/SKILL.md); its CLI commands do not grant MCP authorization.
