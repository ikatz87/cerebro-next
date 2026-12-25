"""Shared operation catalog for Forge, legacy Workflows and owner-bound record plans."""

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


def _plan(command, description, required=None, optional=None, *, write=False):
    def dispatch(client, request, decide):
        from .workflow_service import dispatch_owner
        return dispatch_owner(client, command, request, decide)

    required = {"representation_version": Parameter("integer", "Workflow JSON representation.", choices=(1,)),
                **(required or {})}
    registry.register(Operation(
        f"workflows_plan_{command}", description, "workflows", Effect.WRITE if write else Effect.READ,
        dispatch, {**required, **(optional or {})}, tuple(required), local_owner=True,
    ))


_plan_target = {"id": Parameter("string", "Qualified flow ID, e.g. flow.melt."), "revision": integer}
_plan_execution = {**_plan_target, "inputs": object_value, "request_id": Parameter("string", "Unique retry key.")}
_reference = {"reference": Parameter("string", "Exact reference returned by plan-preview or plan-run.")}
_plan("operations", "Discover authorized operation selections, ports and constraints.")
_plan("check", "Check a definition or saved id and revision without running or approving it.",
      optional={"definition": object_value, **_plan_target})
_plan("save", "Save a new immutable revision from a JSON definition. Does not approve or run it.",
      {"definition": object_value}, write=True)
_plan("list", "List visible saved record plans and their latest revisions.")
_plan("show", "Open an exact saved revision with cards, links and permitted actions.",
      _plan_target, {"layout": object_value})
_plan("approve", "Review and manually approve one saved revision and fingerprint.",
      {**_plan_target, "fingerprint": string}, write=True)
_plan("revoke", "Manually revoke approval of an exact plan revision.", _plan_target, write=True)
_plan("run", "Calculate an approved read or count plan without a destination write.", _plan_execution, write=True)
_plan("preview", "Calculate once and save a specific proposal without creating a record.", _plan_execution, write=True)
_plan("confirm", "Review a proposal reference and manually confirm its single record.create.", _reference, write=True)
_plan("outcome", "Inspect one authorized execution or original write and its Recovery status.", _reference)
