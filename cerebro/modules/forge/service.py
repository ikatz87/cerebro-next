"""Immutable Forge definitions, owner approval and durable execution."""

from datetime import UTC, datetime
from hashlib import sha256
import json
from uuid import uuid4

from cerebro.modules.text_search import register_text_rank
from cerebro.module_sdk import ModuleError
from cerebro.mutation import protect
from .executor import default_executor, executor_for
from .storage import json_text, transaction
from .values import decode_content, export_artifact, load_inputs, ports, reject, save_artifacts, verify_values

FORGE = "forge"


def digest(payload):
    return sha256(json_text(payload).encode("ascii")).hexdigest()


def now():
    return datetime.now(UTC).isoformat()


def named(name):
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 100 or len(name) > 100 or not name.isprintable():
        reject("Supply a printable name of up to 100 characters.")
    return name.strip()


def insert(db, kind, definition):
    db.execute("INSERT INTO definitions VALUES (?, ?, ?, ?, ?)",
               (definition["id"], kind, definition["version"], definition["name"], json_text(definition)))
    return definition


def lookup(db, kind, target, version=None):
    exact = db.execute("SELECT 1 FROM definitions WHERE kind=? AND id=?", (kind, target)).fetchone()
    candidates = db.execute(
        "SELECT DISTINCT id, name FROM definitions WHERE kind=? AND (? IS NULL OR version=?)",
        (kind, version, version),
    )
    ids = {target} if exact else {row["id"] for row in candidates if row["name"].casefold() == target.casefold()}
    if not ids:
        reject(f"No matching {kind} in this workspace.", "definition_not_found")
    if len(ids) != 1:
        reject(f"Ambiguous {kind} name. Supply its ID.", "ambiguous_name")
    record = db.execute(
        "SELECT body FROM definitions WHERE id=? AND (? IS NULL OR version=?) ORDER BY version DESC LIMIT 1",
        (ids.pop(), version, version),
    ).fetchone()
    if record is None:
        reject(f"No matching {kind} version in this workspace.", "definition_not_found")
    return json.loads(record["body"])


def list_definitions(db, kind, query="", *, limit=-1):
    register_text_rank(db)
    return [dict(row) for row in db.execute(
        """WITH latest AS (
            SELECT d.id, d.name, d.version, json_extract(d.body, '$.format') AS format,
                   CASE WHEN :query = '' THEN 0 ELSE human_text_rank(
                       :query, d.name || ' ' || coalesce(json_extract(d.body, '$.description'), '')
                   ) END AS rank
            FROM definitions d WHERE d.kind=:kind AND d.version=(
                SELECT max(e.version) FROM definitions e WHERE e.id=d.id
            )
        )
        SELECT id, name, version, format FROM latest WHERE rank IS NOT NULL
        ORDER BY rank, name, id LIMIT :limit""",
        {"kind": kind, "query": query, "limit": limit},
    )]


def validate_fingerprint(tool):
    if tool["fingerprint"] != digest({key: value for key, value in tool.items() if key != "fingerprint"}):
        reject("Tool definition integrity check failed.", "definition_changed")


@protect
def create(root, *, name, description, source, inputs, outputs, executor=None, revise=""):
    declaration = default_executor().definition() if executor is None else executor
    runner = executor_for(declaration)
    if not isinstance(description, str) or len(description) > 4096:
        reject("Supply a description of up to 4096 characters.")
    operation = {"name": "run", "role": "Node", "inputs": ports(inputs), "outputs": ports(outputs)}
    runner.validate(declaration, source)
    with transaction(root, FORGE, write=True) as (db, _):
        previous = lookup(db, "tool", revise) if revise else None
        tool = {"format": 1, "id": previous["id"] if previous else str(uuid4()), "name": named(name),
                "description": description, "implementation": "Script",
                "version": previous["version"] + 1 if previous else 1,
                "executor": declaration, "source": source, "operations": [operation]}
        return insert(db, "tool", {**tool, "fingerprint": digest(tool)})


def details(root, *, target, version=None):
    with transaction(root, FORGE) as (db, _):
        tool = lookup(db, "tool", target, version)
        return {**tool, "approved": approved(db, tool)}


def list_tools(root, *, query=""):
    with transaction(root, FORGE) as (db, _):
        return list_definitions(db, "tool", query)


def read_tool(root, tool_id):
    return details(root, target=tool_id)


def search_tools(root, query, limit):
    with transaction(root, FORGE) as (db, _):
        return [{"id": tool["id"], "title": tool["name"], "preview": f"Version {tool['version']}"}
                for tool in list_definitions(db, "tool", query, limit=limit)]


def versions(root, *, target):
    with transaction(root, FORGE) as (db, _):
        tool = lookup(db, "tool", target)
        return [dict(row) for row in db.execute(
            "SELECT d.version,a.fingerprint AS approval FROM definitions d LEFT JOIN approvals a "
            "ON d.id=a.id AND d.version=a.version WHERE d.id=? ORDER BY d.version", (tool["id"],))]


def approved(db, tool):
    row = db.execute("SELECT fingerprint FROM approvals WHERE id=? AND version=?",
                     (tool["id"], tool["version"])).fetchone()
    return row is not None and row["fingerprint"] == tool["fingerprint"]


