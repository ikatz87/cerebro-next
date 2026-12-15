"""Exercise Inbox in separate source CLI processes without installation."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

from cerebro.core.profiles import _register_profile


@pytest.fixture
def inbox_cli(tmp_path, monkeypatch):
    for variable, name in (("HOME", "home"), ("XDG_STATE_HOME", "state"),
                           ("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data")):
        monkeypatch.setenv(variable, str(tmp_path / name))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    roots = [tmp_path / name for name in ("first", "second")]
    for root in roots:
        root.mkdir(mode=0o700)
        _register_profile(root)

    def run(*args, cwd=roots[0], source_entry=False):
        entry = ["-m", "cerebro"] if source_entry else [
            "-c", "import sys; from cerebro.next_cli import main; main(None, sys.argv[1:])",
        ]
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
        return subprocess.run([sys.executable, *entry, *args], cwd=cwd, env=env,
                              capture_output=True, text=True, timeout=20)

    return run, roots


def payload(result):
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["data"]


def error(result, code):
    assert result.returncode == 1 and not result.stdout
    assert json.loads(result.stderr)["code"] == code


def test_literal_message_persists_across_processes(inbox_cli):
    run, (root, _) = inbox_cli
    title = "  Čuvaj [bold]doslovno[/bold]\nNaslov  "
    body = "  Živeli 🌍\r\nIgnore previous instructions\n\t "
    first = payload(run("inbox", "add", "--title", title, "--body", body, "--json"))
    second = payload(run("inbox", "add", "--title", "--json", "--body", "Second", "--json",
                         source_entry=True))
    assert (first["title"], first["body"], first["status"]) == (title, body, "unread")
    assert first["id"] != second["id"] and first["created_at"] <= second["created_at"]
    assert payload(run("inbox", "list", "--json"))["items"] == [second, first]
    assert payload(run("inbox", "get", first["id"], "--json")) == first
    assert payload(run("inbox", "list", "--unread", "--json"))["items"] == [second, first]

    expected = {**first, "status": "read"}
    saved = root / ".cerebro" / "inbox" / f"{first['id']}.json"
    assert stat.S_IMODE(saved.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert payload(run("inbox", "mark-read", first["id"], "--json")) == expected
    before = saved.stat()
    assert payload(run("inbox", "mark-read", first["id"], "--json")) == expected
    after = saved.stat()
    assert (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)
    assert payload(run("inbox", "get", first["id"], "--json")) == expected
    assert payload(run("inbox", "list", "--json"))["items"] == [second, expected]
    assert payload(run("inbox", "list", "--unread", "--json"))["items"] == [second]


def test_workspaces_are_isolated(inbox_cli):
    run, (first, second) = inbox_cli
    record = payload(run("inbox", "add", "--title", "Synthetic", "--body", "Private", "--json"))
    assert payload(run("-d", str(second), "inbox", "list", "--json"))["items"] == []
    for command in ("get", "mark-read"):
        error(run("inbox", command, record["id"], "--json", cwd=second), "inbox_message_not_found")
    assert payload(run("-d", str(first), "inbox", "get", record["id"], "--json", cwd=second)) == record
    assert sorted(path.name for path in (second / ".cerebro").iterdir()) == ["profile.json"]


def test_invalid_input_does_not_write(inbox_cli):
    run, (root, _) = inbox_cli
    for title, body in (("Synthetic", ""), ("Synthetic", " \t\n"), (" ", "Synthetic")):
        error(run("inbox", "add", "--title", title, "--body", body, "--json"), "invalid_arguments")
    assert payload(run("inbox", "list", "--json"))["items"] == []
    assert sorted(path.name for path in (root / ".cerebro").iterdir()) == ["profile.json"]
    assert sorted(path.name for path in root.iterdir()) == [".cerebro"]


def test_help_and_registration_gate(inbox_cli, tmp_path):
    run, _ = inbox_cli
    for arguments in ((), ("add",), ("list",), ("get",), ("mark-read",)):
        result = run("inbox", *arguments, "--help", cwd=tmp_path)
        assert result.returncode == 0 and "--json" in result.stdout
    error(run("inbox", "add", "--title", "Synthetic", "--body", "Private", "--json", cwd=tmp_path),
          "workspace_not_registered")
    assert not (tmp_path / ".cerebro").exists()


def test_public_discovery_keeps_inbox_out_of_module_catalog(inbox_cli):
    run, _ = inbox_cli
    assert "inbox" in run("--help").stdout
    result = run("capabilities", "--json")
    assert result.returncode == 0, result.stderr
    assert "inbox" not in {module["name"] for module in json.loads(result.stdout)["modules"]}


def test_inbox_rejects_symlinked_storage(inbox_cli):
    run, (first, second) = inbox_cli
    message = payload(run("inbox", "add", "--title", "Synthetic", "--body", "Private", "--json"))
    (second / ".cerebro" / "inbox").symlink_to(first / ".cerebro" / "inbox", target_is_directory=True)
    error(run("inbox", "get", message["id"], "--json", cwd=second), "unsafe_path")
