"""CLI-only operations for Forge and Workflows."""

from cerebro.modules.forge import service as forge
from cerebro.modules.workflows import service as workflows
from .operations import Effect, Operation, OperationRegistry, Parameter

registry = OperationRegistry()
string = Parameter("string", "Text input.")
integer = Parameter("integer", "Positive definition version.", minimum=1)
object_value = Parameter("object", "Named JSON object.", additional_properties=True)
steps = Parameter("array", "Sequential, pinned Forge steps.", items=object_value, max_items=16)


def register(group, command, description, handler, required=None, optional=None, *, write=False, uses_forge=False):
    required = required or {}
    registry.register(Operation(
        f"{group}_{command.replace('-', '_')}", description, group,
        Effect.WRITE if write else Effect.READ, handler, {**required, **(optional or {})}, tuple(required),
        required_modules=frozenset({"forge"}) if uses_forge else frozenset(),
    ))


target = {"target": string}
version = {"version": integer}
query = {"query": string}
run_inputs = {**target, "inputs": object_value}
run_options = {**version, "request_key": string}
revision = {"revise": string}
execution = {"run_id": string}
download = {"reference": object_value, "destination": string}
register("forge", "create", "Create a draft from script source, or revise an existing tool.", forge.create,
         {"name": string, "description": string, "source": string, "inputs": object_value, "outputs": object_value},
         {**revision, "executor": object_value}, write=True)
register("forge", "validate", "Check the source and executor of a tool version.", forge.validate, target, version)
register("forge", "probe", "Run a draft against an explicit expected result.", forge.run,
         {**run_inputs, "expected": object_value}, run_options, write=True)
register("forge", "approve", "Approve a specific version and fingerprint at the owner's terminal.", forge.approve,
         {**target, **version, "fingerprint": string}, write=True)
register("forge", "list", "List tools or search their names and descriptions.", forge.list_tools, optional=query)
register("forge", "show", "Show source, ports and approval for a version.", forge.details, target, version)
register("forge", "tool-help", "Show a named tool's input and output contract.", forge.details, target, version)
register("forge", "versions", "List immutable versions and their approval fingerprints.", forge.versions, target)
register("forge", "run", "Execute an approved tool version.", forge.run, run_inputs, run_options, write=True)
register("forge", "execution", "Inspect an execution by ID.", forge.execution, execution)
register("forge", "download", "Export an execution artifact to a new file.", forge.download, download)

register("workflows", "trigger-create", "Save a reusable manual Trigger configuration.", workflows.create_trigger,
         {"name": string, "fields": object_value}, revision, write=True)
register("workflows", "trigger-show", "Show the ports of a manual Trigger.", workflows.trigger, target, version)
register("workflows", "trigger-list", "List saved manual Trigger configurations.", workflows.list_triggers, optional=query)
register("workflows", "trigger-run", "Emit only the values present in a manual Trigger run.",
         workflows.trigger_run, run_inputs, run_options, write=True)
register("workflows", "save", "Save a linear flow with exact tool versions and named links.", workflows.save,
         {"name": string, "trigger_target": string, "steps": steps}, {"trigger_version": integer, **revision},
         write=True, uses_forge=True)
register("workflows", "validate", "Check all links and pinned tool versions.", workflows.validate, target, version, uses_forge=True)
register("workflows", "list", "List saved workflows.", workflows.list_workflows, optional=query)
register("workflows", "show", "Show the saved execution plan.", workflows.details, target, version)
register("workflows", "run", "Run one saved workflow from manual inputs.", workflows.run,
         run_inputs, run_options, write=True, uses_forge=True)
register("workflows", "execution", "Inspect a workflow execution by ID.", workflows.execution, execution)
register("workflows", "download", "Export a workflow artifact to a new file.", workflows.download, download)
