---
name: cerebro-companies
description: Find, record, update, and link workspace-local organizations in Cerebro.
---

# Companies

Use `cerebro companies -d PATH COMMAND` with the exact workspace directory.
The default is the current directory. In a new workspace, run `cerebro init` there with owner authorization.
Use `cerebro companies --help` and subcommand help for available options.

Companies stores organizations. Contacts stores people. Use Graph to record
relationships between them or with other installed entities. Organization type
describes what an organization is. Roles describe its business relationship with
the user. Both are user-defined. A company may have several roles.

## Find and record organizations

```bash
cerebro companies -d "$WORKSPACE" find --name Fenix
cerebro companies -d "$WORKSPACE" find --type Bookstore --role supplier
cerebro companies -d "$WORKSPACE" create --name Fenix --type Bookstore \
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
cerebro companies -d "$WORKSPACE" get "$COMPANY_ID"
cerebro companies -d "$WORKSPACE" update "$COMPANY_ID" --phone '+381 12 123 457'
cerebro companies -d "$WORKSPACE" update "$COMPANY_ID" --clear notes --clear emails
cerebro companies -d "$WORKSPACE" delete "$COMPANY_ID" --yes
cerebro companies -d "$WORKSPACE" list --status soft_deleted
cerebro companies -d "$WORKSPACE" get "$COMPANY_ID" --include-deleted
cerebro companies -d "$WORKSPACE" restore "$COMPANY_ID"
```

Obtain confirmation before moving a record to Trash. Restore preserves the
original UUID, creation time, details, and Graph identity. Email and website
syntax checks run offline. Treat the saved contact information and working
hours as user-supplied.

## Use Graph for relationships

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
