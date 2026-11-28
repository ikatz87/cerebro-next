# NG6.1 native tool inventory

NG6.1.1 adds canonical `entity_ref` responses and Graph type discovery via
`cerebro_companies_relationships` with `detail="types"`. The 67-tool inventory
is unchanged. See [the native tool standard and audit](NATIVE_TOOL_STANDARDS.md).

Two independently selectable groups; every name starts with `cerebro_`.
All operations use the host-selected workspace. The host must grant `read` or
`write` explicitly. A write grant does not implicitly grant reads or install modules.

| Group | Operation suffix | Effect | Purpose |
| --- | --- | --- | --- |
| contacts | contacts_search | read | Fuzzy query or combined literal filters; compact candidates |
| contacts | contacts_get | read | Full record and resolved contact relationships |
| contacts | contacts_overview | read | Statistics, recent contacts, Trash or audit |
| contacts | contacts_groups | read | Registered groups or one group's members |
| contacts | contacts_create | write | Create with all editable scalar fields, tags and group memberships |
| contacts | contacts_update | write | Partial field updates; explicit null clears optional text |
| contacts | contacts_relations_replace | write | Replace typed relationships using parallel target/type arrays |
| contacts | contacts_relations_remove | write | Remove all relationship types between two contacts |
| contacts | contacts_lifecycle | write | Soft delete with current updated_at, or restore |
| contacts | contacts_group_update | write | Create/delete group; add/remove membership |
| companies | companies_search | read | Combined domain filters, lifecycle and bounded compact candidates |
| companies | companies_get | read | Full company record |
| companies | companies_relationships | read | Company Graph relationships, optionally inactive |
| companies | companies_create | write | Create organization, roles, phones, emails and optional text |
| companies | companies_update | write | Partial update; collection replacement; optional field clearing |
| companies | companies_lifecycle | write | Soft delete with current updated_at, or restore |
| companies | companies_relate | write | Typed Graph relationship to a canonical reference or node UUID |

Contacts retain positive workspace-local integer IDs and separate immutable
Graph entity identities. Companies retain canonical UUIDs. Names never select a
mutation target. Duplicate names remain separate search candidates; callers must
obtain an ID before retrieval or changes. Relationships use IDs, never names.
Contacts group names retain domain normalization and uniqueness rules.

Contacts relationship arrays are aligned by index and replace the entire set;
empty arrays clear relationships. The existing domain validates targets and
maintains bidirectionality. Companies Graph links use existing registered types
(e.g. RELATED_TO); Graph resolves and validates both endpoints. A company name
stored in a Contact stays descriptive text, not an invented foreign key.

Delete requires `expected_updated_at` from a current get. Contact deletion also
uses the domain's atomic snapshot check. Group deletion requires `confirm=true`
and uses the existing group snapshot guard. No operation permanently deletes
contacts or companies. Pending Graph synchronization is reported as
`committed_pending_sync`; do not retry a committed creation.

Search and Contacts write operations return compact records; get returns domain details. Contacts overview
list views default to 50 records. File transport, module setup, diagnostics and
skills remain CLI workflows; native data operations cover their domain records
without adding filesystem transport tools or installation authority.

No Hermes plugin, manifest generator or tool-manager code changes are required.
Registry discovery supplies these 17 tools alongside all 50 existing tools.
