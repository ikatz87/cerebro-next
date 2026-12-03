# Assets

Own physical inventory and Asset Groups. Planned purchases belong to Shopping.
`cerebro_assets_query` lists without a query using `action: "list"`; filters
include `name`, `asset_type`, `group`, location and custom properties. Exact get
uses `action: "get"`, `asset_id`, optionally `include_deleted`; omit list filters.

Create with `cerebro_assets_save` using `action: "create"`, `name`, existing
`asset_type`. Inspect `cerebro_assets_catalog` for types/fields only if unknown.
Custom `properties` are arrays of objects with `name` and string `value` using
the declared field grammar, not a JSON string or arbitrary object map.
`cerebro_assets_catalog_write` can create a type or add a field when requested
and authorized. Definition records are not Graph nodes.

Update uses `action: "update"`, `asset_id` and changes. Asset Group operations
are separate: groups for reads, group-save for writes. Group deletion requires
no active members. Lifecycle uses `kind: "asset"` or `"group"`, `entity_id`,
`action`. Do not assume an Asset Type identity is an Asset identity.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/assets/SKILL.md); its CLI commands do not grant MCP authorization.
