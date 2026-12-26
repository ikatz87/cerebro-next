# Assets CLI

Assets 1.3.0 uses SQLite schema 4 and Graph Protocol 1.0.0. Each registered
workspace stores its records in `.cerebro/assets/assets.sqlite3`. Run from the
exact workspace directory or select it with `cerebro assets -d WORKSPACE …`.
Run `cerebro assets --help` and command-specific help for discovery.

An asset is an individual physical item. Its required type describes what it is
and defines its custom fields. Its optional primary group describes where it
belongs by location or purpose. A Raspberry Pi can have type Server and belong
to Homelab. The optional asset `location` text remains independent of group
membership.

## Asset commands

| Command after `cerebro assets` | Behavior |
| --- | --- |
| `create --name NAME --type TYPE [--group GROUP]` | Create an individual item and optionally assign its group. |
| `get ASSET_UUID [--include-deleted]` | Return complete asset fields and saved custom properties. |
| `list`, `find`, `search` | Apply any combination of `--query` (or legacy `--name`), `--manufacturer`, `--model`, `--location`, `--type`, `--property`, `--status`, and one of `--group GROUP` or `--ungrouped`. All three accept paging and views. |
| `update ASSET_UUID` | Edit fields and custom properties, assign with `--group GROUP`, or remove membership with `--clear-group`. |
| `delete ASSET_UUID [-y]` | Move an asset to recoverable Trash. |
| `restore ASSET_UUID` | Restore the asset, including its historical membership when its group is active. |
| `types create NAME`, `types list`, `types get TYPE_UUID` | Define and inspect workspace-local types. |
| `types fields add TYPE NAME --type DATA_TYPE`, `types fields list TYPE`, `types fields get TYPE NAME` | Define or inspect typed custom properties. |
| `skill` | Read the workspace's editable Assets instructions as `data.markdown`. |