def check_tool(db, tool, *, require_approval=True):
    validate_fingerprint(tool)
    if require_approval and not approved(db, tool):
        reject("Tool version is awaiting owner approval.", "approval_required")
    return executor_for(tool["executor"])


def validate(root, *, target, version=None):
    with transaction(root, FORGE) as (db, _):
        tool = lookup(db, "tool", target, version)
        runner = check_tool(db, tool, require_approval=False)
        runner.validate(tool["executor"], tool["source"])
        return {"fingerprint": tool["fingerprint"], "valid": True}


@protect
def approve(root, *, target, version, fingerprint):
    with transaction(root, FORGE, write=True) as (db, _):
        tool = lookup(db, "tool", target, version)
        runner = check_tool(db, tool, require_approval=False)
        if fingerprint != tool["fingerprint"]:
            reject("Approval fingerprint differs from the selected version.", "definition_changed")
        runner.validate(tool["executor"], tool["source"])
        db.execute("INSERT OR IGNORE INTO approvals VALUES (?, ?, ?)",
                   (tool["id"], version, fingerprint))
        return {"id": tool["id"], "version": version, "fingerprint": fingerprint, "approved": True}


def tool_result(tool, runner, values, *, probe=False):
    operation = tool["operations"][0]
    def validate_content(kind, value):
        return decode_content(kind, value, runner.inspect_image)

    verify_values(operation["inputs"], values, owner=tool["name"], content=validate_content)
    invoke = runner.probe if probe else runner.execute
    output = invoke(tool["executor"], tool["source"], values)
    return verify_values(operation["outputs"], output, owner=tool["name"], content=validate_content,
                         direction="output")


def reserve(db, definition, request_key, values, steps, *, mode):
    key = request_key or None
    if key and len(key) > 128:
        reject("Request key exceeds 128 characters.")
    fingerprint = digest([definition, mode, values])
    if key:
        current = db.execute("SELECT body, fingerprint FROM runs WHERE request_key=?", (key,)).fetchone()
        if current:
            if current["fingerprint"] != fingerprint:
                reject("The request key was already used with different content.", "request_conflict")
            body = json.loads(current["body"])
            return interrupted_record(body), False
    record = {"id": str(uuid4()), "definition": definition, "mode": mode, "status": "running",
              "started_at": now(), "steps": steps}
    db.execute("INSERT INTO runs VALUES (?, ?, ?, ?)", (record["id"], key, fingerprint, json_text(record)))
    return record, True


def update(db, run):
    db.execute("UPDATE runs SET body=? WHERE id=?", (json_text(run), run["id"]))


def finish(root, module, record, status, *, error=None, result=None, schema=None, inspect=None):
    record.update(status=status, finished_at=now())
    if error:
        record["error"] = error
    with transaction(root, module, write=True) as (db, profile):
        if result is not None:
            record["result"] = save_artifacts(db, profile, record["id"], schema, result, inspect)
        update(db, record)
    return record


def execution_error(exc):
    return {"code": exc.code, "message": str(exc)}


def tool_ref(tool):
    return {key: tool[key] for key in ("id", "version", "name", "fingerprint")} | {"operation": "run"}


@protect
def run(root, *, target, inputs, version=None, request_key="", expected=None):
    probing = expected is not None
    with transaction(root, FORGE, write=True) as (db, _):
        tool = lookup(db, "tool", target, version)
        runner = check_tool(db, tool, require_approval=not probing)
        operation = tool["operations"][0]
        values = load_inputs(operation["inputs"], inputs, owner=tool["name"], inspect=runner.inspect_image)
        expectation = (load_inputs(operation["outputs"], expected, owner="Expected result",
                                   inspect=runner.inspect_image) if probing else None)
        record, new = reserve(db, tool_ref(tool), request_key, [values, expectation],
                              [{"status": "running", "started_at": now()}], mode="probe" if probing else "run")
    if not new:
        return record
    step = record["steps"][0]
    try:
        result = tool_result(tool, runner, values, probe=probing)
        if probing and result != expectation:
            reject("Probe output differs from the expected result.", "unexpected_probe_result")
        step.update(status="success", finished_at=now())
        return finish(root, FORGE, record, "success", result=result, schema=operation["outputs"],
                      inspect=runner.inspect_image)
    except (ModuleError, KeyboardInterrupt) as exc:
        interrupted = isinstance(exc, KeyboardInterrupt)
        status = "interrupted" if interrupted else "failed"
        step.update(status=status, finished_at=now())
        error = {"code": "interrupted", "message": "Execution interrupted."} if interrupted else execution_error(exc)
        return finish(root, FORGE, record, status, error=error)


def interrupted_record(record):
    if record["status"] == "running":
        record["status"] = "interrupted"
        for step in record["steps"]:
            if step["status"] in {"pending", "running"}:
                step["status"] = "interrupted" if step["status"] == "running" else "skipped"
    return record


def execution(root, *, module=FORGE, run_id):
    with transaction(root, module) as (db, _):
        result = db.execute("SELECT body FROM runs WHERE id=?", (run_id,)).fetchone()
        if result is None:
            reject("Execution was not found in this workspace.", "execution_not_found")
        return interrupted_record(json.loads(result["body"]))


def download(root, *, module=FORGE, reference, destination):
    with transaction(root, module) as (db, profile):
        return export_artifact(db, profile, reference, destination)
