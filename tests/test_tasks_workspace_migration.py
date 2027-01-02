"""Public Tasks migration on disposable historical storage."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from test_next_cli import invoke, success

from cerebro.mutation import _fingerprint


# Frozen at 6932ea70. The current installer and schema must not define this fixture.
_OUTBOX_REVISION = (
    "INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) "
    "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision;"
)
_V1_SCHEMA = {
    "tasks_metadata": "CREATE TABLE tasks_metadata (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
                      "database_id TEXT NOT NULL, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, "
                      "owner_uid INTEGER NOT NULL)",
    "tasks": "CREATE TABLE tasks (id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL CHECK (title <> ''), "
             "description TEXT, priority TEXT NOT NULL CHECK (priority IN ('low', 'normal', 'high')), "
             "activity_key TEXT, due_at TEXT, started_at TEXT, completed_at TEXT, created_at TEXT NOT NULL, "
             "updated_at TEXT NOT NULL, deleted_at TEXT, CHECK (completed_at >= started_at))",
    "tasks_visible_page": "CREATE INDEX tasks_visible_page ON tasks(created_at DESC, id) WHERE deleted_at IS NULL",
    "tasks_active_page": "CREATE INDEX tasks_active_page ON tasks(created_at DESC, id) "
                         "WHERE deleted_at IS NULL AND completed_at IS NULL",
    "tasks_finished_page": "CREATE INDEX tasks_finished_page ON tasks(created_at DESC, id) "
                           "WHERE deleted_at IS NULL AND completed_at IS NOT NULL",
    "tasks_trash_page": "CREATE INDEX tasks_trash_page ON tasks(created_at DESC, id) WHERE deleted_at IS NOT NULL",
    "tasks_completion": "CREATE INDEX tasks_completion ON tasks(completed_at) "
                        "WHERE deleted_at IS NULL AND completed_at IS NOT NULL",
    "tasks_activity": "CREATE INDEX tasks_activity ON tasks(activity_key, completed_at) WHERE deleted_at IS NULL",
    "tasks_identity_immutable": "CREATE TRIGGER tasks_identity_immutable BEFORE UPDATE OF id, created_at ON tasks "
                                "WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at "
                                "BEGIN SELECT RAISE(ABORT, 'Task identity and creation time are immutable'); END",
    "tasks_no_delete": "CREATE TRIGGER tasks_no_delete BEFORE DELETE ON tasks "
                       "BEGIN SELECT RAISE(ABORT, 'Use task soft deletion'); END",
    "graph_outbox": "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES tasks(id), "
                    "revision TEXT NOT NULL)",
    "tasks_graph_insert": f"CREATE TRIGGER tasks_graph_insert AFTER INSERT ON tasks BEGIN {_OUTBOX_REVISION} END",
    "tasks_graph_update": f"CREATE TRIGGER tasks_graph_update AFTER UPDATE ON tasks BEGIN {_OUTBOX_REVISION} END",
}


def _schema1_workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    workspace = json.loads(success(None, "init", "--yes", "--json"))["workspace"]
    success(None, "-d", str(root), "tasks", "create", "--title", "Historical task",
            "--due-at", "2024-02-29T12:30:00+01:00", "--json")

    # Keep the public CLI's database identity, task and matching Graph node.
    # Rebuild only the disposable fixture using the original v1 columns and DDL.
    database = root / ".cerebro/tasks/tasks.sqlite3"
    seed = database.rename(tmp_path / "seed.sqlite3")
    with closing(sqlite3.connect(seed)) as source:
        metadata, = source.execute("SELECT singleton, database_id, profile_id, workspace_root, owner_uid "
                                   "FROM tasks_metadata")
        task, = source.execute("SELECT id, title, description, priority, activity_key, due_at, started_at, "
                               "completed_at, created_at, updated_at, deleted_at FROM tasks")
        assert source.execute("SELECT * FROM graph_outbox").fetchall() == []
    with closing(sqlite3.connect(database)) as db, db:
        for name, statement in _V1_SCHEMA.items():
            db.execute(statement)
            if name == "tasks_metadata":
                db.execute("INSERT INTO tasks_metadata VALUES (?, ?, ?, ?, ?)", metadata)
            elif name == "tasks":
                # Load the already synchronized row before installing the outbox triggers.
                db.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", task)
        db.execute("PRAGMA user_version=1")
    database.chmod(0o600)
    with closing(sqlite3.connect(root / ".cerebro/graph.sqlite3")) as graph, graph:
        registration = graph.execute("UPDATE graph_modules SET module_schema_version=1 WHERE module_name='tasks'")
        assert registration.rowcount == 1
    return root, workspace


def test_schema1_tasks_migration_preview_is_read_only(tmp_path, monkeypatch):
    root, workspace = _schema1_workspace(tmp_path, monkeypatch)
    paths = (root, Path.home(), Path(os.environ["XDG_STATE_HOME"]))
    before = tuple(_fingerprint(path) for path in paths)
    code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "tasks",
                                  "--preview", "--json")
    assert tuple(_fingerprint(path) for path in paths) == before
    assert code == 0, (stdout, stderr)
    result = json.loads(stdout)
    assert result["status"] == "success"
    preview = result["preview"]
    assert (preview["root"], preview["profile_id"]) == (str(root), workspace["profile_id"])
    assert (preview["module"], preview["source_schema"], preview["target_schema"]) == ("tasks", 1, 2)
    assert preview["task_count"] == 1
    assert preview["blockers"] == []


def test_owner_confirmed_tasks_v1_migration_preserves_deadline_and_is_idempotent(tmp_path, monkeypatch):
    import pty
    import select
    import subprocess
    import sys

    from cli_terminal import ENTRY, QUESTION, terminal_run
    from cerebro import recovery_snapshots, workspace_recovery
    from cerebro.recovery_storage import RecoveryStorage

    root, workspace = _schema1_workspace(tmp_path, monkeypatch)
    identity = workspace["profile_id"]
    selected = ("-d", str(root))
    migrate = (*selected, "workspace", "migrate", "--module", "tasks", "--json")
    source_root = str(Path(__file__).resolve().parents[1])
    pythonpath = os.pathsep.join(filter(None, (source_root, os.environ.get("PYTHONPATH"))))
    env = {**os.environ, "PYTHONPATH": pythonpath, "NO_COLOR": "1"}

    def stored(path):
        private = path / ".cerebro"
        with closing(sqlite3.connect((private / "tasks/tasks.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            version = db.execute("PRAGMA user_version").fetchone()[0]
            metadata, = db.execute("SELECT * FROM tasks_metadata")
            task, = db.execute("SELECT * FROM tasks")
            assert db.execute("SELECT * FROM graph_outbox").fetchall() == []
        with closing(sqlite3.connect((private / "graph.sqlite3").as_uri() + "?mode=ro", uri=True)) as graph:
            registration, = graph.execute(
                "SELECT module_schema_version, status, registered_at FROM graph_modules WHERE module_name='tasks'"
            )
            node, = graph.execute("SELECT * FROM graph_nodes WHERE owner_module='tasks'")
        return version, dict(metadata), dict(task), registration, node

    original = stored(root)
    version, metadata, task, registration, node = original
    assert version == 1 and registration[:2] == (1, "installed")
    assert task["due_at"] == "2024-02-29T11:30:00.000000Z" and "due_date" not in task
    preview = json.loads(success(None, *migrate, "--preview"))["preview"]

    # Capture an early CLI rejection as well as a live question on the real input PTY.
    master, slave = pty.openpty()
    try:
        with subprocess.Popen([sys.executable, "-c", ENTRY, *migrate], cwd=root, env=env, stdin=slave,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
            try:
                prompt = b""
                while not prompt.endswith(QUESTION.encode()):
                    ready, _, _ = select.select([master, child.stdout, child.stderr], [], [], 90)
                    assert ready, "Timed out waiting for the Tasks migration decision"
                    if master not in ready:
                        break
                    prompt += os.read(master, 8192)
                if prompt.endswith(QUESTION.encode()):
                    assert prompt.count(QUESTION.encode()) == 1
                    assert f"Workspace {root} [{identity}]".encode() in prompt
                    assert b"Tasks" in prompt and b"1 to 2" in prompt
                    assert preview["source_fingerprint"].encode() in prompt
                    os.write(master, b"yes\n")
                stdout, stderr = child.communicate(timeout=180)
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        os.close(master)
        os.close(slave)
    assert child.returncode == 0 and not stderr, (stdout, stderr)
    assert prompt.endswith(QUESTION.encode())
    result = json.loads(stdout)
    assert result["status"] == "success" and result["migration"]["ready"] is True

    history = recovery_snapshots.generations(identity)
    assert not history["invalid"]
    generations = {record["manifest"]["generation_id"]: record for record in history["valid"]}
    backup = result["backup"]
    source = generations[backup["generation_id"]]
    assert source["state"]["databases"]["tasks"]["schema_version"] == 1
    assert source["manifest"]["workspace_path"] == str(root)
    published = generations[result["recovery"]["generation_id"]]
    assert published["state"]["databases"]["tasks"]["schema_version"] == 2
    stage = tmp_path / "inspection"
    stage.mkdir(mode=0o700)
    directory = RecoveryStorage().root / identity / "generations" / backup["generation_id"]
    saved, digest = workspace_recovery._stage_backup(directory, stage)
    assert digest == backup["archive_sha256"] == source["manifest"]["archive_sha256"]
    assert stored(saved) == original

    reopened, _ = terminal_run(root, *selected, "tasks", "get", task["id"], "--json", env=env)
    assert reopened.returncode == 0, reopened.stderr
    record = json.loads(reopened.stdout)["data"]
    assert record["due_date"] is None
    assert {key: record[key] for key in task} == task
    assert stored(root) == (2, metadata, task | {"due_date": None}, (2, "installed", registration[2]), node)

    paths = (root, Path.home(), Path(os.environ["XDG_STATE_HOME"]))
    before = tuple(_fingerprint(path) for path in paths)
    replay = json.loads(success(None, *migrate))
    assert replay["status"] == "success" and replay["migration"]["changed"] is False
    assert "backup" not in replay and "recovery" not in replay
    assert tuple(_fingerprint(path) for path in paths) == before


_MIGRATE = ("workspace", "migrate", "--module", "tasks")
_TASKS_DB = Path(".cerebro/tasks/tasks.sqlite3")


def _evidence(root):
    return tuple(_fingerprint(path) for path in (root, Path.home(), Path(os.environ["XDG_STATE_HOME"])))


def _refused(result, expected):
    code, stdout, stderr = result
    assert code == 1 and not stdout, result
    error = json.loads(stderr)
    assert (error["status"], error["code"]) == ("error", expected), error
    return error


def _terminal_apply(root, answer="yes", during=None):
    """Keep injected faults in process while the real CLI reads its decision from a PTY."""
    from concurrent.futures import ThreadPoolExecutor
    import select
    import sys
    from unittest.mock import patch

    from cli_terminal import QUESTION
    from test_next_cli import run_command
    from cerebro import next_cli

    master, slave = os.openpty()

    def respond():
        prompt = b""
        try:
            while not prompt.endswith(QUESTION.encode()):
                assert select.select([master], [], [], 60)[0], "Missing local migration prompt"
                prompt += os.read(master, 8192)
            assert prompt.count(QUESTION.encode()) == 1 and str(root).encode() in prompt and b"Tasks" in prompt
            if during:
                during()
            os.write(master, (answer + "\n").encode())
        except BaseException:
            os.write(master, b"\n")
            raise

    def command():
        with os.fdopen(slave, "r") as terminal, patch.object(sys, "stdin", terminal):
            next_cli.main(None, ["-d", str(root), *_MIGRATE, "--json"])

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            response = pool.submit(respond)
            result = run_command(command)
            response.result()
            return result
    finally:
        os.close(master)


def _invalid_source(tmp_path, monkeypatch, statement, expected):
    root, _ = _schema1_workspace(tmp_path, monkeypatch)
    with closing(sqlite3.connect(root / _TASKS_DB)) as db, db:
        db.execute(statement)
    before = _evidence(root)
    for options in (("--preview",), ()):
        _refused(invoke(None, *_MIGRATE, *options, "--json"), expected)
        assert _evidence(root) == before


def test_tasks_migration_rejects_foreign_binding(tmp_path, monkeypatch):
    _invalid_source(tmp_path, monkeypatch, "UPDATE tasks_metadata SET workspace_root=workspace_root || '/other'",
                    "tasks_profile_mismatch")


def test_tasks_migration_rejects_modified_v1(tmp_path, monkeypatch):
    _invalid_source(tmp_path, monkeypatch, "CREATE INDEX unexpected ON tasks(title)", "invalid_tasks_schema")


def test_tasks_migration_rejects_unknown_version(tmp_path, monkeypatch):
    _invalid_source(tmp_path, monkeypatch, "PRAGMA user_version=99", "tasks_schema_unsupported")


def test_tasks_migration_denies_transport_even_with_write_grant(tmp_path, monkeypatch):
    from unittest.mock import patch
    from cerebro.core.access import invocation_scope
    from cerebro.modules.tasks import migration

    root, workspace = _schema1_workspace(tmp_path, monkeypatch)
    before = _evidence(root)
    with invocation_scope({"tasks"}, {"read", "write"}), \
            patch.object(migration, "preview_migration", wraps=migration.preview_migration) as inspect:
        for options in (("--preview",), ()):
            error = _refused(invoke(None, *_MIGRATE, *options, "--json"), "not_authorized")
            assert workspace["profile_id"] not in json.dumps(error) and "preview" not in error
        inspect.assert_not_called()
    assert _evidence(root) == before


def test_tasks_migration_refuses_piped_yes_and_honors_cancellation(tmp_path, monkeypatch):
    root, _ = _schema1_workspace(tmp_path, monkeypatch)
    before = _evidence(root)
    _refused(invoke(None, *_MIGRATE, "--json", stdin="yes\n"), "confirmation_required")
    assert _evidence(root) == before
    code, stdout, stderr = _terminal_apply(root, answer="no")
    assert code == 0 and not stderr and json.loads(stdout) == {"status": "cancelled"}
    assert _evidence(root) == before


def test_tasks_migration_rejects_changed_source_at_confirmation(tmp_path, monkeypatch):
    root, _ = _schema1_workspace(tmp_path, monkeypatch)
    preview = json.loads(success(None, *_MIGRATE, "--preview", "--json"))["preview"]
    changed = []

    def edit():
        assert _fingerprint(root) == preview["source_fingerprint"]
        with closing(sqlite3.connect(root / _TASKS_DB)) as db, db:
            assert db.execute("UPDATE tasks SET title='Concurrent edit'").rowcount == 1
        changed.append(_evidence(root))

    _refused(_terminal_apply(root, during=edit), "confirmation_required")
    assert changed == [_evidence(root)] and changed[0][0] != preview["source_fingerprint"]


def test_tasks_v1_init_enable_and_read_do_not_migrate(tmp_path, monkeypatch):
    root, _ = _schema1_workspace(tmp_path, monkeypatch)
    with closing(sqlite3.connect(root / _TASKS_DB)) as db:
        identifier, = db.execute("SELECT id FROM tasks").fetchone()
    before = _evidence(root)
    for args, expected in (
        (("init", "--yes"), "migration_required"),
        (("workspace", "initialize", "--yes"), "migration_required"),
        (("modules", "enable", "tasks"), "workspace_initialization_incomplete"),
        (("tasks", "get", identifier), "workspace_initialization_incomplete"),
    ):
        _refused(invoke(None, *args, "--json"), expected)
        assert _evidence(root) == before, args


def test_tasks_migration_requires_verified_backup(tmp_path, monkeypatch):
    from unittest.mock import patch
    from cerebro import recovery_snapshots, workspace_recovery
    from cerebro.modules.tasks import migration

    root, _ = _schema1_workspace(tmp_path, monkeypatch)
    before = _evidence(root)
    failure = workspace_recovery.RecoveryError("Synthetic pre-change backup failure")
    with patch.object(recovery_snapshots, "_snapshot_locked", side_effect=failure) as backup, \
            patch.object(migration, "before_change", wraps=migration.before_change) as prepare:
        _refused(_terminal_apply(root), "backup_required")
        backup.assert_called_once()
        assert backup.call_args.args == (root,) and backup.call_args.kwargs["include_pending"] is False
        prepare.assert_not_called()
    assert _evidence(root) == before


def _retained(root, tasks_version=1, graph_version=1):
    """Compare all old columns, outbox tokens and Graph identities across both commits."""
    with closing(sqlite3.connect((root / _TASKS_DB).as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (tasks_version,)
        metadata, = db.execute("SELECT * FROM tasks_metadata")
        pending = db.execute("SELECT * FROM graph_outbox ORDER BY entity_uid").fetchall()
        db.row_factory = sqlite3.Row
        tasks = [dict(row) for row in db.execute("SELECT * FROM tasks ORDER BY id")]
        for task in tasks:
            if tasks_version == 2:
                assert task.pop("due_date") is None
            else:
                assert "due_date" not in task
    with closing(sqlite3.connect((root / ".cerebro/graph.sqlite3").as_uri() + "?mode=ro", uri=True)) as graph:
        version, status, registered = graph.execute(
            "SELECT module_schema_version, status, registered_at FROM graph_modules WHERE module_name='tasks'"
        ).fetchone()
        assert (version, status) == (graph_version, "installed")
        nodes = graph.execute("SELECT * FROM graph_nodes ORDER BY node_id").fetchall()
        edges = graph.execute("SELECT * FROM graph_relationships ORDER BY relationship_uid").fetchall()
    return metadata, tasks, pending, registered, nodes, edges


def _check_v1_backup(root, identity, original, stage):
    from cerebro import recovery_snapshots, workspace_recovery
    from cerebro.recovery_storage import RecoveryStorage

    history = recovery_snapshots.generations(identity)
    assert not history["invalid"]
    source, = [item["manifest"] for item in history["valid"]
               if item["state"]["databases"].get("tasks", {}).get("schema_version") == 1]
    assert (source["workspace_id"], source["workspace_path"]) == (identity, str(root))
    stage.mkdir(mode=0o700)
    directory = RecoveryStorage().root / identity / "generations" / source["generation_id"]
    saved, digest = workspace_recovery._stage_backup(directory, stage)
    assert digest == source["archive_sha256"] and _retained(saved) == original
    return source["generation_id"]


def test_tasks_migration_rolls_back_before_source_commit(tmp_path, monkeypatch):
    from unittest.mock import patch
    from cerebro.modules.tasks import migration
    from cerebro.mutation import current_scope
    from cerebro.recovery_storage import RecoveryStorage

    root, workspace = _schema1_workspace(tmp_path, monkeypatch)
    before, original = _fingerprint(root), _retained(root)
    convert = migration._convert_v1

    def interrupt(db, binding, plan):
        convert(db, binding, plan)
        assert db.in_transaction and db.execute("PRAGMA user_version").fetchone() == (2,)
        assert db.execute("SELECT due_date FROM tasks").fetchall() == [(None,)]
        scope = current_scope()
        assert scope.pending is not None and scope.catalog.pending() == scope.pending
        raise sqlite3.OperationalError("Synthetic failure before Tasks commit")

    with patch.object(migration, "_convert_v1", side_effect=interrupt) as fault:
        _refused(_terminal_apply(root), "tasks_database_error")
        fault.assert_called_once()
    assert _fingerprint(root) == before and _retained(root) == original
    with RecoveryStorage().workspace(workspace["profile_id"]) as catalog:
        assert catalog.pending() is None
    _check_v1_backup(root, workspace["profile_id"], original, tmp_path / "rollback-backup")


def _add_linked_trash(root):
    from uuid import uuid4

    task_id, node_id = str(uuid4()), uuid4().hex
    stamp = "2024-03-01T08:00:00.000000Z"
    with closing(sqlite3.connect(root / _TASKS_DB)) as db, db:
        # The v1 insert trigger leaves a real revision awaiting delivery.
        db.execute("INSERT INTO tasks (id,title,priority,started_at,completed_at,created_at,updated_at,deleted_at) "
                   "VALUES (?, 'Retired', 'high', ?, ?, ?, ?, ?)", (task_id, stamp, stamp, stamp, stamp, stamp))
    with closing(sqlite3.connect(root / ".cerebro/graph.sqlite3")) as graph, graph:
        first, = graph.execute("SELECT node_id FROM graph_nodes WHERE owner_module='tasks'").fetchone()
        graph.execute("INSERT INTO graph_nodes VALUES (?, 'tasks', 'task', ?, 'soft_deleted', NULL, ?, ?, ?)",
                      (node_id, task_id, stamp, stamp, stamp))
        graph.execute("INSERT INTO graph_relationships VALUES (?, ?, ?, 'RELATED_TO', 'active', ?, ?, NULL)",
                      (uuid4().hex, *sorted((first, node_id)), stamp, stamp))


def _interrupt_registration(root, original):
    from unittest.mock import patch
    from cerebro.modules.tasks import migration

    def interrupt(target, definitions, *, apply, module_version):
        assert target == root and definitions == {} and apply and module_version == ("tasks", 2)
        assert _retained(root, 2, 1) == original
        raise sqlite3.OperationalError("Synthetic Graph registration failure")

    with patch.object(migration, "prepare_owned_types", side_effect=interrupt) as fault:
        error = _refused(_terminal_apply(root), "mutation_partial_commit")
        fault.assert_called_once()
    assert error["original_code"] == "tasks_registration_pending" and error["source_schema_committed"] is True
    assert error["recovery_published"] is True and _retained(root, 2, 1) == original
    return error["backup_generation_id"]


def test_tasks_migration_rejects_drift_before_graph_resume(tmp_path, monkeypatch):
    from unittest.mock import patch
    from cerebro.modules.tasks import migration

    root, _ = _schema1_workspace(tmp_path, monkeypatch)
    _interrupt_registration(root, _retained(root))
    with closing(sqlite3.connect(root / _TASKS_DB)) as db, db:
        assert db.execute("UPDATE tasks SET title='Changed after interruption'").rowcount == 1
    before = _evidence(root)
    with patch.object(migration, "prepare_owned_types", wraps=migration.prepare_owned_types) as reconcile:
        _refused(_terminal_apply(root), "migration_source_mismatch")
        reconcile.assert_not_called()
    assert _evidence(root) == before


def test_tasks_migration_resumes_graph_only_and_retains_history(tmp_path, monkeypatch):
    from unittest.mock import patch
    from cerebro.modules.tasks import migration

    root, workspace = _schema1_workspace(tmp_path, monkeypatch)
    _add_linked_trash(root)
    original = _retained(root)
    _, rows, pending, _, nodes, edges = original
    deleted, = [row for row in rows if row["deleted_at"]]
    node_ids = {node[0] for node in nodes if node[1] == "tasks"}
    assert len(rows) == len(node_ids) == 2 and len(pending) == 1
    assert any(set(edge[1:3]) == node_ids and edge[3] == "RELATED_TO" for edge in edges)
    assert pending[0][0] == deleted["id"] and pending[0][1] and deleted["completed_at"]
    backup_id = _interrupt_registration(root, original)
    before = _evidence(root)
    status = json.loads(success(None, "workspace", "status", "--json"))["workspace"]["initialization"]
    assert not status["ready"] and status["module_errors"]["tasks"] == "tasks_registration_pending"
    _refused(invoke(None, "tasks", "list", "--json"), "workspace_initialization_incomplete")
    plan = json.loads(success(None, *_MIGRATE, "--preview", "--json"))["preview"]
    assert plan["resume"] is True and plan["source_schema"] == 2 and not plan["blockers"]
    assert _evidence(root) == before

    with patch.object(migration, "_convert_v1", wraps=migration._convert_v1) as convert, \
            patch.object(migration, "_compare_source", wraps=migration._compare_source) as verify:
        code, stdout, stderr = _terminal_apply(root)
        verify.assert_called_once()
        convert.assert_not_called()
    assert code == 0 and not stderr, (stdout, stderr)
    result = json.loads(stdout)
    assert result["status"] == "success" and result["migration"]["ready"] is True
    assert _retained(root, 2, 2) == original
    source = _check_v1_backup(root, workspace["profile_id"], original, tmp_path / "resume-backup")
    assert source == backup_id


def test_tasks_migration_publication_failure_requires_reprotect(tmp_path, monkeypatch):
    from unittest.mock import patch
    from cerebro import recovery_snapshots, workspace_recovery
    from cerebro.recovery_storage import RecoveryStorage

    root, workspace = _schema1_workspace(tmp_path, monkeypatch)
    identity, original = workspace["profile_id"], _retained(root)
    snapshot = recovery_snapshots._snapshot_locked
    failures = []

    def publish(target, **options):
        pending = options["catalog"].pending()
        if pending is None:
            return snapshot(target, **options)
        assert target == root and pending.phase == "source_committed"
        assert pending.generation_id == options["generation_id"] and _retained(root, 2, 2) == original
        failures.append(pending)
        raise workspace_recovery.RecoveryError("Synthetic Tasks publication failure")

    with patch.object(recovery_snapshots, "_snapshot_locked", side_effect=publish) as fault:
        error = _refused(_terminal_apply(root), "recovery_publication_failed")
        assert fault.call_count == 2
    pending, = failures
    assert error["domain_changes_may_be_committed"] is True and "migration" not in error
    assert error["recovery_error"] == "Synthetic Tasks publication failure" and "generation_id" not in error
    storage = RecoveryStorage()
    with storage.workspace(identity) as catalog:
        assert catalog.pending() == pending
    before = _evidence(root)
    _refused(invoke(None, *_MIGRATE, "--json"), "recovery_pending")
    _refused(invoke(None, "tasks", "create", "--title", "Blocked", "--json"), "recovery_pending")
    assert _evidence(root) == before
    protected = json.loads(success(None, "recovery", "reprotect", "--workspace", str(root), "--json"))
    assert protected["workspace_id"] == identity
    with storage.workspace(identity) as catalog:
        assert catalog.pending() is None
    history = recovery_snapshots.generations(identity)["valid"]
    current, = [item for item in history if item["manifest"]["generation_id"] == protected["generation_id"]]
    assert current["state"]["databases"]["tasks"]["schema_version"] == 2
    assert all(item["manifest"]["generation_id"] != pending.generation_id for item in history)
    assert _retained(root, 2, 2) == original
    _check_v1_backup(root, identity, original, tmp_path / "reprotected-backup")
    before = _evidence(root)
    assert json.loads(success(None, *_MIGRATE, "--json"))["migration"]["changed"] is False
    assert _evidence(root) == before


def test_tasks_migration_refuses_incomplete_shared_recovery(tmp_path, monkeypatch):
    from unittest.mock import patch
    from cerebro.application.definitions.record_recovery import _initialize_record_checkpoint
    from cerebro.modules.tasks import migration
    from cerebro.recovery_storage import RecoveryStorage

    root, workspace = _schema1_workspace(tmp_path, monkeypatch)
    _initialize_record_checkpoint(RecoveryStorage(), workspace["profile_id"], approved=True)
    before = _evidence(root)
    blocker = "shared_recovery_requires_complete_source"
    with patch.object(migration, "_protect_source", wraps=migration._protect_source) as protect:
        plan = json.loads(success(None, *_MIGRATE, "--preview", "--json"))["preview"]
        assert blocker in plan["blockers"]
        error = _refused(invoke(None, *_MIGRATE, "--json"), "migration_blocked")
        assert blocker in error["blockers"]
        protect.assert_not_called()
    assert _evidence(root) == before
