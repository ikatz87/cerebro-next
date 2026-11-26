# Hermes acceptance checklist for Assets groups

Use the public CLI in disposable registered workspaces. Follow the artifact,
version and installation procedure in [REAL_TEST.txt](../../REAL_TEST.txt).
Have the operator prepare a populated Engine 0.4.25 workspace (Assets 1.2.1,
schema 3) for the upgrade. Record stable IDs, timestamps, Trash records, custom
values and a Graph relationship before the upgrade. Keep placeholders below
mapped to the IDs returned by the CLI. Include versions, commands, exit codes
and concise evidence when reporting PASS, FAIL or BLOCKED for each scenario.

1. **Upgrade existing Assets.** Run `cerebro modules install assets` under the integrated candidate to
   migrate the workspace in place. Compare complete
   asset records, type and field definitions, Trash and Graph data with the
   baseline. Confirm migrated assets are ungrouped and no groups were created.
2. **Create and discover groups.** Create `Dnevna soba` and `Homelab` with
   `assets groups create -n NAME`. Set a description and find it with
   `groups find --query TEXT`. Test Unicode case-folded duplicate rejection
   using `Straße` and `STRASSE`. Check retrieval and an effective rename.
3. **Create grouped and ungrouped assets.** Create one asset with
   `--type Server --group Homelab --property NAME=VALUE` using an existing
   field definition, and one without `--group`. Inspect both with `assets get`
   and confirm a missing group is rejected.
4. **Filter and resolve.** Compare `assets list --group` using a group UUID,
   exact name, case variant and unique substring. Combine with `--type` and
   test filter-only `find` and `search`. Create a second partial match and
   confirm the error includes both candidate UUIDs and names.
5. **Move and clear membership.** Use `assets update ASSET_UUID --group GROUP`.
   Compare before and after IDs, type, creation timestamp and properties, and
   inspect both group update timestamps. Repeat the assignment to check it is
   a no-op. Use `--clear-group` and find the asset via `--ungrouped`.
6. **Verify discovery views and last-N.** Check that default asset and group
   discovery rows have exactly `id` and `name`. Compare standard and full
   views with individual get. Verify `--last 2` uses newest update order,
   including when grouped. Test page boundaries and a rejected combination of
   `--last` with `--limit` or `--offset`.
7. **Check statistics.** Compare `assets groups stats` with the active group
   and asset lists. Check grouped and ungrouped totals, group counts, and type
   breakdown with `groups stats --group GROUP`.
8. **Exercise Trash and recovery.** Try deleting a group with active members
   using `-y` and confirm the identity and count in the conflict. Delete a
   member, then its empty group. Verify the deleted asset retains membership.
   Confirm asset restore reports the deleted group, check name reuse conflict
   on group restore, then rename the active group and restore the original
   group and asset by UUID.
9. **Check Graph.** Explicitly link `assets:group:GROUP_UUID` to a compatible
   Notes record using a registered relationship type. Compare node and
   relationship identities across rename, Trash and restore. Verify membership
   changes do not add Graph relationships, and run `cerebro graph check`.
10. **Verify persistence and isolation.** Uninstall and reinstall Assets in
    the first workspace. Check group records, membership, Trash, custom
    properties, edited skill and Graph identities. Use a second registered
    workspace to confirm independent group data and explicit directory
    selection. Run from an unregistered child directory to check exact-CWD
    selection.
