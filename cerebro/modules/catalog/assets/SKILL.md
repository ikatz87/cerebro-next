---
name: cerebro-assets
description: Manage workspace-local equipment, Asset Types, and typed custom properties.
---

# Cerebro Assets

Run commands inside the target workspace or use `cerebro assets -d PATH`.
Install or upgrade with `cerebro modules install assets -d PATH --yes` after
explicit authorization. Upgrading from Assets A1 preserves existing data.
Use `cerebro assets --help` and subcommand help for option syntax.

- Define types with `cerebro assets types create NAME`. Inspect them with `types list` or `types get TYPE_UUID`.
- Define fields per type with `types fields add TYPE NAME --type DATA_TYPE [--description TEXT]`.
  `TYPE` is a UUID or an exact, case-insensitive name. Use `types fields list TYPE`
  and `types fields get TYPE NAME` to inspect definitions before writing values.
- Field names start with a lowercase ASCII letter and contain up to 64 lowercase
  ASCII letters, digits, or underscores. Built-in names such as `name`, `location`,
  and `type_id` are reserved. Duplicate names within one type are rejected.
- Set values with repeatable `--property NAME=VALUE` on `create` or `update`.
  All supplied values must validate for the entire write to succeed.
- Read `data.properties` from `get UUID`. Unset fields are absent from this object.
- Find exact values with repeatable `--property NAME=VALUE` on `find` or `list`.
  Filters combine with AND. Text matching is case sensitive. Use `--type` to
  select a definition if a name has different types. Without it, a filter
  matches the definitions that accept its value. Unknown fields and values
  invalid for every matching definition return errors.
- Clear with `update UUID --clear-property NAME`. Clearing an unset value is
  a no-op. An empty text value is a saved value. Built-in fields use `--clear`.
- `delete UUID --yes` moves the item to Trash, retaining its UUID and properties.
  Use `get UUID --include-deleted`, `list --status soft_deleted`, or `restore UUID`.

Supported types are `text` (up to 4096 Unicode characters, excluding NUL),
`integer` (signed 64-bit decimal, up to 19 digits), `boolean` (exactly
`true` or `false`), and `date` (valid calendar date in `YYYY-MM-DD`).
JSON uses numbers for integers, booleans for flags, and strings for text and dates.

After creating the Server, Router, and ESP32 types, for example:

```bash
cerebro assets types fields add Server hostname --type text
cerebro assets types fields add Server ram_gb --type integer
cerebro assets create "Raspberry Pi 5" --type Server --property hostname=micasa --property ram_gb=8

cerebro assets types fields add Router active --type boolean
cerebro assets create "Home router" --type Router --property active=true
cerebro assets find --type Router --property active=true

cerebro assets types fields add ESP32 flashed_on --type date
cerebro assets update ASSET_UUID --property flashed_on=2026-11-23
cerebro assets update ASSET_UUID --clear-property flashed_on
```

To change a type, clear all its saved custom values in a separate update first.
Definitions cannot be renamed, converted, or deleted. Assets A2 models individual
items and stores no Graph entities. Keep credentials in a dedicated secret store.
