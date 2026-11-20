"""Audit real Learning upgrades using locally archived, hash-pinned wheel bundles."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory


HISTORICAL = (
    "cerebro-0.3.0-learning-bundle-20261117-02",
    "cerebro-0.4.5-learning-2a1-qa-bundle-20261119-01",
    "cerebro-0.4.5-learning-2a2-bundle-20261120-02",
    "cerebro-0.4.5-learning-2b1-bundle-20261120-01",
    "cerebro-0.4.5-learning-2b2-bundle-20261120-01",
    "cerebro-0.4.5-learning-3a-bundle-20261120-01",
    "cerebro-0.4.5-learning-phase4-bundle-20261120-01",
    "cerebro-0.4.5-learning-phase5a-bundle-20261120-01",
)
ACTIVITY_AT = "2026-11-20T10:30:00+01:00"


def run(*args, cwd, returncode=0):
    env = {**os.environ, "HOME": str(cwd.parent / "home"), "PIP_CONFIG_FILE": os.devnull}
    for name in ("HERMES_SKILLS_DIR", "CEREBRO_SKILLS_DIR", "CEREBRO_HOME"):
        env.pop(name, None)
    result = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=120)
    if result.returncode != returncode:
        raise AssertionError(f"{args} returned {result.returncode}:\n{result.stdout}\n{result.stderr}")
    return result


def install_wheel(job):
    workspace, version, bundle = job
    wheel, = (bundle / "wheels").glob("cerebro_engine-*.whl")
    with wheel.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    venv = workspace.parent / f"engine-{version}"
    run(sys.executable, "-I", "-m", "venv", str(venv), cwd=workspace)
    python = str(venv / "bin/python")
    run(python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check", "install",
        "--no-index", "--require-hashes", "--find-links", str(bundle / "wheels"),
        "-r", str(bundle / "requirements.txt"), cwd=workspace)
    run(python, "-I", "-m", "pip", "check", cwd=workspace)
    print(f"{version}: {bundle.name} {digest}", flush=True)
    return python


def invoke(python, workspace, *args):
    result = json.loads(run(python, "-I", "-B", "-m", "cerebro", *args, cwd=workspace).stdout)
    assert result["status"] == "success", result
    return result


def read_database(path):
    return closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True))


def snapshot(connection):
    tables = connection.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'"
    )
    return {
        table: (tuple(col[1] for col in connection.execute(f'PRAGMA table_info("{table}")')),
                connection.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall())
        for table, in tables if table != "graph_outbox"
    }


def check_preserved(connection, before):
    for table, (columns, rows) in before.items():
        fields = ", ".join(f'"{column}"' for column in columns)
        current = connection.execute(f'SELECT {fields} FROM "{table}" ORDER BY rowid').fetchall()
        if table == "schema_migrations":
            current = current[:len(rows)]
        assert current == rows, table


def graph_nodes(workspace):
    path = workspace / ".cerebro/graph.sqlite3"
    if not path.exists():
        return []
    with read_database(path) as db:
        return db.execute("SELECT node_id, entity_uid, status FROM graph_nodes WHERE owner_module='learning' "
                          "ORDER BY node_id").fetchall()


def verify_schema(python, workspace, path, schema, before, nodes):
    status = invoke(python, workspace, "learning", "status", "--json")
    assert status["schema_version"] == schema and status["integrity"] == "ok", status
    with read_database(path) as db:
        check_preserved(db, before)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall() == [
            (step,) for step in range(1, schema + 1)
        ]
    assert graph_nodes(workspace) == nodes


def interrupt_migration(python, workspace):
    # The installed candidate executes all actual v8 DDL and ledger writes.
    # Kill the process at commit with a small cache to force a rollback journal.
    child = """
import os
from pathlib import Path
import signal
import sqlite3

from cerebro.core.modules import install_module
from cerebro.modules.learning import storage

class InterruptedConnection(sqlite3.Connection):
    def commit(self):
        if self.in_transaction and self.execute("PRAGMA user_version").fetchone()[0] == 8:
            os.kill(os.getpid(), signal.SIGKILL)
        return super().commit()

