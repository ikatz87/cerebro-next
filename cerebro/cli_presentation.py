"""Render Next CLI results without changing the frozen CLI's output contract."""

from dataclasses import dataclass, field
from datetime import datetime
import json
from shutil import get_terminal_size

from rich import box
from rich.console import Console
from rich.padding import Padding
from rich.table import Table
from rich.text import Text


_STATUSES = {"success", "error", "cancelled", "confirmation_required", "preview", "failed", "interrupted"}
_SKILL_DOCUMENTS = {"skill", "contacts skill", "graph skill", "learning skill"}
_INVENTORY_FIELDS = ("name", "status", "description", "error", "code")
_PAGE_FIELDS = ("returned_count", "matching_count", "count", "total", "limit", "offset",
                "next_offset", "next_before", "has_more")
_PROMINENT_FIELDS = (
    "id", "reference", "node_uid", "record_id", "local_id", "relationship_uid", "name",
    "title", "first_name", "last_name", "label", "module", "module_name", "entity_type", "type", "code",
    "severity", "status", "description", "preview",
)
_CONTROL = {code: f"\\x{code:02x}" for code in (*range(32), *range(127, 160)) if code not in (9, 10)}


def _text(value):
    return Text(str(value).translate(_CONTROL))


def _label(key):
    return " ".join(
        "SQLite" if part == "sqlite" else part.upper() if part in {"id", "uid", "url", "uuid"}
        else part.capitalize() if index == 0 else part
        for index, part in enumerate(key.split("_"))
    )


def _scalar(value):
    if value is None:
        return "—"
    if type(value) is bool:
        return "yes" if value else "no"
    return str(value)


def _present(value):
    return value is not None and value != "" and value != [] and value != {}


def _plain_list(value):
    return isinstance(value, list) and all(not isinstance(item, (dict, list)) for item in value)


def _cell(value):
    if isinstance(value, dict):
        return ", ".join(f"{_label(key)}: {_cell(item)}" for key, item in value.items() if _present(item))
    if isinstance(value, list):
        return ", ".join(map(_cell, value))
    return _scalar(value)


class ResultRenderer:
    """Render one result with literal user text and a width-aware layout."""

    def __init__(self, stream):
        width = get_terminal_size((100, 24)).columns
        self.console = Console(file=stream, width=max(width, 20), force_terminal=False,
                               color_system=None, highlight=False)

    def line(self, value, depth=0):
        self.console.print(_text("  " * depth + value), overflow="fold")

    def records(self, items, depth):
        if not items:
            self.line("No results.", depth)
            return
        if not all(isinstance(item, dict) for item in items):
            for value in items:
                if isinstance(value, (dict, list)):
                    self.value(value, depth + 1)
                else:
                    self.line(f"• {_scalar(value)}", depth)
            return

        keys = dict.fromkeys(key for row in items for key, value in row.items() if _present(value))
        columns = [key for key in _PROMINENT_FIELDS if key in keys][:4]
        if not columns:
            columns = list(keys)[:4]
        remaining = [key for key in keys if key not in columns]

        if not columns or self.console.width - depth * 2 < 55:
            for index, row in enumerate(items):
                if index:
                    self.line("")
                self.fields(row, depth)
            return

        table = Table(box=box.SIMPLE, show_edge=False, padding=(0, 1), collapse_padding=True)
        for key in columns:
            is_identity = key == "reference" or key == "id" or key.endswith(("_uid", "_id"))
            table.add_column(_label(key), overflow="fold", max_width=55 if is_identity else 35)
        if remaining:
            table.add_column("Details", overflow="fold")
        for row in items:
            cells = [_text(_cell(row[key])) if _present(row.get(key)) else Text("—") for key in columns]
            if remaining:
                details = [f"{_label(key)}: {_cell(row[key])}" for key in remaining if _present(row.get(key))]
                cells.append(_text("\n".join(details)))
            table.add_row(*cells)
        self.console.print(Padding(table, (0, 0, 0, depth * 2), expand=False))

    def fields(self, record, depth):
        pages = record.keys() & set(_PAGE_FIELDS) if "items" in record else ()
        for key, value in record.items():
            if key in pages or not _present(value) and value != []:
                continue
            if key == "items":
                self.records(value, depth)
            elif isinstance(value, dict) or isinstance(value, list) and not _plain_list(value):
                self.line(_label(key), depth)
                self.value(value, depth + 1)
            elif isinstance(value, list) and not value:
                self.line(f"{_label(key)}: " + ("No issues." if key == "issues" else "No results."), depth)
            else:
                self.line(f"{_label(key)}: {_cell(value)}", depth)
        if pages:
            fields = [f"{_label(key)}: {_scalar(record[key])}" for key in _PAGE_FIELDS
                      if key in pages and record[key] is not None]
            self.line("Page — " + " · ".join(fields), depth)

    def value(self, value, depth=0):
        if isinstance(value, dict):
            self.fields(value, depth)
        elif isinstance(value, list):
            self.records(value, depth)
        elif value is not None:
            self.line(_scalar(value), depth)

    def render(self, payload, command):
        status = payload["status"]
        if status == "cancelled":
            self.line("Operation cancelled.")
            return

        error = payload.get("error")
        details = {key: value for key, value in payload.items()
                   if key not in {"status", "operation", "error", "code", "message", "data"}}
        details = {key: value for key, value in details.items() if key != "warnings" or value}
        if status in {"error", "confirmation_required"}:
            if isinstance(error, dict):
                code, message = error.get("code"), error.get("message")
                details = {**error, **details}
                details.pop("code", None)
                details.pop("message", None)
            else:
                code, message = payload.get("code"), payload.get("message", error)
            label = "Error" if status == "error" else "Confirmation required"
            suffix = f" [{code}]" if code else ""
            self.line(f"{label}{suffix}: {message or 'The operation did not complete.'}")
        else:
            title = command or payload.get("operation", "").replace("_", " ")
            heading = title[0].upper() + title[1:] if title else "Success"
            self.line(f"{heading} preview" if status == "preview" else heading)
            if message := payload.get("message"):
                self.line(message)

        data = payload.get("data")
        if command == "calendar today" and status == "success":
            from cerebro.modules.calendar.temporal import parse_timezone

            zone = parse_timezone(data["timezone"])
            items = []
            for event in data["items"]:
                event = event.copy()
                for key in ("start_at", "end_at"):
                    if event.get(key) is not None:
                        event[key] = datetime.fromisoformat(event[key]).astimezone(zone).isoformat()
                items.append(event)
            data = {**data, "items": items}
        if command == "bills list" and status == "success":
            items = []
            for bill in data["items"]:
                missing = {key: _scalar(None) for key in ("amount", "total_paid", "remaining_amount")
                           if bill[key] is None}
                items.append({**bill, **missing})
            data = {**data, "items": items}
        if command == "modules list" and "modules" in details:
            data = []
            for entry in details.pop("modules"):
                item = {key: entry[key] for key in _INVENTORY_FIELDS if key in entry}
                if entry.get("command"):
                    item["name"] = entry["command"]
                data.append(item)
        if isinstance(data, dict) and "integrity" in data:
            self.line(f"Integrity: {_scalar(data['integrity'])}")
            data = {key: value for key, value in data.items() if key != "integrity"}
        self.value(data)
        self.fields(details, 0)


