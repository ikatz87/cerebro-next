---
name: cerebro-assets
description: Manage workspace-local equipment and personal belongings.
---

# Cerebro Assets

Use `cerebro assets -d PATH --help` to select a workspace and discover commands.
Install with `cerebro modules install assets -d PATH --yes` after explicit authorization.

- Create user-defined types: `cerebro assets types create "Server"`
- Inspect types: `cerebro assets types list` or `types get TYPE_UUID`
- Record one item: `cerebro assets create "Raspberry Pi 5" --type Server --location Office`
- Search using `find --name`, `--type`, `--manufacturer`, `--model`, or `--location`.
- Change supplied fields with `update UUID --location Shelf`; use `--clear FIELD` to clear optional values.
- `delete UUID --yes` moves an item to recoverable Trash; `restore UUID` restores its stable identity.
- `list --status soft_deleted` inspects Trash; `--status all` includes both active and deleted records.

Each record represents one physical item. A1 does not implement quantities, custom properties, or Graph integration.