connect = sqlite3.connect
def injected_connect(*args, **kwargs):
    db = connect(*args, **kwargs, factory=InterruptedConnection)
    db.execute("PRAGMA cache_size=1")
    return db

storage.sqlite3.connect = injected_connect
install_module(Path.cwd(), "learning")
"""
    run(python, "-I", "-B", "-c", child, cwd=workspace, returncode=-signal.SIGKILL)
    manifest = workspace / ".cerebro/modules/learning/module.json"
    assert json.loads(manifest.read_bytes())["state"] == "installing"
    assert (manifest.parent.parent / "learning.disabled").is_file()
    path = workspace / ".cerebro/learning/learning.sqlite3"
    assert path.with_name(path.name + "-journal").is_file()
    try:
        with read_database(path) as db:
            db.execute("PRAGMA user_version").fetchone()
    except sqlite3.OperationalError as exc:
        assert exc.sqlite_errorcode == sqlite3.SQLITE_READONLY_ROLLBACK, exc
    else:
        raise AssertionError("Interrupted migration did not leave a hot journal.")


def verify_direct_upgrade(python, workspace, path, schema):
    with read_database(path) as db:
        before = snapshot(db)
    nodes = graph_nodes(workspace)
    # Keep the original registrations and absolute paths valid in the trial.
    # The holding directory and both copies are inside the disposable audit root.
    with TemporaryDirectory(dir=workspace.parent) as holding:
        saved = Path(holding) / "historical"
        workspace.rename(saved)
        try:
            shutil.copytree(saved, workspace)
            if schema == 7:
                interrupt_migration(python, workspace)
            install = invoke(python, workspace, "modules", "install", "learning")
            assert install["schema_upgrade"] == {"from": schema, "to": 8, "applied": schema != 8}, install
            verify_schema(python, workspace, path, 8, before, nodes)
            assert not path.with_name(path.name + "-journal").exists()
        finally:
            if workspace.exists():
                workspace.rename(Path(holding) / "trial")
            saved.rename(workspace)
    print(f"Candidate direct upgrade from historical v{schema} verified.", flush=True)
    if schema == 7:
        print("Candidate retry recovered a SIGKILL during its active v7→v8 migration.", flush=True)


def verify_downgrade_rejection(python, workspace):
    def workspace_snapshot():
        return {file.relative_to(workspace): file.read_bytes() for file in workspace.rglob("*") if file.is_file()}

    before = workspace_snapshot()
    result = run(python, "-I", "-B", "-m", "cerebro", "modules", "install", "learning",
                 cwd=workspace, returncode=1)
    assert not result.stdout
    error = json.loads(result.stderr)
    assert error["code"] == "unsupported_learning_schema", error
    assert workspace_snapshot() == before


def populate(python, workspace, version, ids):
    def learning(*args):
        return invoke(python, workspace, "learning", *args)["data"]

    if version == 2:
        ids["concept"] = learning("concepts", "create", "MQTT")["id"]
        ids["trashed"] = learning("concepts", "create", "Retained concept")["id"]
        learning("concepts", "delete", ids["trashed"], "--yes")
    if version == 3:
        learning("concepts", "update", ids["concept"], "--source-kind", "imported", "--source-ref", "audit:historical")
        revision = learning("concepts", "show", ids["concept"])["content_revision"]
        learning("concepts", "verify", ids["concept"], "--expected-revision", str(revision), "--verifier", "Audit")
        learning("concepts", "update", ids["concept"], "--description", "Published protocol")
        revision = learning("concepts", "show", ids["concept"])["content_revision"]
        learning("concepts", "verify", ids["concept"], "--expected-revision", str(revision), "--verifier", "Audit")
    if version == 4:
        ids["parent"] = learning("areas", "create", "Programming")["id"]
        ids["area"] = learning("areas", "create", "Messaging", "--parent", ids["parent"])["id"]
        area = learning("areas", "create", "Retained area", "--parent", ids["parent"])["id"]
        learning("areas", "delete", area, "--yes")
        ids["removed_area"] = learning("areas", "create", "Retained membership", "--parent", ids["parent"])["id"]
    if version == 5:
        learning("concepts", "add-area", ids["concept"], ids["area"])
        learning("concepts", "add-area", ids["concept"], ids["removed_area"])
        learning("concepts", "remove-area", ids["concept"], ids["removed_area"])
    if version == 6:
        for status in ("learning", "practicing", "not_started", "learning"):
            learning("progress", "set", ids["concept"], status)
    if version == 7:
        ids["session"] = learning("sessions", "create", "MQTT practice", "--at", ACTIVITY_AT,
                                  "--duration-minutes", "15")["id"]
        learning("sessions", "add-concept", ids["session"], ids["concept"])
        ids["removed_session"] = learning("sessions", "create", "Retained session", "--at", ACTIVITY_AT)["id"]
        learning("sessions", "add-concept", ids["removed_session"], ids["concept"])
        learning("sessions", "remove-concept", ids["removed_session"], ids["concept"])
        learning("sessions", "delete", ids["removed_session"], "--yes")
    if version == 8:
        for name, session in (("MQTT task", ids["session"]), ("Retained evidence", ids["session"])):
            evidence = learning("evidence", "create", name, "--type", "practical_task", "--at", ACTIVITY_AT,
                                "--session", session)["id"]
            learning("evidence", "add-concept", evidence, ids["concept"])
            if name == "Retained evidence":
                learning("evidence", "remove-concept", evidence, ids["concept"])
                learning("evidence", "delete", evidence, "--yes")


def audit(workspace, runtimes):
    path = workspace / ".cerebro/learning/learning.sqlite3"
    ids = {}
    final = runtimes[-1]
    for schema, python in enumerate(runtimes[:-1], start=1):
        nodes = graph_nodes(workspace)
        before = {}
        if path.exists():
            with read_database(path) as db:
                before = snapshot(db)
        install = invoke(python, workspace, "modules", "install", "learning", "--yes")
        if "schema_upgrade" in install:
            assert install["schema_upgrade"] == {"from": schema - 1, "to": schema, "applied": True}, install
        verify_schema(python, workspace, path, schema, before, nodes)
        populate(python, workspace, schema, ids)
        if schema >= 2:
            assert len(graph_nodes(workspace)) == 2
        print(f"Historical schema v{schema}: integrity and preservation verified.", flush=True)
        verify_direct_upgrade(final, workspace, path, schema)
        if schema == len(HISTORICAL):
            verify_downgrade_rejection(runtimes[-3], workspace)
            print("Historical v7 engine rejected populated v8 without writes.", flush=True)
    before = path.read_bytes()
    reinstall = invoke(final, workspace, "modules", "install", "learning")
    assert reinstall["schema_upgrade"] == {"from": 8, "to": 8, "applied": False}
    assert path.read_bytes() == before
    result = invoke(final, workspace, "learning", "context", ids["concept"])
    context = result["data"]
    assert context["concept"]["id"] == ids["concept"], context
    assert context["progress"]["status"] == "learning", context
    assert [row["id"] for row in context["areas"]["items"]] == [ids["area"]], context
    assert [row["id"] for row in context["sessions"]["items"]] == [ids["session"]], context
    assert [row["title"] for row in context["evidence"]["items"]] == ["MQTT task"], context
    print("Candidate Context and byte-identical reinstall verified.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path, help="Final bundle directory, with wheels and pinned requirements")
    parser.add_argument("--archives", type=Path, default=Path("dist/history"))
    args = parser.parse_args()
    bundles = [*(args.archives / name for name in HISTORICAL), args.candidate]
    with TemporaryDirectory(prefix="cerebro-learning-audit-") as temporary:
        root = Path(temporary)
        workspace = root / "workspace"
        workspace.mkdir(mode=0o700)
        (root / "home").mkdir(mode=0o700)
        jobs = [(workspace, index, bundle.resolve()) for index, bundle in enumerate(bundles, start=1)]
        with ThreadPoolExecutor(max_workers=3) as executor:
            runtimes = list(executor.map(install_wheel, jobs))
        audit(workspace, runtimes)


if __name__ == "__main__":
    main()
