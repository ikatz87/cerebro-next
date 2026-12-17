"""Validate and execute pinned, linear Forge plans over named ports."""

from uuid import uuid4

from cerebro.module_sdk import ModuleError
from cerebro.mutation import protect
from cerebro.modules.forge import service as forge
from cerebro.modules.forge.executor import default_executor
from cerebro.modules.forge.storage import transaction
from cerebro.modules.forge.values import load_inputs, ports, reject

MODULE = "workflows"


@protect
def create_trigger(root, *, name, fields, revise=""):
    with transaction(root, MODULE, write=True) as (db, _):
        previous = forge.lookup(db, "trigger", revise) if revise else None
        trigger = {"format": 1, "id": previous["id"] if previous else str(uuid4()),
                   "name": forge.named(name), "version": previous["version"] + 1 if previous else 1,
                   "component": "Cerebro Trigger", "fields": ports(fields, trigger=True)}
        return forge.insert(db, "trigger", trigger)


def trigger(root, *, target, version=None):
    with transaction(root, MODULE) as (db, _):
        return forge.lookup(db, "trigger", target, version)


def list_triggers(root, *, query=""):
    with transaction(root, MODULE) as (db, _):
        return forge.list_definitions(db, "trigger", query)


@protect
def trigger_run(root, *, target, inputs, version=None, request_key=""):
    with transaction(root, MODULE, write=True) as (db, _):
        definition = forge.lookup(db, "trigger", target, version)
        inspect = default_executor().inspect_image
        values = load_inputs(definition["fields"], inputs, owner=definition["name"], inspect=inspect)
        record, new = forge.reserve(db, definition, request_key, values, [], mode="trigger")
    if not new:
        return record
    try:
        return forge.finish(root, MODULE, record, "success", result=values, schema=definition["fields"],
                            inspect=inspect)
    except ModuleError as exc:
        return forge.finish(root, MODULE, record, "failed", error=forge.execution_error(exc))


def map_ports(sources, destinations, mapping, owner):
    if not isinstance(mapping, dict):
        reject(f"{owner}: supply a mapping of destination ports to source ports.", "invalid_link")
    for destination, source in mapping.items():
        if (destination not in destinations or not isinstance(source, str) or source not in sources
                or sources[source]["type"] != destinations[destination]["type"]):
            reject(f"{owner}: invalid or mistyped link for {destination}.", "invalid_link")
    for name, port in destinations.items():
        if port["required"] and name not in mapping:
            reject(f"{owner}: missing link for required input {name}.", "invalid_link")


def create_plan(root, trigger_def, steps, *, pinned):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 16:
        reject("A flow must have one to sixteen sequential steps.")
    previous = trigger_def["fields"]
    plan = []
    with transaction(root, forge.FORGE) as (tools, _):
        for step in steps:
            keys = {"target", "version", "links", "fingerprint", "operation"} if pinned else {
                "target", "version", "links", "operation"}
            if (not isinstance(step, dict) or not set(step) <= keys or not {"target", "links"} <= step.keys()
                    or not isinstance(step["target"], str) or step.get("operation", "run") != "run"
                    or ("version" in step and (type(step["version"]) is not int or step["version"] < 1))):
                reject("Each step needs a tool, optional version, run operation and links.", "invalid_step")
            tool = forge.lookup(tools, "tool", step["target"], step.get("version"))
            runner = forge.check_tool(tools, tool)
            if pinned and step.get("fingerprint") != tool["fingerprint"]:
                reject("Pinned tool fingerprint changed.", "definition_changed")
            runner.validate(tool["executor"], tool["source"])
            operation = tool["operations"][0]
            map_ports(previous, operation["inputs"], step["links"], tool["name"])
            previous = operation["outputs"]
            plan.append((tool, runner, step["links"]))
    return plan


