"""BTS-UX-005 presentation checks using fixed envelopes and disposable public CLI data."""

import io
import json

import pytest
from rich.cells import cell_len
from test_next_cli import invoke, success

from cerebro.cli_presentation import OutputMode, OutputStream


FIRST = "b9534bab-e8d0-4983-b396-80e4b3a0e822"
SECOND = "b9534bab-e8d0-4983-b396-80e4b3a0e823"
STAMP = "2026-12-01T01:02:03.000000Z"


def output(command, payload, *, details=False, machine=False):
    stream = io.StringIO()
    mode = OutputMode(json=machine, details=details)
    wrapped = OutputStream(stream, mode, lambda: command)
    raw = json.dumps(payload, ensure_ascii=False) + "\n"
    wrapped.write(raw)
    wrapped.finish()
    result = stream.getvalue()
    if machine:
        assert result == raw
    return result


def presentations(command, payload):
    human = output(command, payload)
    detailed = output(command, payload, details=True)
    assert "\x1b" not in human + detailed
    assert output(command, payload, machine=True) == output(command, payload, machine=True, details=True)
    return human, detailed


@pytest.mark.parametrize("width", [36, 80, 160])
@pytest.mark.parametrize(("command", "record", "business"), [
    ("tasks list", {"title": "Plan", "status": "active", "priority": "high", "due_at": "2026-12-28T11:30:00Z"},
     ("Plan", "active", "high", "2026-12-28T11:30:00Z")),
    ("timeline events", {"title": "Delivery", "kind": "event", "occurred_at": "2026-12-17",
                         "entity_ref": f"timeline:event:{FIRST}", "timeline_id": SECOND},
     ("Delivery", "2026-12-17", "Kind: event")),
    ("bills list", {"name": "Invoice", "amount_kind": "estimated", "due_date": "2026-12-20",
                    "amount": "421.00", "currency": "RSD", "total_paid": "0.00", "remaining_amount": None},
     ("Invoice", "estimated", "421.00", "RSD", "2026-12-20", "Remaining amount: —")),
])
def test_business_fields_lead_and_pagination_survives(monkeypatch, width, command, record, business):
    monkeypatch.setenv("COLUMNS", str(width))
    row = {"id": FIRST, "created_at": STAMP, "updated_at": STAMP, **record}
    data = {"items": [row], "returned_count": 1, "matching_count": 3, "offset": 1,
            "limit": 1, "next_offset": 2, "truncated": True}
    human, detailed = presentations(command, {"status": "success", "data": data, "warnings": ["Partial results"]})
    assert all(cell_len(line) <= width for line in (human + detailed).splitlines())
    assert all(value in human for value in business)
    assert human.index(business[0]) < human.index(business[1])
    compact = "".join(human.split())
    assert FIRST not in compact and SECOND not in compact and STAMP not in compact
    assert FIRST in "".join(detailed.split()) and STAMP in "".join(detailed.split())
    assert len(compact) < len("".join(detailed.split()))
    for text in (human, detailed):
        normalized = " ".join(text.split())
        for value in ("Matching count: 3", "Returned count: 1", "Next offset: 2", "Truncated: yes", "Partial results"):
            assert value in normalized