Type selectors use a UUID or an exact case-insensitive name. Repeat
`--property NAME=VALUE` on asset create or update to set typed values and on
list, find or search to match exact values. Clear values using
`--clear-property NAME` on update. Full views return a `properties` object with
saved values, including false, zero and empty text. Before changing type,
clear the asset's existing custom properties in a separate update. See the
[custom properties reference](../../README.md#assets-custom-properties).

The create command also supports the legacy positional name. Asset text filters match literal case-insensitive substrings. Results combine
all supplied filters with AND and apply them before pagination. Find and
search accept filters alone. Lifecycle defaults to `active`. Use
`--status soft_deleted` for Trash or `--status all` for both states. An asset is
ungrouped when its group ID is null. Use `get --include-deleted` to inspect a
historical assignment to a deleted group.

## Group commands

| Command after `cerebro assets groups` | Behavior |
| --- | --- |
| `create -n NAME [--description TEXT]` | Create one group. `--name` is the long form of `-n`. |
| `list` | Page through active groups with the selected view. |
| `get GROUP` | Return complete group metadata and its active asset count. |
| `find --query TEXT` | Search active names and descriptions by literal Unicode-aware substring, with paging and views. |
| `update GROUP [--name NAME] [--description TEXT]` | Edit a name or description. `-n` is shorthand for `--name`. Pass an empty description to clear it. |
| `delete GROUP [-y]` | Move an empty group to recoverable Trash. |
| `restore GROUP` | Restore the original group if its name is available. |
| `trash list` | Page through deleted groups with the selected view. |
| `stats [--group GROUP]` | Compute current totals or a per-type breakdown for one group. Use `--limit` and `--offset` to page through the breakdown. |

Active names are unique after Unicode canonical normalization and case
folding. Groups retain their display spelling and capitalization after
trimming outer whitespace. References resolve in this order.

1. An exact UUID.
2. An exact normalized name.
3. A unique literal substring of the normalized name, where partial matching
   is allowed.

Reads and asset assignments accept unique partial names. Use a UUID or exact
name for group update, delete and restore. On `asset_group_ambiguous`,
inspect the candidate IDs and names in the structured error and retry with
the intended UUID. Use `groups list`, `groups find` or `groups trash list` to discover
the relevant records. Names may be reused after a group goes to Trash. Use a
UUID to delete or restore a group when the same name appears in both active
groups and Trash, or multiple times in Trash. Assignments require an existing
active group.

Group pages contain group records. Retrieve their members separately with
`assets list --group GROUP`. Standard rows include the last update timestamp
and active asset count. Full rows include all group fields, including the
description and lifecycle timestamps.

Global statistics include `total_active_groups`, `total_active_assets`,
`grouped_asset_count`, and `ungrouped_asset_count`. The page's `items` report
`id`, `name`, and `active_asset_count` per group. Group-specific statistics
include `data.group` with group metadata and its active asset count. The page's
`items` report `type_id`, `type_name`, and `active_asset_count` per asset type.
Groups sort by descending modification time, then by ascending UUID.
Types sort by descending active asset count, then by name and UUID.

## Pagination and compatibility

Successful responses keep the `status`, `operation`, and `data` envelope and
return paginated records in `data.items`. Page metadata includes
`matching_count`, `returned_count`, `limit`, `offset`, `next_offset`, and
`filters`. Follow `next_offset` until it is null. Read structured errors on stderr.
Discovery defaults to 20 items. Limits are 1–100, and offsets are 0–1,000,000.
Provide `--limit N` and `--offset N` for an explicit page or `--last N` to return
the first N most recently updated records. `--last` conflicts with either
explicit pagination option. Discovery sorts by `updated_at` descending, then
by UUID ascending.

Engine 0.4.25 returned all matching asset rows in creation order with full
properties. In 0.4.26, `assets list`, `find`, and `search` default to the
`short` view, which returns only `id` and `name`. Group discovery also defaults
to `short`. The asset `standard` view adds `type_id`, `type_name`, `group_id`,
`group_name`, `manufacturer`, `model`, `location`, `updated_at`, and `deleted_at`.
Use `--view full` and subsequent pages for every authoritative field and
custom property. Full views preserve complete values. Individual asset get
continues to return the complete asset by default.

## Membership, timestamps and recovery

Membership changes preserve the asset UUID, creation timestamp, type, custom
properties and explicit Graph relationships. `--group` and `--clear-group`
conflict. Reassigning an asset to its current group has no effect.

A group's immutable creation timestamp and its last modification timestamp
are UTC. An effective rename, description change, deletion or restoration
updates the group timestamp. Creating or restoring a member, removing or
deleting a member, or moving it between groups updates the affected group
timestamps in the same transaction as the asset change. Changes to unrelated
asset fields leave the group timestamp intact.

Single-record Trash commands run directly at the local terminal and require
`--yes`/`-y` for authorized non-interactive use. Removing or replacing an
asset's group membership requires typing `yes` at the terminal. A group with active
members returns `asset_group_not_empty` with its identity and active asset count.
Move those assets or clear their assignments explicitly, then retry. Deleted
assets retain group IDs. If asset restore returns `asset_group_deleted`, use the
returned group UUID to restore the group first. If the name has been reused, rename
the active group before restoring the historical one, then restore the asset.

## Installation and Graph

Run `cerebro modules install assets -d WORKSPACE --yes` to upgrade an existing
workspace or install into a new one after authorization. Engine installation
exposes the bundled command help immediately. This targeted in-place command
then upgrades the selected workspace's Assets data and released default skill.
Use `cerebro modules list --json` and read Assets'
`integration.module_version` for the running catalog version. The install
response reports the workspace's `schema_version`. The workspace-local
`.cerebro/modules/assets/module.py` is an installation snapshot.
The running command code and version come from the selected Engine. Edited
workspace skills retain their bytes. Schema 4 adds groups
and nullable memberships in a transaction. Existing assets begin ungrouped
and retain their IDs, type, properties, timestamps and Trash state. Back up
the workspace before upgrade if you need to return to an older engine. Module
uninstall keeps data and editable instructions for reinstallation.

Assets registers `assets:asset:ASSET_UUID` and `assets:group:GROUP_UUID`.
Resolve them with `cerebro graph nodes resolve REFERENCE` and create explicit
relationships with compatible entities from the same workspace. SQLite owns
membership. Renames, Trash, restoration and reinstall preserve Graph
identities and relationships. The established Graph delivery outbox tracks
pending writes. If you receive `graph_sync_pending`, use the returned committed
ID and run `cerebro graph sync` in the same workspace before retrying Graph
operations.
