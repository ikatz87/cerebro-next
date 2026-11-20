"""Exercise the complete Learning workflow through public CLI commands."""

import json
import os
from pathlib import Path
import subprocess
import sys


PROJECT = Path(__file__).resolve().parents[1]
ACTIVITY_AT = "2026-01-10T12:30:00Z"


def test_learning_workflow_and_workspace_isolation(tmp_path):
    work = tmp_path / "primary"
    other = tmp_path / "independent"
    for root in (work, other):
        root.mkdir(mode=0o700)
    env = os.environ.copy()
    env.pop("HERMES_SKILLS_DIR", None)

    def cli(*args, error=None):
        result = subprocess.run(
            [sys.executable, "-m", "cerebro", *args], cwd=PROJECT, env=env,
            capture_output=True, text=True, input="", timeout=30,
        )
        if error is not None:
            assert result.returncode == 1, result.stdout + result.stderr
            response = json.loads(result.stderr.splitlines()[-1])
            assert response["status"] == "error" and response["code"] == error
            return response
        assert result.returncode == 0, result.stderr
        response = json.loads(result.stdout)
        assert response["status"] == "success", response
        return response

    def learn(*args, root=work, error=None):
        return cli("learning", "-d", str(root), *args, error=error).get("data")

    def graph(*args, root=work):
        return cli("graph", "-d", str(root), *args)["data"]

    cli("modules", "install", "learning", "-d", str(work), error="confirmation_required")
    assert list(work.iterdir()) == []
    for root in (work, other):
        result = cli("modules", "install", "learning", "-d", str(root), "--yes")
        assert result["schema_upgrade"] == {"from": 0, "to": 8, "applied": True}

    area = learn("areas", "create", "Programming")["id"]
    concept = learn("concepts", "create", "MQTT")["id"]
    learn("concepts", "add-area", concept, area)
    learn("progress", "set", concept, "learning")
    session = learn("sessions", "create", "Study MQTT", "--at", ACTIVITY_AT, "--duration-minutes", "30")["id"]
    learn("sessions", "add-concept", session, concept)
    evidence = learn("evidence", "create", "Publish a message", "--type", "practical_task",
                     "--at", ACTIVITY_AT, "--session", session, "--result", "Received by a subscriber")["id"]
    learn("evidence", "add-concept", evidence, concept)

    assert [row["id"] for row in learn("search", "MQTT")["items"]] == [concept]
    context = learn("context", concept)
    assert context["concept"]["id"] == concept
    assert context["progress"]["status"] == "learning"
    assert [(row["id"], row["name"]) for row in context["areas"]["items"]] == [(area, "Programming")]
    assert [(row["id"], row["duration_minutes"]) for row in context["sessions"]["items"]] == [(session, 30)]
    assert [(row["id"], row["session_id"], row["session_state"]) for row in context["evidence"]["items"]] == [
        (evidence, session, "active")
    ]
    history = learn("progress", "history", concept)
    assert [(event["sequence"], event["from_status"], event["to_status"]) for event in history["items"]] == [
        (1, "not_started", "learning")
    ]

    reference = f"learning:concept:{concept}"
    identity = graph("nodes", "resolve", reference)
    assert identity["status"] == "active"
    nodes = graph("nodes", "list", "--module", "learning", "--status", "all")
    assert [(row["entity_type"], row["node_uid"]) for row in nodes] == [("concept", identity["node_uid"])]
    assert graph("relations", "list", "--node", reference) == []
    assert graph("check")["integrity"] == "ok"

    learn("concepts", "delete", concept, "--yes")
    assert learn("search", "MQTT")["items"] == []
    learn("context", concept, error="concept_deleted")
    deleted = graph("nodes", "resolve", reference)
    assert deleted["node_uid"] == identity["node_uid"] and deleted["status"] == "soft_deleted"
    learn("concepts", "restore", concept)
    assert learn("context", concept) == context
    assert learn("progress", "history", concept) == history
    assert graph("nodes", "resolve", reference)["node_uid"] == identity["node_uid"]
    assert graph("reconcile")["integrity"] == "ok"

    assert learn("search", "MQTT", root=other)["items"] == []
    learn("concepts", "show", concept, root=other, error="concept_not_found")
    learn("progress", "set", concept, "started", root=other, error="concept_not_found")
    assert graph("nodes", "list", "--module", "learning", root=other) == []
    assert learn("context", concept) == context

    alias = tmp_path / "alias"
    alias.symlink_to(work, target_is_directory=True)
    learn("context", concept, root=alias, error="unsafe_path")
    learn("progress", "set", concept, "not_started", root=alias, error="unsafe_path")
    learn("context", concept, root=other / ".." / "primary", error="unsafe_path")
    assert learn("progress", "history", concept) == history

    relocated = tmp_path / "relocated"
    work.rename(relocated)
    learn("context", concept, root=relocated, error="profile_mismatch")
    relocated.rename(work)
    assert learn("context", concept) == context
