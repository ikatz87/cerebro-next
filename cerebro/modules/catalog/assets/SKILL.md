---
name: cerebro-assets
description: Manage workspace-local physical assets, asset groups, types, and typed custom properties.
---

# Cerebro Assets

Run commands inside the target workspace or use `cerebro assets -d PATH`.
Run `cerebro init` in that directory with owner authorization. Upgrading to schema 4 preserves existing assets and
Graph identities. Existing assets start ungrouped. In `cerebro modules list -d PATH --json`, the `assets`
entry gives the running module version in `integration.module_version` and
the selected workspace's installation state in `status`.
For a known item use `assets get ASSET_UUID` directly. Otherwise match the
physical item, using its serial number when known. A shared model alone is
ambiguous. Creation needs a name and an existing type. Group and properties
are optional. Verify the type, group and each supplied property on the exact ID.

## Organize physical items

A type describes what an item is. A group describes where it belongs by
room, location or purpose. A Raspberry Pi can have type Server and group
Homelab. An asset can belong to one primary group or be ungrouped.

1. Discover groups with `cerebro assets groups list` or
   `cerebro assets groups find --query TEXT`. Use a matching group when it
   already exists. Create an authorized new group with
   `cerebro assets groups create -n "Dnevna soba" [--description TEXT]`.
2. Resolve the target using its UUID, exact Unicode case-insensitive name,
   or unique substring of its name. If the reference is ambiguous, inspect
   the returned candidate IDs and names and retry with the intended UUID.
3. Locate an existing asset using `cerebro assets find --name TEXT`. Create a
   new record only for a new physical item, for example
   `cerebro assets create "Raspberry Pi 5" --type Server --group Homelab`.
4. Assign or move an existing item with
   `cerebro assets update ASSET_UUID --group "Dnevna soba"`. The same item
   retains its ID and properties. Remove its membership with `--clear-group`.
5. Retrieve room members with `cerebro assets list --group "Dnevna soba"`.
   Combine with `--type TYPE` and follow `data.next_offset` until null if you
   need every match. Use `cerebro assets list --ungrouped` for unassigned items.
6. Asset list, find, and search return IDs and names by default. Use
   `--view standard` for type, group and other metadata, `--view full`
   for complete page records, or `cerebro assets get ASSET_UUID` for all
   fields and custom properties on one item. Use `--last N` for the most
   recently updated matches, separately from `--limit` and `--offset`.

Group statistics are available with `cerebro assets groups stats` or
`groups stats --group GROUP` for a per-type breakdown. Group update, delete
and restore require UUIDs or exact names. Use `groups delete GROUP -y` when
authorized and after moving or unassigning all active members. Use
`groups trash list` to find deleted groups. If restoring an asset reports a
deleted group, restore that group by its UUID first. If the name was reused,
rename the currently active group to free the name.

## Types and properties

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
- Find exact values with repeatable `--property NAME=VALUE` on `find`, `search` or `list`.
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

Changing type can require clearing saved custom values in a separate update.
Stop for explicit approval of that loss first.
Definitions cannot be renamed, converted, or deleted. Keep credentials in a
dedicated secret store.

## Graph

Use `assets:asset:ASSET_UUID` and `assets:group:GROUP_UUID` as Graph references.
Use `graph nodes resolve` to retrieve the Graph node UID and lifecycle metadata.
For assets, follow its `retrieval.arguments` to read the current asset using
`cerebro assets get UUID`. Use `assets search --query TEXT` to search asset
names with or without Serbian Latin diacritics or to match a complete,
case-sensitive serial number. Use `--name` for a name-only filter and
`assets create --name NAME --type TYPE` to record an item.
Use Assets commands to read records and manage group membership. Create Graph
relationships only when requested, for example to link a group to a relevant
Notes record.

```bash
cerebro graph nodes list --module assets --entity-type asset
cerebro graph nodes resolve assets:asset:PI_UUID
cerebro graph nodes resolve assets:group:GROUP_UUID
cerebro graph relate create --from assets:group:GROUP_UUID --to notes:note:NOTE_UUID --type RELATED_TO
cerebro graph relate create --from assets:asset:PI_UUID --to assets:asset:ROUTER_UUID --type DEPENDS_ON
cerebro graph relate create --from assets:asset:PI_UUID --to learning:concept:DOCKER_UUID --type RELATED_TO
cerebro graph relations list --node assets:asset:PI_UUID
```

Use `graph types list` to discover registered types and `graph types get NAME`
to read a definition. If a new type is needed and authorized, explicitly run
`graph types create NAME --description "Meaning from source to target."` in
the same workspace. Custom types are directed by default. Graph relationships and
node UIDs survive Assets updates, Trash, restore, and module reinstall. Trash
or uninstall hides affected links from normal results. Use
`--include-inactive` for history, with the Graph node UID when the owning
module is unavailable. Restore makes retained links usable when both
endpoints and the relationship are active.

If an Assets write reports `graph_sync_pending`, the write committed.
Use its returned ID and run `cerebro graph sync` in the same workspace before
retrying Graph operations.
