"""UX007 source-only checks with synthetic, normally initialized private workspaces."""

import json
import os
from pathlib import Path
import pty
import select
import subprocess
import sys
from unittest.mock import patch

import pytest
from cli_terminal import ENTRY, QUESTION, local_terminal
from test_next_cli import invoke, success

from cerebro.core import user_cli, user_settings
from cerebro.core.access import invocation_scope
from cerebro.core.profiles import ProfileError
from cerebro.modules import contacts
from cerebro.mutation import _fingerprint


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    success(root, "init", "-y")
    return root


def read(root, *flags):
    response = json.loads(success(root, "-d", str(root), "user", *flags, "--json"))
    assert response["status"] == "success"
    return response["data"]


def setup(root, *lines, answer="yes", during=None, expected=0):
    shown = []
    with local_terminal(answer) as ask, patch.object(
        user_cli, "_show", side_effect=lambda text, **kwargs: shown.append(text)
    ):
        if during:
            def confirm(*args):
                during()
                return True
            ask.side_effect = confirm
        code, out, err = invoke(root, "-d", str(root), "user", "setup", "--json", stdin="\n".join(lines) + "\n")
    assert code == expected, (code, out, err)
    assert not (err if code == 0 else out)
    if ask.called:
        shown.append(ask.call_args.args[1])
    result = json.loads(err or out)
    if code == 0 and result["status"] == "success":
        assert ask.called
    return result, "\n".join(shown)


BLANK = ("",) * 5
PREFERENCES = ("Tehničaru", "saradnik", "srpski", "kratko", "Europe/Belgrade")


def test_unconfigured_and_no_implicit_writes(workspace):
    before = _fingerprint(workspace), _fingerprint(Path.home())
    assert read(workspace) == read(workspace, "--details") == {"state": "unconfigured"}
    assert "cerebro user setup" in success(workspace, "user")
    assert "cerebro user setup" in success(workspace, "user", "--details")
    assert before == (_fingerprint(workspace), _fingerprint(Path.home()))


