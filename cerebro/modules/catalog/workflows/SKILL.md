# Workflows

Use `cerebro capabilities --module workflows --schema --json` for unfamiliar
request schemas. Pass a JSON object via `--request` or `--request @file.json`.
Use `trigger-list` or `list` with optional `query` for discovery. Read a
known `target` with `trigger-show` or `show` and select the intended version.
Save a trigger with `name` and `fields`. Each field has a `type` and
an optional `label`; values are supplied only at run time. Save the flow
with `name`, `trigger_target` and `steps`. Each step has a Forge
`target`, optional `version` and a `links` object mapping the step's
input names to output names of the immediately preceding component.
Read back the saved versions and compare every port and link. Missing or
unapproved tools block execution. Check a run with `execution` and `run_id`.

Record plans use the separate `plan-*` operations. Include
`"representation_version": 1`. Use `plan-show` with exact `id` and `revision`
to check a saved plan. Saving, approving, previewing and confirming a proposed
write are separate decisions. Check `plan-outcome` with the original
`reference` and verify any resulting record in its owner before considering a retry.
