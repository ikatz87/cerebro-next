"""Validate and execute pinned, linear Forge plans over named ports."""

import json
from uuid import uuid4

from cerebro.core.access import require_local_owner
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
    if not isinstance(run_id, str) or run_id.startswith(RUN_PREFIX):
        reject("Execution was not found in this workspace.", "execution_not_found")
    return forge.execution(root, module=MODULE, run_id=run_id)


def download(root, *, reference, destination):
    return forge.download(root, module=MODULE, reference=reference, destination=destination)


# The legacy "workflow" and "trigger" kinds use UUIDs and Forge step bodies.
# Plan IDs are qualified names. Never resolve one through legacy name lookup.
PLAN_KIND = "record_plan_v1"
RUN_PREFIX = "plan:"


def saved_plan(root, identity, revision=None):
    require_local_owner()
    with transaction(root, MODULE) as (db, _):
        row = db.execute(
            "SELECT version,body FROM definitions WHERE kind=? AND id=? AND (? IS NULL OR version=?) "
            "ORDER BY version DESC LIMIT 1", (PLAN_KIND, identity, revision, revision),
        ).fetchone()
        if row is None:
            reject("Plan unavailable.", "operation_unavailable")
        plan = json.loads(row["body"])
        forge.validate_fingerprint(plan)
        if (plan["format"] != PLAN_KIND or plan["id"] != identity or plan["version"] != row["version"]
                or type(plan["version"]) is not int):
            reject("Plan unavailable.", "operation_unavailable")
        return plan, forge.approved(db, plan)


def plan_ids(root):
    require_local_owner()
    with transaction(root, MODULE) as (db, _):
        return [item["id"] for item in forge.list_definitions(db, PLAN_KIND)]


@protect
def store_plan(root, plan):
    require_local_owner()
    with transaction(root, MODULE, write=True) as (db, _):
        latest = db.execute("SELECT max(version) FROM definitions WHERE id=?", (plan["id"],)).fetchone()[0]
        if (latest or 0) + 1 != plan["version"]:
            reject("Refresh the saved revision.", "revision_conflict")
        db.execute("DELETE FROM approvals WHERE id=?", (plan["id"],))
        forge.insert(db, PLAN_KIND, plan)


@protect
def decide_plan(root, plan, *, grant):
    require_local_owner()
    with transaction(root, MODULE, write=True) as (db, _):
        current = forge.lookup(db, PLAN_KIND, plan["id"])
        if current != plan or current["format"] != PLAN_KIND:
            reject("Refresh the saved revision.", "revision_conflict")
        db.execute("DELETE FROM approvals WHERE id=?", (plan["id"],))
        if grant:
            db.execute("INSERT INTO approvals VALUES (?, ?, ?)",
                       (plan["id"], plan["version"], plan["fingerprint"]))


def plan_run(root, *, reference=None, request_id=None):
    require_local_owner()
    with transaction(root, MODULE) as (db, _):
        if reference is not None:
            rows = db.execute("SELECT * FROM runs WHERE id=?", (RUN_PREFIX + reference,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM runs WHERE id GLOB 'plan:*' AND json_extract(body,'$.request_id')=?",
                              (request_id,)).fetchall()
        if not rows:
            return None
        row, = rows
        body = json.loads(row["body"])
        if (body["format"] != PLAN_KIND or row["id"] != RUN_PREFIX + body["reference"]
                or row["request_key"] is not None or forge.digest(body) != row["fingerprint"]):
            reject("Execution unavailable.", "operation_unavailable")
        return body


@protect
def persist_run(root, body, *, decision=False):
    """Pin the exact ordinary Recovery operation before committing its one row."""
    from cerebro.mutation import before_change, current_scope
    from cerebro.modules.forge.storage import json_text

    require_local_owner()
    before_change()
    scope = current_scope()
    if not scope.shared or scope.pending is None:
        reject("Shared Recovery required.", "operation_unavailable")
    item = {**body, "decision" if decision else "publication": scope.pending.operation_id}
    key = RUN_PREFIX + item["reference"]
    with transaction(root, MODULE, write=True) as (db, _):
        if decision:
            changed = db.execute("UPDATE runs SET fingerprint=?,body=? WHERE id=? AND fingerprint=? AND body=?",
                                 (forge.digest(item), json_text(item), key, forge.digest(body), json_text(body)))
            if changed.rowcount != 1:
                reject("Proposal changed.", "operation_unavailable")
        else:
            db.execute("INSERT INTO runs VALUES (?, NULL, ?, ?)", (key, forge.digest(item), json_text(item)))
    return item
