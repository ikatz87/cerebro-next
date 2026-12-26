"""Terminal adapter for local-owner Workflow operations."""

import json
from pathlib import Path
import sys

from cerebro.application.workflow_service import LocalWorkflows
from .cli_common import module_error, module_result, workspace_selectors
from .cli_decisions import TerminalRequired, changed, decide
from .profiles import ProfileError


_READ_ONLY = {"record.list", "record.read", "count"}


def _plan_effect(view):
    """Only compiled, supported version-1 cards can establish a manual calculation."""
    cards = view["cards"]
    if not (view["saved"] and view["active"] and view["structurally_valid"]
            and view["trigger"]["kind"] == "manual" and cards):
        changed()
    steps = []
    for card in cards:
        op = card["operation"]
        if card["operation_version"] != 1:
            changed()
        if op in ("record.list", "record.read") and card["effect"] == "read" and "tool" not in card:
            steps.append(f"read {card['module']['id']}")
        elif op == "count" and card["effect"] is None and "tool" not in card:
            steps.append("count")
        elif op == "forge.run" and card["effect"] == "write":
            tool = card["tool"]
            steps.append(f"run Forge code {tool['id']} v{tool['version']}")
        elif op == "record.create" and card["effect"] == "write" and card.get("proposal_only") is True:
            steps.append(f"propose a write to {card['module']['id']} (separate confirmation)")
        else:
            changed()
    if all(card["operation"] in _READ_ONLY for card in cards):
        if [card["operation"] for card in cards] != ["record.list", "count"]:
            changed()
        return None
    return ", ".join(steps)


def _revoke_effect(client, review):
    # A disabled or revoked dependency must not make the approval irrevocable.
    # Inspect the exact, fingerprint-checked approval without exposing its dependencies.
    from cerebro.modules.workflows.service import saved_plan

    saved, approved = saved_plan(client.root, review["id"], review["revision"])
    if not approved or saved["workspace"] != client.profile or saved["fingerprint"] != review["fingerprint"]:
        changed()
    definition = saved["definition"]
    steps = definition["steps"]
    if (definition["trigger"]["kind"] != "manual" or not steps
            or any(step["version"] != 1 or step["operation"] not in _READ_ONLY | {"forge.run", "record.create"}
                   for step in steps)):
        changed()
    if all(step["operation"] in _READ_ONLY for step in steps):
        if len(steps) != 2 or {step["operation"] for step in steps} != {"record.list", "count"}:
            changed()
        return None
    return "Revoke approval. Further runs and access to previous results will be blocked. Existing records remain."


def _ask(client, review):
    if review["workspace"] != client.profile:
        changed()
    action = review["action"]
    target = f"{review['id']} revision {review['revision']}"
    if action == "plan-confirm":
        effect = review["effect"]
        if effect["operation"] != "record.create":
            changed()
        # Identify the exact proposal without echoing private record text.
        fields = ", ".join(f"{name} = {value}" if type(value) in (int, float) else name
                           for name, value in effect["fields"].items())
        if not fields or not review["reference"]:
            changed()
        if review["written"]:
            action_text = "Retry the same write without creating a duplicate"
        elif review["status"] == "preview":
            action_text = "Create one record"
        else:
            action_text = "Resume the same write"
        consequence = (f"{action_text} in {effect['module']} revision {effect['revision']} "
                       f"({fields}). Reference {review['reference']}.")
    elif action == "plan-approve":
        steps = _plan_effect(review)
        consequence = None if steps is None else f"Approve this plan to {steps}. Nothing runs now."
    elif action == "plan-revoke":
        consequence = _revoke_effect(client, review)
    else:
        changed()
    try:
        return decide(client.root, f"{target}. {consequence}" if consequence else None, identity=client.profile)
    except TerminalRequired:
        return False


def invoke_plan(operation, arguments):
    try:
        selector, directory = workspace_selectors()
        client = LocalWorkflows.select(workspace=selector, directory=None if selector is not None else
                                       (directory.absolute() if directory else Path.cwd()))
        command = operation.name.removeprefix("workflows_").replace("_", "-")
        ambiguous = False

        def review_action(review):
            nonlocal ambiguous
            try:
                return _ask(client, review)
            except (ProfileError, KeyError, TypeError, ValueError):
                ambiguous = True
                return False

        response = client.call(command, arguments, decide=review_action)
        if ambiguous:
            module_error("Cannot verify the current target or effect. Inspect the plan again.",
                         "confirmation_required", details={"representation_version": 1})
    except (ProfileError, OSError):
        module_error("Select a registered workspace with local owner access.", "operation_unavailable",
                     details={"representation_version": 1})
    if response["status"] != "ok":
        error = response["error"]
        module_error(error["message"], error["code"], details=error)
    data = response["data"]
    if command == "plan-save":
        from cerebro.cli_presentation import OutputStream

        if isinstance(sys.stdout, OutputStream) and not sys.stdout.mode.json:
            data = {key: data[key] for key in ("id", "revision", "fingerprint", "approved")}
    if "plan-confirm" in data.get("actions", ()):
        request = json.dumps({"representation_version": 1, "reference": data["reference"]}, separators=(",", ":"))
        data["confirmation_command"] = f"cerebro workflows plan-confirm --request '{request}'"
    module_result(operation.name, lambda: data, workspace_required=False)
