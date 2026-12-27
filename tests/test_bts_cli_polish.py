"""Regression coverage against the source Next CLI."""

import json
import subprocess

import pytest

from test_forge_workflows import CLI, port


def invoke(cli, *args, request=None, now=None):
    entry = "import sys; from cerebro.next_cli import main; "
    if now:
        entry += (
            "from datetime import datetime; from cerebro.modules.calendar import temporal; "
            f"temporal.clock_now = lambda: datetime.fromisoformat({now!r}); "
        )
    command = [cli.argv[0], "-c", entry + "main(None, sys.argv[1:])", *args]
    if request is not None:
        command.extend(("--request", json.dumps(request)))
    return subprocess.run(command, cwd=cli.root, env={**cli.env, "COLUMNS": "160"}, capture_output=True, text=True, timeout=30)


def test_failed_execution_json(tmp_path):
    cli = CLI(tmp_path)
    fields = {"person": port("JSON")}
    tool = cli.tool("Read Name", 'def run(inputs):\n    return {"name": inputs["person"]["name"]}\n',
                    {"person": port("JSON", True)}, {"name": port("Text", True)})
    cli.approve(tool)
    trigger = cli.call("workflows", "trigger-create", request={"name": "Person", "fields": fields})
    workflow = cli.call("workflows", "save", request={
        "name": "Read Person", "trigger_target": trigger["id"],
        "steps": [{"target": tool["id"], "links": {"person": "person"}}],
    })

    for module, target in (("workflows", workflow), ("forge", tool)):
        request = {"target": target["id"], "inputs": {"person": {"id": "synthetic"}}}
        run = invoke(cli, module, "run", "--json", request=request)
        assert run.returncode == 1, (run.stdout, run.stderr)
        failed = json.loads(run.stdout)
        assert failed["status"] == "failed", failed
        data = failed["data"]
        assert data["error"]["code"] == "script_failed"
        assert data["steps"][0]["status"] == "failed"
        if module == "workflows":
            assert data["error"]["step"] == 1
        history = invoke(cli, module, "execution", "--json", request={"run_id": data["id"]})
        assert history.returncode == 1
        assert json.loads(history.stdout)["data"] == data

        success = invoke(cli, module, "run", "--json",
                         request={**request, "inputs": {"person": {"name": "Synthetic"}}})
        assert success.returncode == 0, success.stderr
        assert json.loads(success.stdout)["data"]["result"]["name"]["value"] == "Synthetic"
        invalid = invoke(cli, module, "run", "--json", request={**request, "inputs": {}})
        assert invalid.returncode == 1
        assert json.loads(invalid.stderr)["code"] == "missing_required_input"

    probe = invoke(cli, "forge", "probe", "--json", request={
        "target": tool["id"], "inputs": {"person": {"id": "synthetic"}}, "expected": {"name": "Synthetic"},
    })
    assert probe.returncode == 1, (probe.stdout, probe.stderr)
    failure = json.loads(probe.stdout)
    assert failure["status"] == "failed"
    assert failure["data"]["error"]["code"] == "script_failed"


def successful_json(cli, *args, **kwargs):
    result = invoke(cli, *args, "--json", **kwargs)
    assert result.returncode == 0, (result.stdout, result.stderr)
    return json.loads(result.stdout)["data"]


