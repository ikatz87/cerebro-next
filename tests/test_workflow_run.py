"""E2 source checks. Use a private pytest base directory inside the VM review run."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from uuid import UUID

import pytest

from cerebro.application import operations
from cerebro.application.definitions import workflow_run
from cerebro.application.definitions.record_inventory import RecordReadView, _ReadPilot
from cerebro.application.definitions.record_storage import RecordStorage
from cerebro.application.definitions.workflow_plan import Bindings, Predicate, check_plan
from cerebro.application.definitions.workflow_run import Approval, RunHost, run_manual
from cerebro.application.operations import Effect, WorkspaceContext
from cerebro.core import modules, profiles
from cerebro.module_sdk import ModuleError
from cerebro.modules import contacts
from cerebro.modules.forge import executor, service as forge
from cerebro.modules.forge.storage import SCHEMA
from cerebro.modules.forge.values import ports
from cerebro.modules.workflows.plan import ToolPin
from test_workflow_plan import INTEGER, NUMBER, PROFILE, TEXT, Metadata, encode, forbidden, link, pin, ref, step, workflow


MATERIAL = "user.materials"
OTHER = "user.other"
HIVES = "user.hives"
SELECTED = {"selected": {"module_id": MATERIAL, "record_id": "row1"}}


class Environment(Metadata):
    def __init__(self, stack, root):
        super().__init__()
        self.stack = stack
        self.databases = {}
        self.pilots = {}
        self.view = RecordReadView(self.pilots)
        self.context = WorkspaceContext(root, frozenset(Effect), frozenset({"contacts", "forge", "workflows"}),
                                        expected_profile_id=PROFILE)
        self.evidence = {}
        self.active.update({"user.plan": 1, "builtin.contacts_read": 1, "builtin.contacts_list": 1})
        self.forge = self.database()
        self.forge.row_factory = sqlite3.Row
        for statement in SCHEMA.values():
            self.forge.execute(statement)
        self.run_host = RunHost(replace(self.host, tool=self.details), root,
                                lambda: self.context, self.evidence.get)
        self.reads = []
        self.calls = []
        self.workers = []

    def database(self):
        return self.stack.enter_context(closing(sqlite3.connect(":memory:", isolation_level=None)))

    def module(self, key, fields, *operations):
        db = self.databases[key] = self.database()
        self.pilots[key] = _ReadPilot(self.registry, db, profile_id=PROFILE, module_id=key, initialize=True)
        document = {
            "schema_version": "1.0", "kind": "module", **ref(key), "name": key, "fields": fields,
            "operations": [pin(operation) for operation in operations],
        }
        db.execute("INSERT INTO definitions VALUES (1, ?)", (encode(document),))
        db.execute("INSERT INTO active VALUES (1, 1)")
        self.active[key] = 1
        self.context = replace(self.context, allowed_modules=self.context.allowed_modules | {key})
        for operation in operations:
            if operation in {"record.list", "record.read"}:
                self.registry._bind_workflow_read(operation, module=(key, 1), access=self.access,
                                                  context=self.context, records=self.view)
            else:
                with self.pilots[key]._storage.transaction():
                    self.pilots[key]._bind(1, operation)
        self.store.register(encode(document), access=self.access)
        for operation in operations:
            node = f"{key}.{operation.split('.')[1]}"
            self.active[node] = 1
            self.store.register(encode({
                "schema_version": "1.0", "kind": "node", **ref(node), "name": node,
                "mode": "operation", "module": ref(key), "operation": pin(operation),
            }), access=self.access)

    def row(self, module, index, **fields):
        self.databases[module].execute(
            "INSERT INTO records VALUES (?, 1, 1, 'created', 'updated', 'active', ?)",
            (f"row{index}", json.dumps(fields)),
        )

    def tool(self, key, source, target, body, *, kind="Number", declared=NUMBER, declaration=None):
        self.forge_node(key, key, source, target, kind=kind, declared=declared)
        self.active[f"user.{key}"] = 1
        tool = dict(self.tools[f"scripts.{key}", 2])
        del tool["approved"], tool["fingerprint"]
        tool.update(source="def run(inputs):\n    " + body,
                    executor=declaration or executor.default_executor().definition())
        return self.publish_tool(tool)

    def publish_tool(self, tool):
        tool["fingerprint"] = forge.digest(tool)
        forge.insert(self.forge, "tool", tool)
        self.forge.execute("INSERT INTO approvals VALUES (?, ?, ?)",
                           (tool["id"], tool["version"], tool["fingerprint"]))
        return ToolPin(tool["id"], tool["fingerprint"])

    def details(self, resource, version):
        identity = self.tools[resource, version]["id"]
        tool = forge.lookup(self.forge, "tool", identity, version)
        return {**tool, "approved": forge.approved(self.forge, tool)}

    def approve(self, plan, bindings):
        payload = encode(plan)
        preview = check_plan(payload, host=self.run_host.plan, bindings=bindings)
        assert not preview["executable"]
        self.evidence[plan["id"]] = Approval(PROFILE, self.context.root, plan["id"], plan["revision"],
                                             preview["fingerprint"], sha256(payload).hexdigest())
        return preview

    def snapshot(self):
        return [(db.total_changes, [
            db.execute(f"SELECT * FROM {name}").fetchall()
            for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name")
        ]) for db in (*self.databases.values(), self.forge)]

    def run(self, plan, bindings, values, **options):
        before = self.snapshot()
        result = run_manual(encode(plan), host=self.run_host, bindings=bindings, values=values, **options)
        assert self.snapshot() == before
        assert UUID(result["execution_id"]).version == 4
        return result


@pytest.fixture
def env(tmp_path, monkeypatch):
    # Hermes selects --basetemp under E2. Forge uses only this disposable directory.
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    root = Path(__file__).resolve().parents[1]
    assert Path(workflow_run.__file__).resolve() == root / "cerebro/application/definitions/workflow_run.py"
    assert Path(executor.__file__).resolve() == root / "cerebro/modules/forge/executor.py"
    with ExitStack() as stack:
        host = Environment(stack, tmp_path)
        read, tool_result, popen = RecordReadView.call, forge.tool_result, subprocess.Popen

        def observe_read(view, module, operation, inputs, **options):
            host.reads.append((module, operation, inputs))
            return read(view, module, operation, inputs, **options)

        def observe_tool(tool, runner, values, **options):
            output = tool_result(tool, runner, values, **options)
            host.calls.append((tool["name"], values, output))
            return output

        def observe_worker(command, **options):
            assert command == [sys.executable, "-I", "-B", str(root / "cerebro/modules/forge/worker.py")]
            assert Path(options["cwd"]).parent == tmp_path
            process = popen(command, **options)
            host.workers.append(process)
            return process

        monkeypatch.setattr(RecordReadView, "call", observe_read)
        monkeypatch.setattr(forge, "tool_result", observe_tool)
        monkeypatch.setattr(subprocess, "Popen", observe_worker)
        for name in ("approve", "run", "reserve", "finish", "update"):
            monkeypatch.setattr(forge, name, forbidden)
        yield host


def rejected(result):
    assert set(result) == {"status", "execution_id"}
    assert result["status"] == "rejected"


@pytest.fixture
def gold(env):
    for module, mass in ((MATERIAL, 10), (OTHER, 99)):
        env.module(module, {"mass": NUMBER, "secret": TEXT}, "record.read", "record.list")
        env.row(module, 1, mass=mass, secret="PRIVATE")
    tools = {
        "alloy": env.tool("alloy", "grams", "weight", "return {'weight': inputs['grams'] * 2}"),
        "loss": env.tool("loss", "gross", "net", "return {'net': inputs['gross'] - 1}"),
        "cost": env.tool("cost", "amount", "price", "return {'price': inputs['amount'] * 3}"),
    }
    plan = workflow(
        {"selected": {"type": "record"}},
        [step("read", MATERIAL + ".read"), step("alloy", "user.alloy"),
         step("loss", "user.loss"), step("cost", "user.cost")],
        [link("trigger", "selected", "read", "ref"), link("read", "mass", "alloy", "grams"),
         link("alloy", "weight", "loss", "gross"), link("loss", "net", "cost", "amount")],
        "cost", "price",
    )
    bindings = Bindings(record_inputs={"selected": (MATERIAL, 1)}, tools=tools)
    return plan, bindings


def test_zlatara_current_mass_real_workers_and_exact_named_values(env, gold):
    plan, bindings = gold
    preview = env.approve(plan, bindings)
    assert preview["blockers"]
    original = encode(plan)
    for mass, gross, net, price in ((10, 20, 19, 57), (4, 8, 7, 21), (0, 0, -1, -3)):
        if mass != 10:
            env.databases[MATERIAL].execute(
                "UPDATE records SET fields = json_set(fields, '$.mass', ?), version = version + 1", (mass,),
            )
        assert encode(plan) == original
        result = env.run(plan, bindings, SELECTED, execute=True)
        assert result == {"execution_id": result["execution_id"], "steps": ["read", "alloy", "loss", "cost"],
                          "status": "ok", "result": {"result": price}}
        assert env.calls[-3:] == [("alloy", {"grams": mass}, {"weight": gross}),
                                 ("loss", {"gross": gross}, {"net": net}),
                                 ("cost", {"amount": net}, {"price": price})]
    assert len(env.workers) == 9 and all(process.returncode == 0 for process in env.workers)
    assert env.reads == [(MATERIAL, "record.read", {"ref": SELECTED["selected"]})] * 3
    foreign = {"selected": {"module_id": OTHER, "record_id": "row1"}}
    rejected(env.run(plan, bindings, foreign, execute=True))
    assert len(env.reads) == 3
    plan["steps"][0] = step("read", OTHER + ".read")
    other = replace(bindings, record_inputs={"selected": (OTHER, 1)})
    rejected(env.run(plan, other, foreign, execute=True))
    env.approve(plan, other)
    assert env.run(plan, other, foreign, execute=True)["result"] == {"result": 591}
    assert env.calls[-3][1] == {"grams": 99}


def test_dry_run_preview_and_flags_do_not_authorize(env, gold, monkeypatch):
    plan, bindings = gold
    preview = check_plan(encode(plan), host=env.run_host.plan, bindings=bindings)
    preview["executable"] = True
    monkeypatch.setattr(forge, "tool_result", forbidden)
    monkeypatch.setattr(executor.PythonExecutor, "check", forbidden)
    assert env.run(plan, bindings, SELECTED)["status"] == "dry_run"
    rejected(env.run(plan, bindings, SELECTED, execute=True))
    env.approve(plan, bindings)
    for request in (preview, {**plan, "approved": True}):
        rejected(env.run(request, bindings, SELECTED, execute=True))
    for values in ({}, {**SELECTED, "approved": True}, {"selected": 0}, {**SELECTED, "storage": "PRIVATE"}):
        rejected(env.run(plan, bindings, values, execute=True))
    rejected(env.run(plan, bindings, SELECTED, execute="yes"))
    assert not env.reads and not env.workers


def test_optional_named_scalars_keep_false_empty_and_omitted_distinct(env):
    fields = {"flag": {"type": "boolean", "required": False}, "text": {**TEXT, "required": False}}
    env.module(MATERIAL, fields, "record.read")
    env.row(MATERIAL, 1, flag=False, text="")
    env.row(MATERIAL, 2)
    tool = {
        "format": 1, "version": 1, "id": str(UUID(int=7, version=4)), "name": "optional",
        "description": "Synthetic", "implementation": "Script", "executor": executor.default_executor().definition(),
        "source": "def run(inputs):\n    return {'present': len(inputs)}",
        "operations": [{"name": "run", "role": "Node", "inputs": ports({
            "flag": {"type": "Boolean"}, "text": {"type": "Text"},
        }), "outputs": ports({"present": {"type": "Number", "required": True}})}],
    }
    env.tools["scripts.optional", 1] = tool
    env.active["user.optional"] = 1
    env.store.register(encode({
        "schema_version": "1.0", "kind": "node", "mode": "forge", **ref("user.optional"),
        "name": "Optional", "script": {"resource_id": "scripts.optional", "version": 1},
        "inputs": fields, "outputs": {"present": NUMBER},
    }), access=env.access)
    plan = workflow({"selected": {"type": "record"}},
                    [step("read", MATERIAL + ".read"), step("inspect", "user.optional")],
                    [link("trigger", "selected", "read", "ref"), link("read", "flag", "inspect", "flag"),
                     link("read", "text", "inspect", "text")], "inspect", "present")
    bindings = Bindings(record_inputs={"selected": (MATERIAL, 1)}, tools={"inspect": env.publish_tool(tool)})
    env.approve(plan, bindings)
    for record, expected in (("row1", 2), ("row2", 0)):
        values = {"selected": {"module_id": MATERIAL, "record_id": record}}
        assert env.run(plan, bindings, values, execute=True)["result"] == {"result": expected}
    assert [call[1] for call in env.calls] == [{"flag": False, "text": ""}, {}]


@pytest.mark.parametrize("fields", [{"secret": "PRIVATE"}, {"secret": "PRIVATE", "mass": False}])
def test_missing_or_mistyped_current_field_stops_before_first_tool(env, gold, fields):
    env.approve(*gold)
    env.databases[MATERIAL].execute("UPDATE records SET fields=?", (json.dumps(fields),))
    rejected(env.run(*gold, SELECTED, execute=True))
    assert len(env.reads) == 1 and not env.workers


def test_workflow_binding_is_scoped_and_does_not_publish_a_channel(env, gold):
    plan, bindings = gold
    env.approve(plan, bindings)
    for operation in ("record.search", "record.create", "record.update", "record.delete"):
        with pytest.raises(ModuleError):
            env.registry._bind_workflow_read(operation, module=(MATERIAL, 1), access=env.access,
                                              context=env.context, records=env.view)
    assert env.registry.describe_contract(
        "record.read", 1, module_id=MATERIAL, module_revision=1, profile_id=PROFILE,
        access=replace(env.access, channel="workflow"),
    ) is None
    assert not env.registry.list()
    env.context = replace(env.context, root=env.context.root.parent)
    env.run_host = replace(env.run_host, workspace=env.context.root)
    env.approve(plan, bindings)
    rejected(env.run(plan, bindings, SELECTED, execute=True))
    assert not env.reads and not env.workers


@pytest.mark.parametrize("change", [
    "workspace", "profile", "foreign_approval", "old_root", "disabled", "inactive", "node_revision",
    "right", "source_grant", "unbound", "closed", "tool_denied", "unapproved", "tampered", "tool_version",
    "modified", "reverted", "stale", "script_right", "wrong_type", "forged_evidence", "workflow_disabled",
])
def test_reject_before_any_read(env, gold, change):
    plan, bindings = gold
    env.approve(plan, bindings)
    evidence = env.evidence["user.plan"]
    tool = bindings.tools["cost"]
    match change:
        case "workspace":
            env.context = replace(env.context, root=env.context.root.parent)
        case "profile":
            env.context = replace(env.context, expected_profile_id="other")
        case "foreign_approval":
            env.evidence["user.plan"] = replace(evidence, profile_id="other")
        case "old_root":
            env.evidence["user.plan"] = replace(evidence, workspace=env.context.root.parent)
        case "disabled":
            env.disabled.add(MATERIAL)
        case "inactive":
            env.active[MATERIAL] = 2
        case "node_revision":
            env.active["user.cost"] = 2
        case "right":
            env.denied.add((MATERIAL, "record.read"))
        case "source_grant":
            env.context = replace(env.context, allowed_modules=env.context.allowed_modules - {MATERIAL})
        case "unbound":
            env.registry.discard_module_contracts(PROFILE, {MATERIAL})
            with env.pilots[MATERIAL]._storage.transaction():
                env.pilots[MATERIAL]._bind(1, "record.read")
        case "closed":
            env.pilots.clear()
        case "tool_denied":
            env.disabled.add("forge")
        case "workflow_disabled":
            env.disabled.add("workflows")
        case "unapproved":
            env.forge.execute("DELETE FROM approvals WHERE id=?", (tool.tool_id,))
        case "tampered":
            env.forge.execute("UPDATE definitions SET body=json_set(body, '$.source', 'PRIVATE') WHERE id=?",
                              (tool.tool_id,))
        case "tool_version":
            env.forge.execute("UPDATE definitions SET body=json_set(body, '$.version', 3) WHERE id=?", (tool.tool_id,))
        case "modified":
            plan["name"] = "Changed"
        case "reverted":
            plan["revision"] = env.active["user.plan"] = 3
        case "stale":
            env.active["user.plan"] = 2
        case "script_right":
            env.denied.add(("scripts.loss", "script.use"))
        case "wrong_type":
            plan["links"][1]["from"]["port"] = "secret"
        case "forged_evidence":
            env.evidence["user.plan"] = True
    rejected(env.run(plan, bindings, SELECTED, execute=True))
    assert not env.reads and not env.workers


@pytest.mark.parametrize("operation", ["record.create", "record.update", "record.delete", "record.search"])
def test_reject_entire_plan_including_proposed_write(env, gold, operation):
    plan, bindings = gold
    env.module("user.target", {"cost": NUMBER}, operation)
    plan["steps"].append(step("save", "user.target." + operation.split(".")[1]))
    plan["links"].append(link("cost", "price", "save", "cost"))
    if operation == "record.create":
        assert env.approve(plan, bindings)["cards"][-1]["proposal_only"]
    rejected(env.run(plan, bindings, SELECTED, execute=True))
    assert not env.reads and not env.workers


@pytest.mark.parametrize(("after", "change"), [
    (1, "right"), (1, "tool"), (2, "profile"), (2, "forge_approval"), (3, "approval"), (3, "source"),
])
def test_revocation_stops_before_next_tool_or_release(env, gold, monkeypatch, after, change):
    plan, bindings = gold
    env.approve(plan, bindings)
    actual = forge.tool_result

    def revoke(*args, **kwargs):
        output = actual(*args, **kwargs)
        if len(env.calls) == after:
            if change == "right":
                env.denied.add(("declarative", "effect.read"))
            elif change == "tool":
                env.denied.add(("scripts.loss", "script.use"))
            elif change == "profile":
                env.context = replace(env.context, expected_profile_id="other")
            elif change == "forge_approval":
                monkeypatch.setattr(forge, "approved", lambda db, tool: tool["name"] != "cost")
            elif change == "source":
                env.disabled.add(MATERIAL)
            else:
                env.evidence.clear()
        return output

    monkeypatch.setattr(forge, "tool_result", revoke)
    rejected(env.run(plan, bindings, SELECTED, execute=True))
    assert len(env.workers) == len(env.calls) == after and len(env.reads) == 1


@pytest.mark.parametrize("failure", ["script", "output", "missing", "executor", "oversized"])
def test_tool_failure_releases_nothing(env, gold, failure, caplog, capsys):
    plan, bindings = gold
    body = {
        "script": "raise ValueError('PRIVATE')", "output": "return {'weight': False}",
        "missing": "return {}", "executor": "return {'weight': 0}", "oversized": "return {'weight': 'X' * 65536}",
    }[failure]
    declaration = executor.default_executor().definition()
    if failure == "executor":
        declaration["worker_sha256"] = "0" * 64
    if failure == "oversized":
        plan["steps"] = plan["steps"][:1] + [step("alloy", "user.broken")]
        plan["links"] = plan["links"][:2]
        plan["links"][1]["from"]["port"] = "secret"
        plan["outputs"]["result"].update(source="alloy", port="weight")
        bindings = replace(bindings, tools={"alloy": env.tool("broken", "grams", "weight", body,
                                                               kind="Text", declared=TEXT)})
    else:
        plan["steps"][1] = step("alloy", "user.broken")
        bindings.tools["alloy"] = env.tool("broken", "grams", "weight", body, declaration=declaration)
    env.approve(plan, bindings)
    rejected(env.run(plan, bindings, SELECTED, execute=True))
    assert len(env.workers) == len(env.reads) == (0 if failure == "executor" else 1)
    assert "PRIVATE" not in caplog.text + "".join(capsys.readouterr())


def count_plan(node):
    return workflow(
        {"size": {**INTEGER, "required": False}, "start": {**INTEGER, "required": False}},
        [step("list", node), step("count", "builtin.count")],
        [link("trigger", "size", "list", "limit"), link("trigger", "start", "list", "offset"),
         link("list", "items", "count", "items")], "count", "count",
    )


@pytest.fixture
def apiary(env, monkeypatch):
    monkeypatch.setattr(forge, "tool_result", forbidden)
    env.run_host = replace(env.run_host, plan=replace(env.host, tool=forbidden))
    env.module(HIVES, {"occupied": {"type": "boolean"}, "label": TEXT}, "record.list")
    for index in range(1, 13):
        env.row(HIVES, index, occupied=index % 3 != 0, label="" if index == 2 else "PRIVATE")
    plan = count_plan(HIVES + ".list")
    bindings = Bindings(filters={"list": Predicate("eq", "occupied", True)})
    env.approve(plan, bindings)
    return plan, bindings


def test_apiary_paged_filtered_current_total_empty_and_denied(env, apiary):
    plan, bindings = apiary
    assert env.run(plan, bindings, {"size": 3}, execute=True)["result"] == {"result": 8}
    assert [arguments["offset"] for _, _, arguments in env.reads] == [0, 3, 6, 8]
    assert all(arguments["query"] == {"filter": {"eq": {"occupied": True}}} for _, _, arguments in env.reads)
    env.databases[HIVES].execute("UPDATE records SET fields=json_set(fields, '$.occupied', json('false'))")
    assert env.run(plan, bindings, {}, execute=True)["result"] == {"result": 0}
    reads = len(env.reads)
    env.denied.add((HIVES, "record.list"))
    rejected(env.run(plan, bindings, {}, execute=True))
    assert len(env.reads) == reads and not env.workers


@pytest.mark.parametrize(("field", "value", "expected"), [("occupied", False, 4), ("label", "", 1)])
def test_false_and_empty_are_not_omitted(env, apiary, field, value, expected):
    plan, _ = apiary
    bindings = Bindings(filters={"list": Predicate("eq", field, value)})
    rejected(env.run(plan, bindings, {}, execute=True))
    assert not env.reads
    env.approve(plan, bindings)
    assert env.run(plan, bindings, {"start": 0}, execute=True)["result"] == {"result": expected}


@pytest.mark.parametrize("inputs", [{"size": 0}, {"size": False}, {"size": 101}, {"start": 1}, {"start": -1},
                                   {"start": False}, {"query": {}}, {"size": None}])
def test_count_cannot_skip_or_override_source(env, apiary, inputs):
    rejected(env.run(*apiary, inputs, execute=True))
    assert not env.reads


@pytest.mark.parametrize("fault", ["stalled", "skip", "duplicate", "short", "truncated", "empty", "foreign",
                                   "wrong_filter", "bad_type", "revoked", "approval", "hidden", "exception"])
def test_bad_pilot_page_or_revocation_never_returns_partial_count(env, apiary, monkeypatch, fault):
    original = RecordStorage.page

    def page(storage, **kwargs):
        result = original(storage, **kwargs)
        offset = kwargs["offset"]
        if fault == "duplicate" and offset == 2:
            result["items"][0]["ref"]["record_id"] = env.first_id
        if not offset:
            env.first_id = result["items"][0]["ref"]["record_id"]
            match fault:
                case "stalled":
                    result["next_offset"] = 0
                case "skip":
                    result["next_offset"] += 1
                case "short":
                    result["items"].pop()
                case "truncated":
                    result["next_offset"] = None
                case "empty":
                    result["items"].clear()
                case "foreign":
                    result["items"][0]["ref"]["module_id"] = OTHER
                case "wrong_filter":
                    result["items"][0]["fields"]["occupied"] = False
                case "bad_type":
                    result["next_offset"] = True
                case "revoked":
                    env.denied.add((HIVES, "definition.use"))
                case "approval":
                    env.evidence.clear()
                case "hidden":
                    env.disabled.add(HIVES)
                case "exception":
                    raise RuntimeError("PRIVATE")
        return result

    monkeypatch.setattr(RecordStorage, "page", page)
    rejected(env.run(*apiary, {"size": 2}, execute=True))
    assert len(env.reads) == (2 if fault in {"duplicate", "truncated"} else 1)


@pytest.mark.parametrize("bound", ["_MAX_PAGES", "_MAX_ROWS", "_MAX_PAGE_BYTES", "_MAX_SECONDS"])
def test_count_limits_never_return_zero_or_partial_count(env, apiary, monkeypatch, bound):
    monkeypatch.setattr(workflow_run, bound, 0 if bound == "_MAX_SECONDS" else 1)
    rejected(env.run(*apiary, {"size": 2}, execute=True))
    assert len(env.reads) == (0 if bound == "_MAX_SECONDS" else 1)


@pytest.fixture
def people(env, monkeypatch):
    db = env.databases["contacts"] = env.database()
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE contacts (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, surname TEXT, phone TEXT, email TEXT,
            city TEXT, company TEXT, is_favorite INTEGER DEFAULT 0, updated_at TEXT,
            deleted_at TEXT, "groups" TEXT DEFAULT '[]', tags TEXT DEFAULT '[]'
        );
        CREATE TABLE relations (id INTEGER PRIMARY KEY, contact_id INTEGER, target_id INTEGER, type TEXT);
    """)
    db.executemany("INSERT INTO contacts (id, name) VALUES (?, ?)", [(i, f"Person {i}") for i in range(1, 11)])
    db.execute("INSERT INTO contacts (id, name, deleted_at) VALUES (11, 'PRIVATE', 'removed')")
    opened = []

    @contextmanager
    def database(root, *, migrate=False):
        assert root == env.context.root and not migrate
        opened.append(root)
        db.execute("PRAGMA query_only = ON")
        try:
            with db:
                db.execute("BEGIN")
                yield db
        finally:
            db.execute("PRAGMA query_only = OFF")

    # Synthetic host identity only. Keep the registered operation, projection,
    # domain reader and SQL intact. Never create or inspect a registration.
    monkeypatch.setattr(operations, "resolve_workspace", lambda root: root)
    monkeypatch.setattr(profiles, "require_registration", lambda root: {"profile_id": PROFILE})
    monkeypatch.setattr(modules, "ensure_module_enabled", lambda root, module: None)
    monkeypatch.setattr(contacts, "_read_database", database)
    return db, opened


