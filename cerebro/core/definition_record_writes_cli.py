"""Prepare typed requests and collect local owner consent for record writes."""

from decimal import Decimal, InvalidOperation
import json
import math

from cerebro.application.definitions.format import _constant, _object
from cerebro.application.definitions.record_pilot import Confirmation, _REQUEST_ID
from cerebro.application.definitions.record_validation import _RECORD_ID

from .definition_cli_actions import _confirm, _snapshot
from .profiles import ProfileError


def _one(values):
    if not values or len(values) != 1:
        raise ProfileError("Supply the option exactly once.", "invalid_arguments")
    return values[0]


def _number(token):
    # Keep the host's JSON float type, but reject overflow and silent loss of decimal digits.
    value = float(token)
    if not math.isfinite(value) or Decimal(str(value)) != Decimal(token):
        raise ValueError("Number cannot round-trip.")
    return value


def _fields(values):
    try:
        fields = json.loads(_one(values), object_pairs_hook=_object, parse_constant=_constant, parse_float=_number)
    except (ValueError, InvalidOperation, RecursionError):
        raise ProfileError("Invalid JSON fields.", "invalid_arguments") from None
    if type(fields) is not dict:
        raise ProfileError("Expected a JSON object.", "invalid_arguments")
    # Pass exactly the submitted keys. RecordHost validates the active create or patch contract.
    return fields


def _trash_approval(host, root, identity, module, revision, record_id, version, request_id):
    snapshot = _snapshot(host, module, {"record.delete"})
    # Check the declared operation in a scoped read view before prompting. Do not require
    # record.read or fetch the record. A retry may already have moved it to Trash.
    with host._operation(module, mode="read") as (view, authority):
        pilot = view._module(module, authority)
        pilot._authorize_operation("record.delete", revision, authority)
        pilot._active(revision)
        pilot._bind(revision, "record.delete")

    request = Confirmation(identity, module, "record.delete", revision, record_id, version)
    changes = {
        "destination": "Trash", "module_id": module, "revision": revision,
        "reference": f"{module}:{record_id}", "version": version, "request_id": request_id,
    }
    return _confirm(host, root, request, snapshot, "record.delete", changes)


def write_record(host, root, identity, operation, module, revision, record_id, *, request_id, fields=None, version=None):
    revision = _one(revision)
    request_id = _one(request_id)
    if not _REQUEST_ID.fullmatch(request_id):
        raise ProfileError("Invalid request ID.", "invalid_arguments")
    inputs = {}
    if operation != "create":
        if not _RECORD_ID.fullmatch(record_id):
            raise ProfileError("Invalid record ID.", "invalid_arguments")
        version = _one(version)
        inputs = {"ref": {"module_id": module, "record_id": record_id}, "version": version}

    approval = None
    if operation == "delete":
        approval = _trash_approval(host, root, identity, module, revision, record_id, version, request_id)
        if approval is None:
            return None
    else:
        inputs["fields"] = _fields(fields)

    # Let the protected call resolve retries before checking the current record version.
    response = host.call(module, f"record.{operation}", inputs, revision=revision,
                         request_id=request_id, approval=approval)
    data = {"module_id": module, "revision": revision, "request_id": request_id}
    if operation == "delete":
        if not isinstance(response, dict) or response.get("deleted") is not True:
            raise ProfileError("Unconfirmed Trash result.", "invalid_operation_output")
        return {**data, "reference": f"{module}:{record_id}", "expected_version": version,
                "destination": "Trash", "deleted": True}
    if not isinstance(response, dict) or not isinstance(response.get("record"), dict):
        raise ProfileError("Unconfirmed record result.", "invalid_operation_output")
    return {**data, "record": response["record"]}
