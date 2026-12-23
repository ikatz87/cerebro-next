"""Stateless execution of one pinned scalar Forge step for internal workflows."""

from copy import deepcopy

from cerebro.module_sdk import ModuleError
from cerebro.modules.forge import service as forge
from cerebro.modules.forge.executor import MAX_SOURCE, executor_for
from cerebro.modules.workflows.plan import ToolPin, describe_tool


def _prepare(card, resolve):
    script, expected = card["script"], card["tool"]
    version = script["version"]
    details = deepcopy(resolve(script["resource_id"], version))
    pin = ToolPin(expected["id"], expected["fingerprint"])
    if (describe_tool(details, version, pin) is None or not details["source"]
            or len(details["source"].encode("utf-8")) > MAX_SOURCE):
        raise ModuleError("Workflow tool unavailable.", "operation_unavailable")
    # The trusted resolver supplies current Forge details including approval.
    # The fingerprint covers source, port declarations and executor manifest.
    del details["approved"]
    return details, executor_for(details["executor"])


def check_executor(card, resolve):
    """Fail before reading a record if a required executor is unavailable."""
    _prepare(card, resolve)


def run_step(card, values, resolve, authorize):
    tool, executor = _prepare(card, resolve)
    authorize()
    return forge.tool_result(tool, executor, values)