def test_real_terminal_keeps_prompts_private_and_requires_exact_yes(workspace, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    before = _fingerprint(workspace)
    for answer in ("", "Y", "yes"):
        master, slave = pty.openpty()
        try:
            with subprocess.Popen(
                [sys.executable, "-c", ENTRY, "user", "setup", "--json"], cwd=workspace,
                stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            ) as child:
                try:
                    os.write(master, ("\n".join(("new", "Synthetic", "", *BLANK)) + "\n").encode())
                    prompt = b""
                    while not prompt.endswith(QUESTION.encode()):
                        ready, _, _ = select.select([master, child.stdout, child.stderr], [], [], 90)
                        assert master in ready, (prompt, child.poll())
                        prompt += os.read(master, 8192)
                    assert b"Create a Contacts record" in prompt and str(workspace).encode() in prompt
                    os.write(master, (answer + "\n").encode())
                    out, err = child.communicate(timeout=180)
                finally:
                    if child.poll() is None:
                        child.kill()
            assert child.returncode == 0 and not err and "Synthetic" not in out
            if answer != "yes":
                assert json.loads(out)["status"] == "cancelled" and _fingerprint(workspace) == before
            else:
                assert json.loads(out)["status"] == "success" and read(workspace)["name"] == "Synthetic"
        finally:
            os.close(master)
            os.close(slave)


def test_search_namesakes_live_names_preferences_and_masking(workspace):
    contacts.create_contact(workspace, "Example", "Person", city="East")
    second = contacts.create_contact(
        workspace, "Example", "Person", city="West", nickname="Alias", company="Workshop",
        notes="PrivateMarker", phone="55512345", email="hidden@example.invalid",
    )
    identifier = second["id"]
    before = _fingerprint(workspace)
    result, shown = setup(workspace, "search", "example", "")
    assert result["status"] == "cancelled" and _fingerprint(workspace) == before
    assert "East" in shown and "West" in shown and "PrivateMarker" not in shown
    result, shown = setup(workspace, "search", "Example", f"contacts:contact:{identifier}", *PREFERENCES)
    assert result["data"] == {"state": "configured", "contact_id": identifier}
    assert f"contacts:contact:{identifier}" in shown and "grants no rights" in shown
    file = workspace / ".cerebro" / user_settings.FILE
    assert file.stat().st_mode & 0o777 == 0o600
    assert b"Example" not in file.read_bytes() and b"Person" not in file.read_bytes()

    before = _fingerprint(workspace), _fingerprint(Path.home())
    compact = read(workspace)
    assert compact == {
        "state": "configured", "contact_id": identifier, "name": "Example", "surname": "Person",
        "preferred_address": "Tehničaru", "relationship": "saradnik", "language": "srpski",
        "style": "kratko", "timezone": "Europe/Belgrade",
    }
    detailed = read(workspace, "--details")
    assert detailed == {
        **compact, "entity_ref": f"contacts:contact:{identifier}",
        "contact": {"nickname": "Alias", "city": "West", "company": "Workshop"},
    }
    assert json.loads(success(workspace, "--details", "--json", "user"))["data"] == detailed
    short = success(workspace, "user")
    full = success(workspace, "user", "--details")
    assert "Tehničaru" in short and "Contact ID" in short and "West" not in short
    assert "West" in full and "Workshop" in full
    for marker in ("PrivateMarker", "hidden@example.invalid", "55512345"):
        assert marker not in short + full + str(detailed)
    assert before == (_fingerprint(workspace), _fingerprint(Path.home()))

    contacts.update_contact(workspace, identifier, name="Changed", surname="Record")
    assert read(workspace) == {**compact, "name": "Changed", "surname": "Record"}
    setup(workspace, "edit", "", "-", "", "[bold]literal[/bold]", "UTC")
    edited = read(workspace)
    assert edited["relationship"] is None and edited["language"] == "srpski"
    assert edited["style"] == "[bold]literal[/bold]" and edited["timezone"] == "UTC"
    assert "[bold]literal[/bold]" in success(workspace, "user")


def test_atomic_create_reopen_relink_and_isolation(workspace, tmp_path, monkeypatch):
    other = tmp_path / "second"
    other.mkdir(mode=0o700)
    with monkeypatch.context() as change:
        change.chdir(other)
        success(other, "init", "--yes")
    initial = _fingerprint(other)
    result, shown = setup(workspace, "new", "Example", "", *PREFERENCES)
    assert "Create a Contacts record" in shown and "Example" in shown
    first = result["data"]["contact_id"]
    assert read(workspace)["contact_id"] == first
    assert contacts.get_contact(workspace, first, readonly=True)["surname"] is None
    assert json.loads(success(workspace, "graph", "check", "--json"))["status"] == "success"
    assert _fingerprint(other) == initial and read(other)["state"] == "unconfigured"
    setup(other, "new", "Other", "Workspace", *BLANK)
    assert read(other)["name"] == "Other" and read(workspace)["name"] == "Example"
    other_state = _fingerprint(other)
    setup(workspace, "new", "Example", "", str(first), *BLANK)
    assert len(contacts.list_contacts(workspace)) == 1
    new_id = contacts.create_contact(workspace, "Replacement")["id"]
    before = _fingerprint(workspace)
    result, shown = setup(workspace, "id", str(new_id), *BLANK, answer="")
    assert result["status"] == "cancelled" and "Replace the previous link" in shown
    assert _fingerprint(workspace) == before
    setup(workspace, "id", str(new_id), *BLANK)
    replacement = read(workspace)
    assert replacement["contact_id"] == new_id
    assert all(replacement[key] is None for key in user_settings.FIELDS)
    assert contacts.get_contact(workspace, first, readonly=True)["name"] == "Example"
    success(workspace, "init", "-y")
    assert read(workspace)["contact_id"] == new_id and _fingerprint(other) == other_state


def test_cancel_invalid_input_denied_and_rolled_back_create(workspace, monkeypatch):
    initial = _fingerprint(workspace)
    code, out, err = invoke(workspace, "user", "setup", "--json", stdin="new\nExample\n\nyes\n")
    assert code and not out and json.loads(err)["code"] == "confirmation_required"
    code, out, err = invoke(workspace, "user", "setup", "--yes", "--json")
    assert code and not out and "invalid_arguments" in err
    for lines in [("",), ("new", "Cancelled", ""), ("new", "Cancelled", "", *BLANK)]:
        response, _ = setup(workspace, *lines, answer="")
        assert response["status"] == "cancelled"
    for lines, reason in [
        (("id", "Example"), "invalid_contact_id"),
        (("id", "99999"), "contact_not_found"),
        (("search", "Missing"), "contact_not_found"),
        (("new", "Example", "", "", "", "", "", "../bad"), "invalid_preferences"),
        (("new", "Example", "", "", "a" * 201, "", "", ""), "invalid_preferences"),
    ]:
        result, _ = setup(workspace, *lines, expected=1)
        assert result["code"] == reason
    assert _fingerprint(workspace) == initial

    def fail_after_insert(db, schema, identity, reference, *args, **kwargs):
        assert db.execute("SELECT name FROM contacts WHERE id=?", (reference[0],)).fetchone()[0] == "Example"
        raise ProfileError("Injected write failure.", "user_write_failed")

    with monkeypatch.context() as change:
        change.setattr(user_settings, "_store", fail_after_insert)
        result, _ = setup(workspace, "new", "Example", "", *BLANK, expected=1)
        assert result["code"] == "user_write_failed"
    assert _fingerprint(workspace) == initial
    assert read(workspace)["state"] == "unconfigured"
    setup(workspace, "new", "Example", "", *BLANK)
    assert len(contacts.list_contacts(workspace)) == 1
    original = read(workspace)
    store = user_settings._store

    def fail_after_binding(*args, **kwargs):
        store(*args, **kwargs)
        raise ProfileError("Injected transaction failure.", "user_write_failed")

    with patch.object(user_settings, "_store", fail_after_binding):
        result, _ = setup(workspace, "new", "Other", "", *PREFERENCES, expected=1)
        assert result["code"] == "user_write_failed"
    assert read(workspace) == original and len(contacts.list_contacts(workspace)) == 1


def test_graph_delivery_failure_leaves_one_complete_binding(workspace):
    error = ProfileError("Injected delivery failure.", "graph_sync_failed")
    with patch("cerebro.modules.graph_adapters.sync_contacts", side_effect=error):
        result, _ = setup(workspace, "new", "Example", "", *BLANK, expected=1)
    assert result["code"] == "graph_sync_pending" and result["committed"]
    assert "Do not repeat setup" in result["message"]
    linked = read(workspace)
    assert linked["name"] == "Example"
    assert [item["id"] for item in contacts.list_contacts(workspace)] == [linked["contact_id"]]


def test_disabled_transport_unsafe_file_and_deleted_never_disclose_data(workspace):
    setup(workspace, "new", "PrivateMarker", "", *PREFERENCES)
    identifier = read(workspace)["contact_id"]

    def masked(state):
        before = _fingerprint(workspace)
        assert read(workspace) == read(workspace, "--details") == {"state": state}
        for flags in ((), ("--details",)):
            text = success(workspace, "user", *flags)
            assert state in text and "PrivateMarker" not in text and "Tehničaru" not in text
        assert _fingerprint(workspace) == before

    with invocation_scope({"contacts"}, {"read", "write"}):
        for args in [("user", "--details"), ("user", "setup")]:
            code, out, err = invoke(workspace, *args, "--json")
            assert code and not out and json.loads(err)["code"] == "not_authorized"
            assert "PrivateMarker" not in err and "Tehničaru" not in err
    with local_terminal("yes"):
        success(workspace, "modules", "disable", "contacts")
    masked("inaccessible")
    result, shown = setup(workspace, "edit", *BLANK, expected=1)
    assert result["code"] == "module_disabled" and "PrivateMarker" not in shown
    with local_terminal("yes"):
        success(workspace, "modules", "enable", "contacts")
    file = workspace / ".cerebro" / user_settings.FILE
    file.chmod(0o644)
    masked("inaccessible")
    file.chmod(0o600)
    assert read(workspace)["name"] == "PrivateMarker"
    with local_terminal():
        success(workspace, "contacts", "delete", str(identifier))
    masked("deleted")
    result, _ = setup(workspace, "id", str(identifier), expected=1)
    assert result["code"] == "contact_deleted"
    setup(workspace, "new", "Replacement", "", *BLANK)
    assert read(workspace)["name"] == "Replacement"


def test_change_during_personal_confirmation_is_rejected(workspace):
    target = contacts.create_contact(workspace, "Original")
    result, _ = setup(
        workspace, "id", str(target["id"]), *PREFERENCES, expected=1,
        during=lambda: contacts.update_contact(workspace, target["id"], name="Changed"),
    )
    assert result["code"] == "confirmation_required"
    assert read(workspace) == {"state": "unconfigured"}