@protect
def save(root, *, name, trigger_target, steps, trigger_version=None, revise=""):
    with transaction(root, MODULE, write=True) as (db, _):
        definition = forge.lookup(db, "trigger", trigger_target, trigger_version)
        plan = create_plan(root, definition, steps, pinned=False)
        previous = forge.lookup(db, "workflow", revise) if revise else None
        workflow = {"format": 1, "id": previous["id"] if previous else str(uuid4()),
                    "name": forge.named(name), "version": previous["version"] + 1 if previous else 1,
                    "trigger": {"id": definition["id"], "version": definition["version"],
                                "fingerprint": forge.digest(definition)},
                    "steps": [{"target": tool["id"], "version": tool["version"],
                               "fingerprint": tool["fingerprint"], "operation": "run", "links": links}
                              for tool, _, links in plan], "result": "last_step"}
        return forge.insert(db, "workflow", {**workflow, "fingerprint": forge.digest(workflow)})


def list_workflows(root, *, query=""):
    with transaction(root, MODULE) as (db, _):
        return forge.list_definitions(db, "workflow", query)


def details(root, *, target, version=None):
    with transaction(root, MODULE) as (db, _):
        return forge.lookup(db, "workflow", target, version)


def read_workflow(root, workflow_id):
    return details(root, target=workflow_id)


def read_trigger(root, trigger_id):
    return trigger(root, target=trigger_id)


def search_records(root, query, limit, *, kind):
    with transaction(root, MODULE) as (db, _):
        records = forge.list_definitions(db, kind, query, limit=limit)
        return [{"id": row["id"], "title": row["name"], "preview": f"Version {row['version']}"}
                for row in records]


def prepared(root, db, workflow):
    forge.validate_fingerprint(workflow)
    ref = workflow["trigger"]
    definition = forge.lookup(db, "trigger", ref["id"], ref["version"])
    if forge.digest(definition) != ref["fingerprint"]:
        reject("Pinned trigger fingerprint changed.", "definition_changed")
    return definition, create_plan(root, definition, workflow["steps"], pinned=True)


def validate(root, *, target, version=None):
    with transaction(root, MODULE) as (db, _):
        workflow = forge.lookup(db, "workflow", target, version)
        prepared(root, db, workflow)
        return {"valid": True, "id": workflow["id"], "version": workflow["version"]}


def linked(values, links):
    return {destination: values[source] for destination, source in links.items() if source in values}


@protect
def run(root, *, target, inputs, version=None, request_key=""):
    with transaction(root, MODULE, write=True) as (db, _):
        workflow = forge.lookup(db, "workflow", target, version)
        definition, plan = prepared(root, db, workflow)
        values = load_inputs(definition["fields"], inputs, owner=definition["name"],
                             inspect=plan[0][1].inspect_image)
        first, _, first_links = plan[0]
        first_values = linked(values, first_links)
        for port, schema in first["operations"][0]["inputs"].items():
            if schema["required"] and port not in first_values:
                reject(f"{first['name']}: missing required input {port}.", "missing_required_input")
        steps = [{"status": "pending", "tool": forge.tool_ref(tool)} for tool, _, _ in plan]
        record, new = forge.reserve(db, workflow, request_key, values, steps, mode="run")
    if not new:
        return record
    for index, (tool, runner, links) in enumerate(plan):
        step = record["steps"][index]
        step.update(status="running", started_at=forge.now())
        with transaction(root, MODULE, write=True) as (db, _):
            forge.update(db, record)
        try:
            values = forge.tool_result(tool, runner, linked(values, links))
            step.update(status="success", finished_at=forge.now())
            if index == len(plan) - 1:
                return forge.finish(root, MODULE, record, "success", result=values,
                                    schema=tool["operations"][0]["outputs"], inspect=runner.inspect_image)
        except (ModuleError, KeyboardInterrupt) as exc:
            status = "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed"
            step.update(status=status, finished_at=forge.now())
            for remaining in record["steps"][index + 1:]:
                remaining["status"] = "skipped"
            error = ({"code": "interrupted", "message": "Execution interrupted."} if isinstance(exc, KeyboardInterrupt)
                     else forge.execution_error(exc))
            return forge.finish(root, MODULE, record, status, error={**error, "step": index + 1})


def execution(root, *, run_id):
    return forge.execution(root, module=MODULE, run_id=run_id)


def download(root, *, reference, destination):
    return forge.download(root, module=MODULE, reference=reference, destination=destination)
