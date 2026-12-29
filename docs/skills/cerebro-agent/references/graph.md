# Graph Protocol 1.0.0 through MCP

Modules own source records. Graph owns explicit typed connections among supported
entities in the same workspace. Local IDs, immutable entity UIDs and assigned
Graph node UIDs are different identities. Copy returned canonical references;
never manufacture a reference from a name. Source references have the form
`module:entity_type:encoded_local_id`. Preserve encoding; do not decode/re-encode
or substitute one kind of ID for another.

`cerebro_entity_get` takes `reference`, including searchable non-Graph source
records. `cerebro_graph_context` takes `node` (supported canonical Graph reference
or node UID), optional `depth` (0–5), `direction` (`out`, `in`, `both`),
`relation_type`, `limit` (1–500, includes root), and `include_inactive`.
Use small bounds. Inspect `truncated` and `truncation_reasons`. Nodes carry
`distance`, `entity_ref` where resolvable and `provenance`; relationships identify
type, direction and endpoints. BFS provenance labels describe hop distance, not a
Timeline parent-child relationship. Timeline context separately preserves its
source direct/descendant provenance and does not recursively explore neighborhoods.

Bills have source readers but no Graph entities. Project records and Link
observations also are not Graph nodes. Do not send their references to Graph or
invent Graph IDs. A project itself can participate. Check support for other kinds
rather than assuming every searchable record has a neighborhood.

For a requested link, establish write/module permissions and resolve ambiguous
endpoints first. Discover registered types and direction/endpoint constraints
with `cerebro_context_types {}`, or company-specific
`cerebro_companies_relationships` with `company_id` and `detail: "types"`.
After directory initialization, `EMPLOYS` connects an organization to a Contact
and `HAS_BRANCH_AT` connects an organization to a Place. Both require grants for
the source and target. If a required type is missing, ask the workspace owner.

Supported explicit routes include:

- `cerebro_companies_relate`: `company_id`, `target` reference or node UID,
  `relation_type`. A directed edge goes from the company to the target.
- `cerebro_companies_employ` takes `company_id` and a confirmed `contact_ref`.
  `cerebro_companies_branch_link` takes `company_id` and `place_id`. Use
  the returned relationship UID to read local channels or end/restore the link.
- `cerebro_context_contacts`: `context_ref`, `mode: "link"`, selected Contact
  `entity_ref`, registered `relation_type`. Omit `query` and creation fields.
  A directed edge goes from context to Contact. This is not a general link writer.

Directed edges preserve source/target order. Symmetric types normalize order;
recreating an active logical edge reuses it. Never infer a relation from co-occurring
names, search ranking or similar descriptions. In UX009, [Contacts](modules/contacts.md)
owns a separate workspace vocabulary with symmetric and directional roles.
Recording a Contacts relationship creates no Graph edge.
Contact company text does not prove an explicit employment edge.
After writing, read the edge through an authorized relationship reader or
bounded Graph context. Verify the returned pair, direction, type and usability.
If a truncated result omits the edge, verification remains open.

Ordinary deletion is soft deletion. Entity and edge lifecycle are independent;
restoring a source does not restore an explicitly deleted edge. Default retrieval
omits unusable relationships; history may show `usable: false`. Do not present
historical/inactive edges as current usable connections. No cross-workspace links,
inferred edges or automatic relationship strengthening are supported.
