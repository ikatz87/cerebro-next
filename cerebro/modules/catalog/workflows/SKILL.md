# Workflows

Use `cerebro workflows --help` and `cerebro capabilities --module workflows`.
Save a trigger with `name` and `fields`. Each field has a `type` and
an optional `label`; values are supplied only at run time. Save the flow
with `name`, `trigger_target` and `steps`. Each step has a Forge
`target`, optional `version` and a `links` object mapping the step's
input names to output names of the immediately preceding component.