def _envelope(text):
    if not text.startswith("{"):
        return None
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if isinstance(value, dict) and isinstance(value.get("status"), str) and value["status"] in _STATUSES:
        return value
    return None


@dataclass
class OutputMode:
    json: bool = False
    help: bool = False
    raw: list[str] = field(default_factory=list)
    literal_document: bool = False
    workspace_shown: bool = False


class OutputStream:
    """Keep interactive prompts live and present only complete CLI result envelopes."""

    def __init__(self, stream, mode, command_name, *, stderr=False):
        self.stream = stream
        self.mode = mode
        self.command_name = command_name
        self.stderr = stderr
        self.skip_newline = False

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def write(self, output):
        if not isinstance(output, str):
            raise TypeError("CLI output must be text")
        if not output:
            return 0
        command = self.command_name()
        literal_document = command in _SKILL_DOCUMENTS and not self.stderr
        if self.mode.json and not self.mode.help and not self.stderr:
            self.mode.literal_document |= literal_document
            self.mode.raw.append(output)
        elif self.mode.json or self.mode.help or literal_document:
            self.stream.write(output)
        elif output == "\n" and self.skip_newline:
            self.skip_newline = False
        else:
            self.skip_newline = False
            if payload := _envelope(output):
                data = payload.get("data")
                if payload.get("operation") == "skill" and isinstance(data, dict) and "markdown" in data:
                    self.stream.write(data["markdown"])
                else:
                    renderer = ResultRenderer(self.stream)
                    from cerebro.core.cli_common import workspace_selection
                    selection = workspace_selection()
                    if selection is not None and not self.mode.workspace_shown:
                        renderer.line(f"Workspace: {selection.name or selection.root.name} [{selection.source}]")
                        renderer.line("")
                        self.mode.workspace_shown = True
                    renderer.render(payload, command)
                    self.skip_newline = not output.endswith("\n")
            else:
                self.stream.write(output)
        return len(output)

    def finish(self):
        output = "".join(self.mode.raw)
        if not output:
            return
        if self.mode.literal_document or _envelope(output) is None:
            body = output if self.mode.literal_document else output.rstrip("\n")
            output = json.dumps({"status": "success", "data": {"text": body}}, ensure_ascii=False) + "\n"
        self.stream.write(output)
        self.stream.flush()
