"""Presentation-independent JSON representation v1 for the local Workflow operations."""

from cerebro.application.definitions.record_storage import reject
from cerebro.application.definitions.workflow_plan import _port_schema
from cerebro.application.definitions.types import ports_from_schema


def layout(value, steps):
    """Optional client view only. Never accept port values, HTML or executable properties."""
    if (type(value) is not dict or not value.keys() <= {"positions", "zoom", "appearance"}
            or value.get("appearance", "light") not in ("light", "dark")
            or type(value.get("zoom", 1)) not in (int, float) or not 0.1 <= value.get("zoom", 1) <= 10
            or type(value.get("positions", {})) is not dict):
        reject("invalid_arguments")
    for name, point in value.get("positions", {}).items():
        if (name not in steps or type(point) is not dict or set(point) != {"x", "y"}
                or any(type(v) not in (int, float) or abs(v) > 1_000_000 for v in point.values())):
            reject("invalid_arguments")
    return value


def describe(compiled, *, saved, active, approved, appearance=None):
    plan = compiled.plan
    selections = {item["id"]: item for item in compiled.definition["steps"]}
    cards = []
    for card in plan["cards"]:
        step = card["step"]
        selection = selections[step]
        constraints = {}
        if card["kind"] == "record.read":
            constraints["ref"] = {"module_id": card["module"]["id"]}
        if card["kind"] == "record.list":
            constraints = {"limit": {"minimum": 1, "maximum": 100}, "offset": {"const": 0}}
        cards.append({
            "step": step, "name": card["node"]["name"], "operation": selection["operation"],
            "operation_version": selection["version"], "inputs": card["inputs"], "outputs": card["outputs"],
            "constraints": constraints, "parameters": card["parameters"], "effect": card["effect"],
            **{key: card[key] for key in ("module", "tool", "proposal_only") if key in card},
        })
    blockers = []
    actions = []
    if not saved:
        blockers.append({"code": "unsaved"})
        actions.append("plan-save")
    elif not active:
        blockers.append({"code": "superseded"})
    else:
        actions.append("plan-check")
        if not approved:
            blockers.append({"code": "approval_required"})
            actions.append("plan-approve")
        else:
            actions.extend(["plan-revoke", "plan-preview" if compiled.write else "plan-run"])
    trigger = plan["trigger"]
    return {
        "id": plan["id"], "name": plan["name"], "revision": plan["revision"],
        "description": plan.get("description", ""), "fingerprint": compiled.saved["fingerprint"],
        "definition": compiled.definition, "saved": saved, "active": active, "approved": approved,
        "trigger": {"kind": trigger["kind"], "fields": _port_schema(ports_from_schema(trigger["fields"])),
                    "record_inputs": trigger["record_inputs"]},
        "cards": cards, "links": plan["links"], "outputs": plan["outputs"],
        "structurally_valid": True, "blockers": blockers, "actions": actions,
        "layout": layout(appearance or {}, {"trigger", *selections}),
        "execution": None,
        "history": "by_reference_only" if approved and compiled.can_inspect_history() else "unavailable",
    }


def result(compiled, body, effect=None):
    """Only return observed states. Never fill in historical intermediate values."""
    proposal = compiled.write
    reference = body["reference"]
    status = ("confirmed" if "decision" in body else "preview") if proposal else "ok"
    if effect:
        status = effect["status"]
    written = status in ("ok", "protection_pending") and proposal
    steps = []
    for card in compiled.plan["cards"]:
        state = "ok"
        if card["kind"] == "record.create":
            state = "written" if written else status
        steps.append({"step": card["step"], "status": state, "intermediate_output": "unavailable"})
    data = {
        "id": compiled.identity, "revision": compiled.revision, "execution_id": body["execution_id"],
        "reference": reference, "status": status, "steps": steps,
        "actions": ["plan-outcome"] if compiled.can_inspect_history() else [],
        "written": written, "protected": bool(effect and effect.get("protected")),
    }
    if not proposal:
        data["result"] = body["result"]
        return data
    data["effect"] = {"operation": "record.create", "module": body["module_id"],
                      "revision": body["revision"], "fields": body["fields"]}
    # A named result is recoverable only if its exact port fed a saved field.
    destination = compiled.plan["cards"][-1]["step"]
    values = {(edge["from"]["source"], edge["from"]["port"]): body["fields"][edge["to"]["port"]]
              for edge in compiled.plan["links"]
              if edge["to"]["step"] == destination and edge["to"]["port"] in body["fields"]}
    data["result"] = {}
    data["unavailable_outputs"] = []
    for name, output in compiled.plan["outputs"].items():
        endpoint = output["source"], output["port"]
        if endpoint in values:
            data["result"][name] = values[endpoint]
        else:
            data["unavailable_outputs"].append(name)
    if written:
        from cerebro.application.definitions.record_graph import record_references
        data.update(record=record_references(effect)["record"], generation_id=effect["generation_id"])
        if not data["protected"]:
            data["actions"].append("plan-confirm")
    else:
        data["actions"].append("plan-confirm")
    return data