@pytest.mark.parametrize(("day", "start", "end", "local_start", "local_end"), [
    ("2026-12-17", "2026-12-17T17:30Z", "2026-12-17T18:45Z",
     "2026-12-17T18:30", "2026-12-17T19:45"),
    ("2026-07-17", "2026-07-17T16:30Z", "2026-07-17T17:45Z",
     "2026-07-17T18:30", "2026-07-17T19:45"),
    ("2026-12-17", "2026-12-17T22:30Z", "2026-12-17T23:45Z",
     "2026-12-17T23:30", "2026-12-18T00:45"),
])
def test_calendar_today_uses_view_timezone(tmp_path, day, start, end, local_start, local_end):
    cli = CLI(tmp_path)
    event = successful_json(cli, "calendar", "create", "--title", "Timed", "--start-at", start, "--end-at", end)
    all_day = successful_json(cli, "calendar", "create", "--title", "All day", "--all-day", "--start-date", day)
    next_day = day[:-2] + "18"
    successful_json(cli, "calendar", "create", "--title", "Excluded", "--all-day", "--start-date", next_day)
    args = ("calendar", "today", "--timezone", "Europe/Belgrade")
    now = day + "T12:00:00Z"
    human = invoke(cli, *args, now=now)
    assert human.returncode == 0, human.stderr
    machine = successful_json(cli, *args, now=now)
    assert machine["reference_date"] == day
    assert machine["timezone"] == "Europe/Belgrade"
    items = {item["id"]: item for item in machine["items"]}
    assert set(items) == {event["id"], all_day["id"]}
    assert items[event["id"]]["start_at"] == event["start_at"]
    assert items[event["id"]]["end_at"] == event["end_at"]
    assert items[all_day["id"]]["start_date"] == day
    assert "All day" in human.stdout and "Excluded" not in human.stdout
    assert "Europe/Belgrade" in human.stdout
    assert local_start in human.stdout and local_end in human.stdout, human.stdout
    details = invoke(cli, *args, "--details", now=now)
    assert details.returncode == 0, details.stderr
    assert all(token in details.stdout for token in (
        local_start, local_end, event["id"], event["start_at"], event["end_at"], all_day["id"], day,
    ))
    assert successful_json(cli, "--details", *args, now=now) == machine


def test_bills_list_matches_payment_summary(tmp_path):
    cli = CLI(tmp_path)
    expected = {}
    for title, amount, payment, remaining in (
        ("Partial", "4850", "2000", "2850.00"),
        ("Unpaid", "100", None, "100.00"),
        ("Paid", "300", "300", "0.00"),
        ("Unknown", None, None, None),
    ):
        money = ("--amount", amount, "--currency", "RSD", "--amount-kind", "confirmed") if amount else ()
        bill = successful_json(cli, "bills", "create", title, "--due-date", "2026-12-21", *money)
        if payment:
            successful_json(cli, "bills", "payments", "add", bill["id"], "--amount", payment, "--date", "2026-12-17")
        summary = successful_json(cli, "bills", "payments", "summary", bill["id"])
        assert summary["remaining_amount"] == remaining
        expected[bill["id"]] = (bill["amount"], bill["currency"], summary["total_paid"], remaining)
    successful_json(cli, "bills", "create", "Excluded", "--due-date", "2026-12-22")
    args = ("bills", "list", "--due-to", "2026-12-21")
    output = successful_json(cli, *args)
    assert {item["id"] for item in output["items"]} == set(expected)
    for item in output["items"]:
        assert tuple(item[key] for key in ("amount", "currency", "total_paid", "remaining_amount")) == expected[item["id"]]
    human = invoke(cli, *args, "--query", "Partial")
    assert human.returncode == 0
    assert all(value in human.stdout for value in ("4850.00", "2000.00", "2850.00", "RSD")), human.stdout
    assert "confirmed" in human.stdout and "2026-12-21" in human.stdout
    assert "Created at" not in human.stdout and "Updated at" not in human.stdout
    details = invoke(cli, "bills", "--details", "list", "--due-to", "2026-12-21")
    assert details.returncode == 0 and all(key in details.stdout for key in expected)
    assert successful_json(cli, *args, "--details") == output
    unknown = invoke(cli, *args, "--query", "Unknown")
    assert unknown.returncode == 0
    assert all(f"{label}: —" in unknown.stdout for label in ("Amount", "Total paid", "Remaining amount")), unknown.stdout


@pytest.mark.parametrize(("args", "request_body", "field_key"), [
    (("forge", "create"), {"name": "Echo", "description": "Echo", "source": "def run(inputs): return {}",
                           "outputs": {}}, "inputs"),
    (("workflows", "trigger-create"), {"name": "Input"}, "fields"),
])
def test_invalid_port_type_names_port_and_valid_type(tmp_path, args, request_body, field_key):
    cli = CLI(tmp_path)
    rejected = invoke(cli, *args, "--json", request={**request_body, field_key: {"message": port("text")}})
    assert rejected.returncode == 1, rejected.stdout
    error = json.loads(rejected.stderr)
    assert error["code"] == "invalid_arguments"
    assert "message" in error["message"] and "Text" in error["message"], error
    successful_json(cli, *args, request={**request_body, field_key: {"message": port("Text")}})