def test_namesakes_references_and_contact_aliases(monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    contacts = [{"name": "Marko", "surname": "Ilić", "id": i, "phone": phone, "mobile_phone": phone,
                 "created_at": STAMP, "updated_at": STAMP} for i, phone in [(7, "11111"), (9, "22222")]]
    payload = {"status": "success", "contacts": contacts}
    human, details = presentations("contacts list", payload)
    assert [line.split() for line in human.splitlines()] == [
        ["Contacts", "list"], ["ID", "Name", "Surname"], ["7", "Marko", "Ilić"], ["9", "Marko", "Ilić"],
    ]
    for contact in contacts:
        assert f"ID: {contact['id']}" in details
        assert f"Phone: {contact['phone']}" in details and f"Mobile phone: {contact['phone']}" in details
    assert STAMP in details
    human, details = presentations("contacts find", payload)
    assert "ID: 7" in human and "ID: 9" in human and human.count("Marko") == 2
    assert human.count("11111") == human.count("22222") == 1 and STAMP not in human
    assert "Mobile phone" in details and STAMP in details
    namesakes = [{"id": key, "name": "Workshop", "status": "planned"} for key in (FIRST, SECOND)]
    human, _ = presentations("projects list", {"status": "success", "data": {"items": namesakes}})
    assert FIRST in human and SECOND in human
    for action in ("search", "find"):
        human, _ = presentations(f"projects {action}", {"status": "success", "data": {"items": namesakes[:1]}})
        assert FIRST in human
    reference = f"notes:note:{FIRST}"
    page = {"items": [{"reference": reference, "title": "Agenda", "preview": "Outline"}],
            "modules": [{"module": "tasks", "status": "failed", "code": "search_failed"},
                        {"module": "projects", "status": "skipped", "reason": "module_not_installed"}],
            "truncation": {"has_more": True, "omitted_at_least": 2}}
    human, _ = presentations("search", {"status": "success", "data": page})
    assert all(token in human for token in (reference, "search_failed", "module_not_installed", "Omitted at least: 2"))


@pytest.mark.parametrize("width", [36, 80, 160])
@pytest.mark.parametrize("count", [1, 2, 3, 15])
def test_contact_table_preserves_order_and_column_positions(monkeypatch, width, count):
    monkeypatch.setenv("COLUMNS", str(width))
    contacts = [
        {"id": 1, "name": "Marija", "surname": "Pavlovic", "middle_name": "Other", "phone": "11111"},
        {"id": 2, "name": "Vanja", "surname": "Pavlovic", "email": "v@example.test"},
        {"id": 3, "name": "Ilija", "surname": "Pavlović", "relations": [{"type": "friend", "target_id": 1}]},
        {"id": 42, "name": "李 明", "surname": "", "entity_ref": "contacts:contact:42"},
        {"id": 17, "name": "Žar [red]", "surname": None},
        *({"id": i, "name": "Ana Marija"} for i in range(16, 6, -1)),
    ][:count]
    human, _ = presentations("contacts list", {"status": "success", "contacts": contacts})
    title, header, *rows = human.splitlines()
    assert title == "Contacts list" and header.split() == ["ID", "Name", "Surname"]
    assert header.startswith("ID") and len(rows) == count
    name_start, surname_start = header.index("Name"), header.index("Surname")
    for line, contact in zip(rows, contacts, strict=True):
        prefix = str(contact["id"]).ljust(name_start) + contact["name"]
        assert cell_len(prefix) < surname_start
        assert line.rstrip() == prefix + " " * (surname_start - cell_len(prefix)) + (contact.get("surname") or "—")
    assert all(cell_len(line) <= width for line in human.splitlines())


@pytest.mark.parametrize("width", [36, 80, 160])
def test_contact_table_folds_long_cells_without_shortening_ids(monkeypatch, width):
    monkeypatch.setenv("COLUMNS", str(width))
    contact = {"id": 9223372036854775807, "name": "Željka" * 16, "surname": "Pavlović" * 12}
    payload = {"status": "success", "contacts": [contact, {"id": 8, "name": "Mia"}], "warnings": ["Partial results"]}
    human, detailed = presentations("contacts list", payload)
    assert all(cell_len(line) <= width for line in human.splitlines())
    title, header, *lines, last, warning = human.splitlines()
    assert title == "Contacts list" and header.split() == ["ID", "Name", "Surname"]
    assert warning == "Warnings: Partial results" and warning in detailed
    name_start, surname_start = header.index("Name"), header.index("Surname")
    assert lines[0][:name_start].strip() == str(contact["id"])
    assert all(not line[:name_start].strip() for line in lines[1:])
    assert "".join(line[name_start:surname_start].strip() for line in lines) == contact["name"]
    assert "".join(line[surname_start:].strip() for line in lines) == contact["surname"]
    assert last.split() == ["8", "Mia", "—"]
    assert last.index("Mia") == name_start and last.index("—") == surname_start


def test_contact_table_keeps_markup_literal_and_escapes_controls(monkeypatch):
    monkeypatch.setenv("COLUMNS", "100")
    row = {"id": 12, "name": "[red]Žar[/red]\x1b[31m\t\n", "surname": "Ilić\r\x07\x9b\u202e"}
    human, _ = presentations("contacts list", {"status": "success", "contacts": [row]})
    assert len(human.splitlines()) == 3
    assert human.splitlines()[-1].split() == ["12", r"[red]Žar[/red]\x1b[31m\x09\x0a", r"Ilić\x0d\x07\x9b\u202e"]


@pytest.mark.parametrize("status", ["success", "error", "confirmation_required", "preview"])
def test_contact_table_does_not_replace_diagnostics(monkeypatch, status):
    monkeypatch.setenv("COLUMNS", "100")
    payload = {"status": status, "message": "Owner review required", "warnings": ["Check the workspace"],
               "contacts": [{"id": 42, "name": "Ana", "status": "denied", "reason": "Access denied"}]}
    for text in presentations("contacts list", payload):
        assert all(value in text for value in ("Owner review required", "Check the workspace", "42", "Access denied"))
        assert "Surname" not in text


@pytest.mark.parametrize("command", [
    "calendar list", "calendar find", "calendar search", "calendar today", "calendar tomorrow",
    "calendar week", "calendar month", "calendar upcoming", "calendar past", "calendar trash list",
    "modules calendar list",
])
def test_calendar_pages_use_the_view_zone_for_both_endpoints(monkeypatch, command):
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setenv("TZ", "America/New_York")
    timed = {"id": FIRST, "title": "Appointment", "timezone": "UTC", "all_day": False,
             "start_at": "2026-12-17T07:30:00Z", "end_at": "2026-12-17T23:45:00Z"}
    all_day = {"id": SECOND, "title": "Holiday", "all_day": True,
               "start_date": "2026-12-17", "end_date": "2026-12-19"}
    data = {"items": [timed, all_day], "timezone": "Europe/Belgrade", "matching_count": 2, "returned_count": 2}
    human, details = presentations(command, {"status": "success", "data": data})
    for text in (human, details):
        assert all(token in text for token in (
            "Europe/Belgrade", "2026-12-17T08:30:00+01:00", "2026-12-18T00:45:00+01:00",
            "Holiday", "2026-12-17", "2026-12-19", "Matching count: 2",
        ))
        assert text.index("Appointment") < text.index("Holiday")
    assert timed["start_at"] not in human and timed["end_at"] not in human
    assert all(timed[key] in details for key in ("id", "start_at", "end_at"))
    assert "2026-12-19T" not in human + details


@pytest.mark.parametrize(("zone", "expected", "end"), [
    ("Europe/Belgrade", "2026-07-18T00:30:00+02:00", "2026-07-18T01:45:00+02:00"),
    ("America/New_York", "2026-07-17T18:30:00-04:00", "2026-07-17T19:45:00-04:00"),
    (None, "2026-07-18T07:30:00+09:00", "2026-07-18T08:45:00+09:00"),
])
def test_calendar_single_event_uses_known_zone_or_existing_policy(monkeypatch, zone, expected, end):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    monkeypatch.setenv("COLUMNS", "80")
    event = {"id": FIRST, "title": "Remote", "timezone": zone, "all_day": False,
             "start_at": "2026-07-17T22:30:00Z", "end_at": "2026-07-17T23:45:00Z"}
    for text in presentations("calendar get", {"status": "success", "data": event}):
        assert (zone or "Asia/Tokyo") in text and expected in text and end in text
    page = {"items": [event], "timezone": "America/New_York"}
    human, _ = presentations("calendar list", {"status": "success", "data": page})
    assert "America/New_York" in human
    assert "2026-07-17T18:30:00-04:00" in human and "2026-07-17T19:45:00-04:00" in human


def test_context_shows_preview_and_both_omission_reasons(monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    data = {"project": {"id": FIRST, "name": "Plan", "created_at": STAMP},
            "memory": {"active_records": 3, "latest_active_record_updated_at": STAMP},
            "records": [{"id": SECOND, "project_id": FIRST, "title": "Choice", "record_type": "decision",
                         "content_preview": "Keep this", "content_truncated": True}],
            "matching_count": 3, "returned_count": 1,
            "truncation": {"omitted_count": 2, "omitted_by_limit": 1, "omitted_by_budget": 1, "previews_truncated": 1}}
    human, detailed = presentations("projects context", {"status": "success", "data": data})
    assert FIRST not in human and SECOND not in human and STAMP not in human
    assert FIRST in detailed and SECOND in detailed and STAMP in detailed
    for text in (human, detailed):
        assert all(value in text for value in (
            "Plan", "decision", "Choice", "Keep this", "Content truncated: yes", "Matching count: 3",
            "Returned count: 1", "Omitted by limit: 1", "Omitted by budget: 1", "Previews truncated: 1",
        ))
    data.update(records=[], returned_count=0, truncation={
        "omitted_count": 3, "omitted_by_limit": 1, "omitted_by_budget": 2, "previews_truncated": 0,
    })
    for text in presentations("projects context", {"status": "success", "data": data}):
        assert "No records returned." in text and "No results." not in text
        assert "Matching count: 3" in text and "Omitted by budget: 2" in text


def test_timeline_context_keeps_existing_edge_and_unavailable_peer(monkeypatch):
    monkeypatch.setenv("COLUMNS", "120")
    data = {
        "entity": {"id": FIRST, "title": "Workshop", "status": "active"},
        "items": [{"entity_key": SECOND, "relationship_uid": FIRST, "relation_type": "RELATED_TO",
                   "source_ref": f"timeline:timeline:{FIRST}", "direction": "outgoing", "provenance": "direct"}],
        "entities": {SECOND: {"node_uid": SECOND, "availability": "unresolved", "code": "reader_unavailable"}},
        "history": {"items": [{"id": SECOND, "title": "Delivery", "occurred_at": "2026-12-17"}],
                    "total": 2, "truncated": True, "next_offset": 1},
        "total": 1, "truncated": False,
    }
    human, details = presentations("timeline context", {"status": "success", "data": data})
    assert FIRST in details and SECOND in details
    for text in (human, details):
        assert all(token in text for token in ("Workshop", "Delivery", "2026-12-17", "RELATED_TO", "outgoing",
                                               "direct", "unresolved", "reader_unavailable", "Next offset: 1"))


@pytest.mark.parametrize("status", ["confirmation_required", "error", "failed", "interrupted", "preview"])
def test_approval_targets_consequences_and_failures_remain_visible(monkeypatch, status):
    monkeypatch.setenv("COLUMNS", "80")
    payload = {"status": status, "message": "Owner review required", "target": {"name": "Workshop", "id": FIRST},
               "consequence": "Affects two records", "warnings": ["Unavailable source"],
               "data": {"items": [{"id": SECOND, "title": "Private", "status": "denied"}]}}
    for text in presentations("projects list", payload):
        assert all(token in "".join(text.split()) for token in (FIRST, SECOND))
        assert all(token in text for token in ("Owner review required", "Affects two records", "Unavailable source", "denied"))


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "records"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.setenv("COLUMNS", "100")
    success(root, "init", "--yes")
    return root


def test_details_is_parsed_once_at_each_level_and_json_wins(workspace):
    created = success(workspace, "notes", "create", "--title", "Once", "--content", "Literal", "--details")
    args = ("notes", "list")
    frozen = invoke(workspace, *args, "--json")
    code, raw, err = frozen
    assert code == 0 and err == ""
    item, = json.loads(raw)["data"]["items"]
    assert item["id"] in created and "Created at:" in created
    assert item["id"] not in success(workspace, *args)
    for position in range(3):
        flags = (*args[:position], "--details", *args[position:])
        assert item["id"] in success(workspace, *flags)
        assert invoke(workspace, *flags, "--json") == frozen
        assert invoke(workspace, "--json", *flags) == frozen
    assert item["id"] in success(workspace, "modules", "notes", "--details", "list")
    for invalid in (("notes", "get", "bad-id"), ("notes", "list", "--bad-option")):
        error = invoke(workspace, *invalid, "--json")
        assert error[0] == 1 and not error[1] and json.loads(error[2])["status"] == "error"
        assert invoke(workspace, "--details", *invalid, "--json") == error
        assert invoke(workspace, "--json", *invalid, "--details") == error


def test_details_can_be_literal_and_create_references_are_complete(workspace):
    for args in (("--", "--details"), ("--name", "--details"), ("--name=--details",)):
        created = success(workspace, "bills", "create", *args)
        assert "--details" in created and "Created at:" not in created
        bills = json.loads(success(workspace, "bills", "list", "--json"))["data"]["items"]
        assert any(bill["id"] in created and bill["name"] == "--details" for bill in bills)
    assert len(bills) == 3


def test_details_preserves_workspace_selection_and_confirmation(workspace, tmp_path, monkeypatch):
    from cerebro.core import cli_decisions

    monkeypatch.setattr(cli_decisions, "_terminal", lambda: None)
    note = json.loads(success(workspace, "notes", "create", "--title", "Private", "--content", "First", "--json"))
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    monkeypatch.chdir(other)
    code, stdout, stderr = invoke(None, "--details", "init", stdin="yes\n")
    assert code == 1 and not stdout and "confirmation_required" in stderr
    assert not list(other.iterdir())
    success(None, "init", "--yes")
    assert "No results." in success(None, "notes", "list", "--details")
    selected = success(None, "notes", "--details", "-d", str(workspace), "list")
    assert note["data"]["id"] in selected and "Private" in selected
    assert "No results." in success(None, "--details", "notes", "list")


def test_narrow_get_preserves_literal_note(workspace, monkeypatch):
    title = 'Žar "日本語" [red]'
    content = "Žuta mreža\n" + "long-" * 120 + "\nLast words"
    created = json.loads(success(workspace, "notes", "create", "--title", title, "--content", content, "--json"))
    args = ("notes", "get", created["data"]["id"])
    monkeypatch.setenv("COLUMNS", "36")
    for flags in ((), ("--details",)):
        text = success(workspace, *args, *flags)
        assert title in text and "Last words" in text and "long-" * 120 in "".join(text.split())
        assert "\x1b" not in text
        assert all(cell_len(line) <= 36 for line in text.splitlines())
        machine = json.loads(success(workspace, *args, *flags, "--json"))
        assert machine["data"]["content"] == content


def test_terminal_controls_are_escaped_only_for_human_output(monkeypatch):
    monkeypatch.setenv("COLUMNS", "36")
    company = {"id": FIRST, "name": "Žar", "description": "\x1b[31mRed\x1b[0m\r\x07"}
    for text in presentations("organizations list", {"status": "success", "data": {"items": [company]}}):
        assert r"\x1b[31mRed\x1b[0m\x0d\x07" in "".join(text.split())
        assert "\r" not in text and "\x07" not in text
