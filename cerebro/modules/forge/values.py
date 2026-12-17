"""Typed ports and bounded content transfer for script operations."""

import base64
import math
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from cerebro.module_sdk import ModuleError
from .storage import json_text

TYPES = ("Text", "Number", "Boolean", "File", "Image", "JSON")
CONTENT_TYPES = {"File", "Image"}
MAX_CONTENT = 4 * 1024 * 1024
MAX_TEXT = 64 * 1024
MAX_ARTIFACTS = 64 * 1024 * 1024
MAX_PORT_BYTES = 10 * 1024 * 1024


def reject(message, code="invalid_arguments"):
    raise ModuleError(message, code)


def ports(value, *, trigger=False):
    if not isinstance(value, dict) or len(value) > 32:
        reject("Supply up to 32 named ports.")
    result = {}
    for name, port in value.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name):
            reject("Invalid port name.")
        if (not isinstance(port, dict) or not set(port) <= {"type", "label", "required"}
                or type(port.get("required", False)) is not bool
                or (trigger and port.get("required", False))):
            reject(f"Invalid port definition: {name}.")
        if port.get("type") not in TYPES:
            reject(f"Invalid port type for {name}. Choose one of: {', '.join(TYPES)}.")
        label = port.get("label", name)
        if not isinstance(label, str) or not 0 < len(label) <= 128:
            reject(f"Invalid port label: {name}.")
        result[name] = {"type": port["type"], "label": label, "required": port.get("required", False)}
    return result


def verify_values(schema, values, *, owner, content, direction="input"):
    if not isinstance(values, dict):
        reject(f"{owner}: expected named values.")
    for name in schema:
        if schema[name]["required"] and name not in values:
            reject(f"{owner}: missing required {direction} {name}.", f"missing_required_{direction}")
    for name, value in values.items():
        if name not in schema:
            reject(f"{owner}: unknown port {name}.")
        kind = schema[name]["type"]
        if kind in CONTENT_TYPES:
            content(kind, value)
        elif not scalar(kind, value):
            reject(f"{owner}: {name} requires {kind}.", "invalid_port_value")
    return values


def scalar(kind, value):
    if kind == "Text":
        return isinstance(value, str) and len(value) <= MAX_TEXT
    if kind == "Boolean":
        return type(value) is bool
    if kind == "Number":
        return type(value) in (int, float) and (type(value) is int or math.isfinite(value))
    try:
        return len(json_text(value)) <= MAX_TEXT
    except (TypeError, ValueError, RecursionError):
        return False


def read_selected(path, limit=MAX_CONTENT):
    if not isinstance(path, str) or not path or "\x00" in path:
        reject("Select an explicit regular file.")
    try:
        fd = os.open(Path(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as file:
            state = os.fstat(file.fileno())
            if not stat.S_ISREG(state.st_mode) or state.st_size > limit:
                reject("Selected file is not regular or exceeds the size limit.", "invalid_file")
            data = file.read(limit + 1)
        if len(data) > limit:
            reject("Selected file exceeds the size limit.", "invalid_file")
        return data
    except OSError:
        reject("Cannot open the selected file.", "invalid_file")


def decode_content(kind, value, inspect):
    if not isinstance(value, str) or len(value) > ((MAX_CONTENT + 2) // 3) * 4:
        reject(f"Invalid or oversized {kind} content.", "invalid_file")
    try:
        content = base64.b64decode(value, validate=True)
    except (ValueError, UnicodeError):
        reject(f"Invalid {kind} encoding.", "invalid_file")
    if len(content) > MAX_CONTENT:
        reject(f"{kind} exceeds the content limit.", "invalid_file")
    if kind == "Image":
        inspect(value)
    return content


def load_inputs(schema, raw, *, owner, inspect):
    total = 0

    def selected(kind, value):
        if not isinstance(value, str):
            reject("Artifact inputs require an explicitly selected file path.", "invalid_file")

    verify_values(schema, raw, owner=owner, content=selected)
    resolved = {}
    for name, value in raw.items():
        kind = schema[name]["type"]
        if kind in CONTENT_TYPES:
            value = base64.b64encode(read_selected(value)).decode("ascii")
        total += len(json_text(value))
        if total > MAX_PORT_BYTES:
            reject("Combined input values exceed the execution limit.", "execution_limit")
        if kind == "Image":
            inspect(value)
        resolved[name] = value
    return resolved


def save_artifacts(db, profile, run, schema, values, inspect):
    result = {}
    used = db.execute("SELECT coalesce(sum(length(content)), 0) FROM artifacts").fetchone()[0]
    for name, value in values.items():
        kind = schema[name]["type"]
        if kind not in CONTENT_TYPES:
            result[name] = {"type": kind, "value": value}
            continue
        content = decode_content(kind, value, inspect)
        used += len(content)
        if used > MAX_ARTIFACTS:
            reject("Execution artifact quota exceeded.", "artifact_quota")
        uid = str(uuid4())
        db.execute("INSERT INTO artifacts VALUES (?, ?, ?, ?)", (uid, run, kind, content))
        result[name] = {"type": kind, "workspace": profile, "execution": run, "artifact": uid, "size": len(content)}
    return result


def export_artifact(db, profile, reference, destination):
    if not isinstance(reference, dict) or reference.get("workspace") != profile:
        reject("Artifact does not belong to the selected workspace.", "invalid_artifact")
    artifact, execution = reference.get("artifact"), reference.get("execution")
    if not isinstance(artifact, str) or not isinstance(execution, str):
        reject("Select an execution and artifact ID.", "invalid_artifact")
    row = db.execute("SELECT kind, content FROM artifacts WHERE id=? AND run_id=?",
                     (artifact, execution)).fetchone()
    if row is None or reference.get("type") != row["kind"]:
        reject("Artifact was not found in that execution.", "invalid_artifact")
    path = Path(destination)
    if not path.name:
        reject("Select an output filename.", "invalid_destination")
    try:
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            stage = f".cerebro-export-{uuid4().hex}"
            fd = os.open(stage, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600, dir_fd=parent)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(row["content"])
                    file.flush()
                    os.fsync(file.fileno())
                os.link(stage, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                os.fsync(parent)
            finally:
                os.unlink(stage, dir_fd=parent)
        finally:
            os.close(parent)
    except (OSError, ValueError):
        reject("Could not create the export destination.", "invalid_destination")
    return {"artifact": artifact, "size": len(row["content"])}