def test_contacts_real_pages_ten_then_eleven_and_no_filter(env, people):
    db, opened = people
    plan, bindings = count_plan("builtin.contacts_list"), Bindings()
    env.approve(plan, bindings)
    assert env.run(plan, bindings, {"size": 5}, execute=True)["result"] == {"result": 10}
    assert len(opened) == 2
    db.execute("INSERT INTO contacts (id, name) VALUES (21, 'Fresh')")
    assert env.run(plan, bindings, {"size": 5}, execute=True)["result"] == {"result": 11}
    assert len(opened) == 5
    rejected(env.run(plan, Bindings(filters={"list": Predicate("eq", "id", 1)}), {}, execute=True))
    env.denied.add(("contacts", "record.list"))
    rejected(env.run(plan, bindings, {}, execute=True))
    assert len(opened) == 5 and not env.workers


@pytest.mark.parametrize("fault", ["changed_total", "false_end", "wrong_offset", "bad_more", "duplicate", "denied"])
def test_contacts_inconsistent_pages_and_revocation(env, people, monkeypatch, fault):
    plan, bindings = count_plan("builtin.contacts_list"), Bindings()
    env.approve(plan, bindings)
    original = contacts.page_contacts

    def page(*args, **kwargs):
        data = original(*args, **kwargs)
        if fault == "denied":
            env.context = replace(env.context, allowed_modules=frozenset())
        elif kwargs["offset"]:
            match fault:
                case "changed_total":
                    data["total"] += 1
                case "false_end":
                    data.update(next_offset=None, has_more=False)
                case "wrong_offset":
                    data["offset"] = 0
                case "bad_more":
                    data["has_more"] = 1
                case "duplicate":
                    data["items"][0]["id"] = 1
        return data

    monkeypatch.setattr(contacts, "page_contacts", page)
    rejected(env.run(plan, bindings, {"size": 3}, execute=True))
    assert len(people[1]) == (1 if fault == "denied" else 2)


def test_contacts_read_passes_only_linked_name(env, people):
    plan = workflow({"selected": INTEGER}, [step("read", "builtin.contacts_read"), step("label", "user.label")],
                    [link("trigger", "selected", "read", "contact_id"), link("read", "name", "label", "text")],
                    "label", "label")
    tool = env.tool("label", "text", "label", "return {'label': inputs['text'].upper()}", kind="Text", declared=TEXT)
    bindings = Bindings(tools={"label": tool})
    env.approve(plan, bindings)
    assert env.run(plan, bindings, {"selected": 3}, execute=True)["result"] == {"result": "PERSON 3"}
    assert env.calls == [("label", {"text": "Person 3"}, {"label": "PERSON 3"})]
    rejected(env.run(plan, bindings, {"selected": 11}, execute=True))
    assert len(env.workers) == 1
