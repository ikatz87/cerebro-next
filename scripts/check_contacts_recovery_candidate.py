#!/usr/bin/env python3
"""Check actual schema-8 recovery and application boundaries in disposable installs.

Use a trusted A5 DIST-1 baseline and a new DIST-1 candidate. This is local
verification, not independent acceptance. No source-checkout imports are used.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(root):
    return {str(path.relative_to(root)): (path.stat().st_mode, digest(path))
            for path in root.rglob("*") if path.is_file()}


def database_snapshot(path):
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        objects = db.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall()
        tables = {}
        for kind, name, _ in objects:
            if kind == "table":
                quoted = '"' + name.replace('"', '""') + '"'
                tables[name] = sorted(db.execute(f"SELECT * FROM {quoted}").fetchall(), key=repr)
        return objects, tables


def verify(bundle, checksum, previous, previous_checksum):
    with tempfile.TemporaryDirectory(prefix="cerebro-a60-r1-recovery-") as temporary:
        root = Path(temporary)
        environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        for key in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
            location = root / key.lower()
            location.mkdir(mode=0o700)
            environment[key] = str(location)
        for key in ("PYTHONPATH", "HERMES_HOME", "HERMES_SKILLS_DIR"):
            environment.pop(key, None)

        def run(*arguments, success=True, answer=""):
            result = subprocess.run(list(map(str, arguments)), cwd=root, env=environment,
                                    input=answer, text=True, capture_output=True, timeout=180)
            assert (result.returncode == 0) == success, (arguments, result.stdout, result.stderr)
            if not success:
                return result.stderr
            return json.loads(result.stdout)

        prefix = root / "installation"
        launcher = prefix / "bin/cerebro-next"
        manager = prefix / "bin/cerebro-next-manage"
        workspace = root / "workspace"
        database = workspace / ".cerebro/contacts/contacts.sqlite3"

        def cli(*arguments, **options):
            return run(launcher, "-d", workspace, *arguments, "--json", **options)

        def recovery(operation, backup, *options):
            return run(prefix / "current/venv/bin/python", "-I", "-B", "-m", "cerebro.workspace_recovery",
                       operation, "--workspace", workspace,
                       "--output" if operation == "backup" else "--backup", backup, "--offline", *options)

        def schema():
            with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as db:
                assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
                assert db.execute("PRAGMA foreign_key_check").fetchall() == []
                return db.execute("SELECT schema_version FROM profile").fetchone()[0]

        def contacts_data():
            with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as db:
                return db.execute("SELECT * FROM contacts ORDER BY id").fetchall()

        run("python3", "-I", previous / "dist_install.py", "install", "--bundle", previous,
            "--sha256", previous_checksum, "--prefix", prefix)
        run(launcher, "workspace", "create", "RecoveryFixture", "--directory", workspace, "--yes", "--json")
        cli("contacts", "create", "--name", "Čedomir", "--notes", "Valid schema 8\nUnicode č")
        cli("contacts", "create", "--name", "Ana")
        cli("contacts", "create", "--name", "Retired contact")
        cli("contacts", "delete", "3", answer="Y\n")
        edge = cli("graph", "relate", "create", "--from", "contacts:contact:1",
                   "--to", "contacts:contact:2", "--type", "KNOWS")["data"]
        assert schema() == 8
        historical_database = database_snapshot(database)
        data = contacts_data()
        assert data and cli("contacts", "trash", "list")["contacts"]
        saved = snapshot(workspace)
        backup = root / "schema8-backup"
        recovery("backup", backup)
        assert snapshot(workspace) == saved
        backup_snapshot = snapshot(backup)
        old_candidate = json.loads((previous / "candidate.json").read_text())["candidate"]
        new_candidate = json.loads((bundle / "candidate.json").read_text())["candidate"]
        run(manager, "install", "--bundle", bundle, "--sha256", checksum)
        assert schema() == 8 and snapshot(workspace) == saved
        cli("modules", "install", "contacts", "--yes")
        assert schema() == 9 and contacts_data() == data
        migration_backups = list(database.parent.glob("contacts-before-v9-*.sqlite3"))
        assert migration_backups
        # SQLite online backup can change header counters; compare all schema/data.
        assert database_snapshot(migration_backups[0]) == historical_database
        migrated = snapshot(workspace)
        run(manager, "rollback", "--candidate", old_candidate)
        error = cli("contacts", "list", success=False)
        assert "incompatible" in error.lower() or "schema" in error.lower(), error
        assert snapshot(workspace) == migrated
        run(manager, "rollback", "--candidate", new_candidate)
        result = recovery("restore", backup, "--replace")
        assert schema() == 8 and snapshot(workspace) == saved
        assert snapshot(Path(result["original"])) == migrated
        assert snapshot(backup) == backup_snapshot
        run(manager, "rollback", "--candidate", old_candidate)
        assert cli("contacts", "get", "1")["contact"]["notes"] == "Valid schema 8\nUnicode č"
        assert cli("contacts", "trash", "list")["contacts"]
        assert cli("graph", "relations", "get", edge["relationship_uid"])["data"] == edge
        assert schema() == 8 and contacts_data() == data
        run(manager, "rollback", "--candidate", new_candidate)
        # The new recovery implementation must also capture a valid old schema.
        recovery("backup", root / "new-app-schema8-backup")
        assert snapshot(workspace) == saved
        cli("modules", "install", "contacts", "--yes")
        assert schema() == 9 and contacts_data() == data
        assert cli("graph", "relations", "get", edge["relationship_uid"])["data"] == edge
        run(manager, "verify-runtimes")
        return {"status": "passed", "source_candidate": new_candidate, "baseline": old_candidate,
                "backup_sha256": backup_snapshot["workspace.tar"][1],
                "schema8_database_sha256": saved[str(database.relative_to(workspace))][1],
                "checks": ["actual A5 schema-8 Unicode and Trash fixture with Graph relationship",
                           "old and new backup preserve source bytes",
                           "explicit 8-to-9 migration retains records and verified backup",
                           "old application rejects schema 9 without writes",
                           "new recovery restores old backup byte-for-byte and retains replaced workspace",
                           "restored schema 8 supports A5 again with stable identities and Graph edge",
                           "re-upgrade preserves Contact rows and Graph relationship identity",
                           "private runtime inventory remains valid"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bundle", "previous-bundle"):
        parser.add_argument("--" + name, required=True, type=Path)
    for name in ("sha256", "previous-sha256"):
        parser.add_argument("--" + name, required=True)
    options = parser.parse_args()
    print(json.dumps(verify(options.bundle.resolve(), options.sha256,
                            options.previous_bundle.resolve(), options.previous_sha256), indent=2))


if __name__ == "__main__":
    main()
