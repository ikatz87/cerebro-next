---
name: cerebro-companies
description: Find, record, update, and link workspace-local organizations in Cerebro.
---

# Organizations

Use `cerebro organizations -d PATH COMMAND` with the exact workspace directory.
The default is the current directory. In a new workspace, run `cerebro init` there with owner authorization.
Creation requires a name. Type, roles and channels are optional. Read a known
UUID directly. Resolve namesakes before writing and verify the selected
organization's own fields with `organizations get COMPANY_ID`.

Organizations uses the existing Companies database. Contacts stores people. Use Graph to record
relationships between them or with other installed entities. Organization type
describes what an organization is. Roles describe its business relationship with
the user. Types such as business, institution and association coexist with existing user-defined types. A company may have several roles.

## Find and record organizations

```bash
cerebro organizations -d "$WORKSPACE" find --name Fenix
cerebro organizations -d "$WORKSPACE" find --type Bookstore --role supplier
cerebro organizations -d "$WORKSPACE" create --name Fenix --type Bookstore \
  --role supplier --role customer --phone 012-123-456 --phone '+381 12 123 457' \
  --email orders@example.com --email info@example.com --website https://example.com \
  --address 'Požarevac, Serbia' --working-hours 'Mon-Fri 08:00-19:00'
```

Select by the returned `data.id` UUID. Identical names can have different
UUIDs. List and find return `data.items` in newest-first order. Filters combine
with AND. Name, type, phone, email, website, and address match substrings.
Repeat `--role` to require multiple exact roles. Text matching ignores case.

## Update and restore

Use the UUID from create or find for the following commands. An update leaves
omitted fields as recorded. Repeat `--role`, `--phone` or `--email` to supply
the full replacement collection. Omitted collections are preserved. To
remove one value, supply the values to keep. Embedded company details do not
create Contacts links. Use `--clear FIELD` to clear any optional field. Use JSON field names
such as `organization_type`, `working_hours`, `roles`, `phones`, or `emails`.
Setting and clearing the same field in one update is an error. All changes
commit together.

```bash
cerebro organizations -d "$WORKSPACE" get "$COMPANY_ID"
cerebro organizations -d "$WORKSPACE" update "$COMPANY_ID" --phone '+381 12 123 457'
cerebro organizations -d "$WORKSPACE" update "$COMPANY_ID" --clear notes --clear emails
cerebro organizations -d "$WORKSPACE" delete "$COMPANY_ID" --yes
cerebro organizations -d "$WORKSPACE" list --status soft_deleted
cerebro organizations -d "$WORKSPACE" get "$COMPANY_ID" --include-deleted
cerebro organizations -d "$WORKSPACE" restore "$COMPANY_ID"
```

Obtain confirmation before moving a record to Trash. Restore preserves the
original UUID, creation time, details, and Graph identity. Email and website
syntax checks run offline. Treat the saved contact information and working
hours as user-supplied.

## Use Graph for relationships

The shared search and Graph node filters accept `--module organizations` and
`--entity-type organization`. Use the returned stable Companies reference.
Resolve the company with `graph nodes resolve companies:company:UUID` in the
same workspace. Use existing Contact and Link IDs. Check
`graph types get RECOMMENDED` for the intended type, and register it explicitly
if missing and authorized. Registered meaning and direction apply.

```bash
cerebro graph -d "$WORKSPACE" types create RECOMMENDED \
  --description 'The source person recommended the target organization.'
cerebro graph -d "$WORKSPACE" nodes resolve "companies:company:$COMPANY_ID"
cerebro graph -d "$WORKSPACE" relate create --from "contacts:contact:$CONTACT_ID" \
  --to "companies:company:$COMPANY_ID" --type RECOMMENDED
cerebro graph -d "$WORKSPACE" relate create --from "companies:company:$COMPANY_ID" \
  --to "links:link:$LINK_ID" --type RELATED_TO
cerebro graph -d "$WORKSPACE" relations list --node "companies:company:$COMPANY_ID"
```

A `graph_sync_pending` error with `committed: true` and `id` means the Company
write has already committed. Run `cerebro graph -d "$WORKSPACE" sync` and use the
reported UUID to read the record or resolve the node. Repeating sync is safe.
Graph relationships become usable again after restore when both endpoints and
the relationship are active.

## Branches, employment and channels

Discover registered types for the selected organization with `link-types COMPANY_ID`.
`EMPLOYS` points from an organization to a Contact. Use `employ COMPANY_ID contacts:contact:ID`
for an explicitly selected person. Read `employments COMPANY_ID` to obtain the relationship UID.
Verify with `link-get COMPANY_ID EDGE_UID EMPLOYS` and compare both endpoints.
End an old employment only when that separate change is requested and approved.
Other employment and personal Contact details remain independent.

`HAS_BRANCH_AT` points from an organization to a Place. First select or create the
Place by UUID through `cerebro places` if authorized. Verify the pair and local
details using `branch-get COMPANY_ID EDGE_UID`. Branch identity is unique to the exact organization
and Place pair. Two organizations can use the same Place, and multiple Places can share
an address. Online organizations and independent Places need no link.

```sh
cerebro organizations -d "$WORKSPACE" branch-link "$COMPANY_ID" "$PLACE_ID"
cerebro organizations -d "$WORKSPACE" branches "$COMPANY_ID" --city Požarevac
cerebro organizations -d "$WORKSPACE" branch-update "$COMPANY_ID" "$EDGE_UID" --label Downtown
cerebro organizations -d "$WORKSPACE" channel "$COMPANY_ID" --relationship-uid "$EDGE_UID"   --kind email --purpose complaint --value local@example.org
cerebro organizations -d "$WORKSPACE" complaint-contact "$COMPANY_ID" --relationship-uid "$EDGE_UID"
cerebro organizations -d "$WORKSPACE" link-lifecycle "$COMPANY_ID" "$EDGE_UID" HAS_BRANCH_AT end --yes
cerebro organizations -d "$WORKSPACE" link-lifecycle "$COMPANY_ID" "$EDGE_UID" HAS_BRANCH_AT restore
```

For an address request, return all matching branches. For a complaint, ask the user to
choose among all matching branches even when only one has an email. Report an absent
local complaint channel explicitly. Show confirmed central channels separately.
These operations only retrieve recipients. To record a central channel, omit
`--relationship-uid` from `channel`; use `central-channels COMPANY_ID` to read it.

Legacy address, working hours, phones and emails keep their original meaning. With
owner confirmation, `branch-link --expected-legacy-address TEXT` checks the current
legacy and Place addresses before reserving a branch. `channel --confirm-legacy` checks one exact current legacy value.
`confirm-legacy COMPANY_ID EDGE_UID FIELD EXPECTED_VALUE` checks the existing Place
address or copies unchanged legacy working hours to the selected branch. An address
mismatch or conflicting local hours requires a new decision. Repeat the same confirmed
input after inspecting state. Free-text addresses and matching names never create Places.

A pending branch reserves its final relationship UID. Inspect the reported pair and
resume with the same `branch-link` command. If Recovery reports a pending protected
mutation, re-establish protection first. Restore a completed link with its original UID.
