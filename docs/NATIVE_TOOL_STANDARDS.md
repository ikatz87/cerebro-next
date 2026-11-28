# Native tool discoverability standard

Native schemas and responses must let a model discover valid calls without
inventing identifiers or domain vocabulary. This standard applies to every new
native operation and to changes to existing operations.

- Return an additive `entity_ref` with every returned Graph entity record,
  including create, get, search/list, update, lifecycle and nested context views.
  Build it from the authoritative returned local ID and the existing adapter's
  canonical module/type, using v1 reference encoding. Preserve existing IDs.
  Reuse returned references verbatim in Graph calls; never construct `contact:1`.
- Annotate only explicitly identified entity response locations. UUID-shaped
  IDs alone do not establish Graph support. Learning areas, sessions and evidence,
  project records and revisions, groups and audit events are not Graph entities.
  Existing Graph responses already expose canonical node UIDs; preserve them.
  A pending-sync error without a safely returned identity must not invent one;
  verify the committed record before retrying writes.
- Expose every static finite argument set through JSON Schema `enum`, including
  array `items` and `null` when allowed. Use the owning domain constants where
  available. Runtime validation must reject values outside the published set
  before workspace access. Do not turn examples or free text into false enums.
- For dynamic sets, name a compact read discovery call in the argument description.
  Return actual current values and relevant constraints from the existing service.
  Do not hardcode a dynamic workspace registry into an enum that excludes valid
  custom values. For entity-dependent sets, include the selected entity and its
  allowed targets/directions in discovery; do not imply unsupported restrictions.
- Relationship descriptions must identify source and target, directed versus
  symmetric behavior, lifecycle/module/workspace requirements, and whether the
  labels belong to Graph or a separate module domain. State unavailable domain
  semantics explicitly. Never silently substitute a generic relationship.
- Verify returned references by resolving and reusing them. Check enums (including
  nullable and array choices), dynamic custom values, unsupported arguments,
  relationship direction, validation without writes, and module interoperability.
  Keep Graph Protocol v1.0.0 and application/installer contracts unchanged.

## NG6.1.1 audit of all 67 existing tools

The audit followed every registered operation's parameters (including array
items) into the Notes, Learning, Projects, Contacts and Companies validators.
No existing static finite argument set was missing an enum. The confirmed
relationship omission was a dynamic Graph registry without native discovery;
`companies_relationships.detail` now exposes its own static enum and adds that
discovery without increasing the number of tools.

| Group | Tools reviewed | Enum argument occurrences after fix | Finite arguments |
| --- | ---: | ---: | --- |
| Notes | 4 | 0 | None; text, tags, IDs, boolean and bounded pagination |
| Learning | 30 | 11 | source_kind, actor_kind, progress status, evidence_type, related_type |
| Projects | 16 | 20 | status, nullable project_type, record_type/types items, action, detail, visibility, date_field, sort, view |
| Contacts | 10 | 3 | lifecycle action, overview detail, group action |
| Companies | 7 | 3 | lifecycle action, search status, relationship detail (new) |

All remaining string arguments are IDs, version/timestamp guards, text, literal
filters, paths/URLs, provenance references or free-form domain data. Contacts
`gender`, `preferred_contact_method`, `category` and relation labels, and Companies
`organization_type` and `roles`, have no closed domain vocabulary in the current
validators. Their examples must not become enums. Group names and memberships
are discovered through `cerebro_contacts_groups`; Learning membership entity kinds
have enums and IDs come from their existing get/list/search calls.

Contacts relationships are symmetric, free-text Contact-to-Contact links stored
by Contacts; self-links are rejected. They are separate from Graph relationship
types. `get` and relationship replacement include `target_ref` for those targets.

Companies `relate` fixes the source to the selected company. The target can be any
active Graph entity from an available module in the same workspace, as a returned
`entity_ref` or Graph node UID. Graph v1 imposes no per-type entity pair restriction.
Directed edges preserve company -> target; symmetric edges normalize endpoint
order. `cerebro_companies_relationships(company_id=ID, detail="types")` returns
registered names, descriptions, `directed`, `symmetric` and endpoint constraints.
The default remains the existing list of relationships.

Graph v1.0.0 has ten built-ins: RELATED_TO, KNOWS, TEACHES, MENTORS, PART_OF,
DEPENDS_ON, USES, OWNS, ASSIGNED_TO and PURCHASED_FOR. RELATED_TO and KNOWS are
symmetric; the other eight are directed. There is **no built-in employment
relationship** or employment-specific endpoint/direction rule. Lowercase
`employs`, `employment` and `works_at` violate the uppercase type-name syntax;
uppercase variants are still unavailable unless explicitly registered in that
workspace. V1 already allows custom type registration through the existing CLI;
this fix creates no types and does not add employment semantics. Do not use
RELATED_TO, OWNS or another built-in as a substitute for employment.

Coverage: `tests/test_native_discoverability.py` checks the 67-tool inventory,
all finite argument locations and reusable Notes/Projects/Learning references;
`tests/test_native_contacts_companies.py` checks canonical references, discovery,
custom registration, both directions, invalid guesses and interoperability.
