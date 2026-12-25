"""Terminal adapter for local-owner Workflow operations."""

import json
from pathlib import Path
import sys

from cerebro.application.workflow_service import LocalWorkflows
from .cli_common import module_error, module_result, workspace_selectors
from .profiles import ProfileError


def _ask(review):
    from .main_router import confirm_operation

    if sys.stdin is None or sys.stdin.closed or not sys.stdin.isatty():
        return False
    action = review["action"]
    message = {
        "plan-approve": "Approve this exact plan revision for calculation? [y/N]",
        "plan-revoke": "Revoke this plan approval? [y/N]",
        "plan-confirm": "Confirm this exact record.create request or resume its original outcome? [y/N]",
    }[action]
    return confirm_operation(message, {"yes", "y", "Y"}, require_input=True,
                             workspace=review["workspace"], action=action, review=review)


def invoke_plan(operation, arguments):
    try:
        selector, directory = workspace_selectors()
        client = LocalWorkflows.select(workspace=selector, directory=None if selector is not None else
                                       (directory.absolute() if directory else Path.cwd()))
        command = operation.name.removeprefix("workflows_").replace("_", "-")
        response = client.call(command, arguments, decide=_ask)
    except (ProfileError, OSError):
        module_error("Select a registered workspace with local owner access.", "operation_unavailable",
                     details={"representation_version": 1})
    if response["status"] != "ok":
        error = response["error"]
        module_error(error["message"], error["code"], details=error)
    data = response["data"]
    if "plan-confirm" in data.get("actions", ()):
        request = json.dumps({"representation_version": 1, "reference": data["reference"]}, separators=(",", ":"))
        data["confirmation_command"] = f"cerebro workflows plan-confirm --request '{request}'"
    module_result(operation.name, lambda: data, workspace_required=False)
