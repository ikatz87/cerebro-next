"""Render Next CLI results without changing the frozen CLI's output contract."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
import json
from shutil import get_terminal_size

import click
from rich import box
from rich.cells import cell_len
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
# Only summarize record views. Administrative results, approval prompts and
# arbitrary tool outputs must retain their own fields and context.
_RECORD_DOMAINS = {
    "assets", "bills", "calendar", "companies", "contacts", "inbox", "learning", "links", "notes",
    "organizations", "places", "projects", "shopping", "tasks", "timeline",
}
_PAGE_ACTIONS = {"list", "recent", "find", "search", "today", "tomorrow", "week", "month", "upcoming", "past",
                 "events", "structure", "context", "overview", "summary", "history"}
_RECORD_ACTIONS = {"get", "show", "create", "update", "add", "start", "finish", "reopen"}
_NAME_FIELDS = ("title", "name", "first_name", "label", "url")
_LEADING_FIELDS = (
    "title", "name", "first_name", "middle_name", "surname", "last_name", "label",
    "status", "availability", "progress_status", "record_type", "priority", "due_date", "due_at", "occurred_at",
    "observed_at", "activity_at", "purchased_at",
    "start_at", "end_at", "start_date", "end_date", "end_date_exclusive", "started_at", "ended_at", "completed_at",
    "all_day", "timezone", "location", "payment_date", "amount", "currency", "amount_kind", "total_paid",
    "remaining_amount", "quantity", "unit", "target_price", "purchase_price", "phone", "email", "company", "city", "url",
)
_TECHNICAL_FIELDS = {
    "created_at", "updated_at", "entity_uid", "node_uid", "relationship_uid", "current_revision_id",
    "current_revision_number", "content_revision", "version", "name_key", "project_id", "timeline_id", "branch_id",
    "parent_id", "type_id", "group_id", "provider_id", "category_id", "template_id", "list_id", "link_id", "bill_id",
}
_IDENTIFIERS = {"id", "local_id", "record_id", "entity_id", "entity_ref", "reference"}
_ALIASES = {"mobile_phone": "phone", "personal_email": "email", "path": "title", "preview": "title"}
_CONTROL = {code: f"\\x{code:02x}" for code in (*range(32), *range(127, 160)) if code not in (9, 10)}
# Keep line breaks, tabs and directional controls from changing the contact table layout.
_CONTACT_CONTROL = {
    **_CONTROL, 9: r"\x09", 10: r"\x0a",
    **{code: f"\\u{code:04x}" for code in (0x061C, 0x200E, 0x200F, *range(0x2028, 0x202F), *range(0x2066, 0x206A))},
}


def _text(value):
    return Text(str(value).translate(_CONTROL))


def _label(key):
    return " ".join(
        "SQLite" if part == "sqlite" else part.upper() if part in {"id", "uid", "url", "uuid", "utc"}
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


def _row_key(record):
    for key in (*_NAME_FIELDS, "payment_date", "observed_at"):
        if isinstance(record.get(key), str) and record[key]:
            return record[key]
    return ""


def _brief_record(record, *, identity):
    """Project a named record without shortening IDs or fetching more data."""
    if not _row_key(record) or record.get("error") or record.get("status") in (
        "invalid", "failed", "denied", "confirmation_required", "unavailable",
    ):
        return record
    result = {}
    for key in dict.fromkeys((*_LEADING_FIELDS, *record)):
        value = record.get(key)
        if key in ("amount", "total_paid", "remaining_amount") and key in record and value is None:
            # A missing bill balance is meaningful and must not look like zero.
            result[key] = _scalar(None)
            continue
        if not _present(value) or key in _TECHNICAL_FIELDS:
            continue
        if key in _ALIASES and value == record.get(_ALIASES[key]):
            continue
        if key in _IDENTIFIERS and not identity and type(value) is not int and not (
            key == "reference" and "payment_date" in record
        ):
            continue
        if key == "id" and identity and str(record.get("entity_ref", "")).endswith(f":{value}"):
            continue
        if value is False and key in {"all_day", "pinned", "is_favorite", "content_truncated", "description_truncated"}:
            continue
        if key == "list" and isinstance(value, dict):
            value = _brief_record(value, identity=identity)
        result[key] = value
    return result


def _brief_rows(rows, *, identities):
    if not all(isinstance(row, dict) for row in rows):
        return rows
    names = [" ".join(_row_key(row).casefold().split()) for row in rows]
    counts = Counter(names)
    return [_brief_record(row, identity=identities or counts[name] > 1) for row, name in zip(rows, names)]


def _short_contact_list(rows):
    # The positional list level isn't part of the command path or the result envelope.
    context = click.get_current_context(silent=True)
    if context and context.params.get("detail") in ("standard", "full"):
        return False
    return isinstance(rows, list) and bool(rows) and all(
        isinstance(row, dict) and type(row.get("id")) is int and isinstance(row.get("name"), str)
        and (row.get("surname") is None or isinstance(row["surname"], str))
        and row.get("status", "success") == "success" and not row.get("error") and not row.get("warnings")
        for row in rows
    )


def _timeline_id_hint(reference, references):
    """Show a distinguishing suffix for namesakes, never a shortened command argument."""
    identifier = str(reference).rsplit(":", 1)[-1]
    width = 8
    while width < len(identifier) and any(
        other != reference and str(other).endswith(identifier[-width:]) for other in references
    ):
        width += 1
    return "…" + identifier[-width:] if width < len(identifier) else identifier


def _timeline_connections(page):
    """Put each already-authorized summary next to its edge, keeping provenance and unavailable peers."""
    entities = page["entities"]
    if any(edge.get("entity_key") not in entities for edge in page["items"]):
        return
    sources = {}
    for edge in page["items"]:
        if "source_path" in edge:
            sources.setdefault(edge["source_path"], set()).add(edge["source_ref"])
    rows = []
    for edge in page["items"]:
        peer = entities[edge["entity_key"]]
        if peer.get("entity_ref", "").startswith("calendar:"):
            peer = _calendar_view(peer, False)
        relation = {key: value for key, value in edge.items() if key not in {"relationship_uid", "entity_key"}}
        if "source_path" in relation and len(sources[relation["source_path"]]) > 1:
            relation["source_id_hint"] = _timeline_id_hint(relation["source_ref"], sources[relation["source_path"]])
        if relation.get("provenance") == "direct" or "source_path" in relation:
            relation.pop("source_ref", None)
        rows.append({**peer, **relation})
    page["items"] = rows
    del page["entities"]


def _timeline_record(record, zone):
    from cerebro.modules.calendar import temporal

    result = _brief_record(record, identity=False).copy()
    for key in ("parent_ref", "node_uid", "entity_ref", "id", "created_at", "updated_at"):
        result.pop(key, None)
    if result.pop("deleted_at", None):
        result["in_trash"] = True
    for key in ("occurred_at", "started_at", "ended_at", "due_at", "completed_at"):
        value = result.get(key)
        if not isinstance(value, str) or "T" not in value:
            continue
        try:
            instant = datetime.fromisoformat(value)
            if instant.tzinfo is None:
                continue
            local = instant.astimezone(zone)
            result[key] = f"{local.isoformat(sep=' ')} {temporal.timezone_name(zone)}"
        except (ValueError, OverflowError):
            result["timezone_warning"] = "Cannot localize the timestamp. Showing the original value."
    return result


def _timeline_rows(rows, zone):
    # Only use identity when the available paths cannot distinguish namesakes.
    labels = [(_row_key(row).casefold(), row.get("surname"), row.get("path"), row.get("parent_path"),
               row.get("source_path")) for row in rows]
    references = [row.get("entity_ref") or row.get("id") or row.get("node_uid") for row in rows]
    namesakes = {}
    for label, reference in zip(labels, references):
        namesakes.setdefault(label, set()).add(reference)
    results = []
    for row, label, reference in zip(rows, labels, references):
        result = _timeline_record(row, zone)
        if reference and len(namesakes[label]) > 1:
            result["id_hint"] = _timeline_id_hint(reference, namesakes[label])
        results.append(result)
    return results


def _timeline_page(data, zone, *, nested=False):
    page = data.copy()
    if page.get("availability") == "limited":
        guidance = page["guidance"]
        if page.get("source_ref"):
            guidance = "Use Graph relationship pagination for the source shown in --details."
        return {"availability": "limited", "total": "unknown",
                "reason": page["reason"].replace("_", " "), "guidance": guidance}
    if "entities" in page and "items" in page:
        _timeline_connections(page)
    if page.get("items") == [] and page.get("truncated"):
        page["items"] = "No rows fit this budget."
    elif "items" in page:
        page["items"] = _timeline_rows(page["items"], zone)
    for key in ("entity", "timeline"):
        if key in page:
            page[key] = _timeline_record(page[key], zone)
    for key in ("branches", "recent_events", "connections", "history"):
        if key in page:
            page[key] = _timeline_page(page[key], zone, nested=True)
    if "history" in page:
        page["history_preview"] = page.pop("history")
    if scope := page.pop("scope", None):
        page.pop("descendants", None)
        if not nested:
            page["scope"] = ("selected event only" if scope["entity_ref"].startswith("timeline:event:")
                             else "including descendants" if scope["descendants"] else "direct only")
    if nested:
        page.pop("descendants", None)
    if filters := page.pop("filters", None):
        page["order"] = "newest first" if filters["recent"] else "oldest first"
        for key in ("occurred_from", "occurred_to"):
            if filters.get(key):
                page[key] = filters[key].replace("T", " ").replace("Z", " UTC")
    for key in ("budget_bytes", "required_item_bytes"):
        page.pop(key, None)
    if nested or "complete" in page:
        page.pop("truncated", None)
    if page.pop("complete", True) is False:
        sections = ", ".join(key.replace("_", " ") for key in page["incomplete_sections"])
        page["warning"] = f"Incomplete result ({sections}). See --details for exact scope and next steps."
    page.pop("incomplete_sections", None)
    instructions = []
    for name, descriptor in page.pop("continuations", {}).items():
        args = descriptor["arguments"]
        route = descriptor["operation"].removeprefix("cerebro_timeline_")
        options = ["--recent"] if args.get("recent") else []
        if args.get("descendants") is False:
            options.append("--no-descendants")
        target = "same Timeline" if route == "structure" else "same selection"
        if args.get("branch_id"):
            options.append("--branch-id (selected Branch)")
        for key in ("occurred_from", "occurred_to", "limit", "offset", "output_budget"):
            if key in args:
                options.append(f"--{key.replace('_', '-')} {args[key]}")
        instructions.append(f"{name.replace('_', ' ')} via {route} ({target}) {' '.join(options)}")
    if instructions:
        page["continue"] = instructions
    leading = {key: page[key] for key in ("entity", "timeline", "scope_title", "scope", "warning") if key in page}
    return {**leading, **page}


def _brief_page(data, command):
    """Keep continuation, coverage and warning fields adjacent to the returned rows."""
    page = data.copy()
    identities = command.split()[-1] in {"search", "find", "structure"}
    for key in ("items", "records", "contacts"):
        if isinstance(page.get(key), list):
            page[key] = _brief_rows(page[key], identities=identities)
    if command == "search" and "modules" in page:
        # Keep every skipped or failed provider visible.
        outcomes = [item for item in page["modules"] if item.get("status") != "searched" or item.get("warnings")]
        if outcomes:
            page["modules"] = outcomes
        else:
            del page["modules"]
    if command in {"projects context", "projects summary"}:
        memory = page.get("memory", {})
        page["memory"] = {key: value for key, value in memory.items() if not key.endswith("_at")}
        if "active_counts_by_type" in memory:
            page["memory"]["active_counts_by_type"] = {
                kind: count for kind, count in memory["active_counts_by_type"].items() if count
            }
        if "records" in page:
            page = {"project": page["project"], "records": page["records"], **page}
            for key in ("limit", "max_chars"):
                if key in page.get("filters", {}):
                    page[key] = page["filters"][key]
    for key in ("project", "entity", "timeline", "list"):
        if isinstance(page.get(key), dict):
            page[key] = _brief_record(page[key], identity=False)
    page.pop("filters", None)
    return page


def _calendar_view(data, details):
    """Use the response zone for a page and the event's zone or host policy for one event."""
    from cerebro.module_sdk import ModuleError
    from cerebro.modules.calendar import temporal

    page = "items" in data

    def all_day(event):
        if event.get("end_date") is None:
            return event
        return {"end_date_exclusive" if key == "end_date" else key: value for key, value in event.items()}

    if not page and data.get("all_day"):
        return all_day(data)
    if not page and not data.get("start_at"):
        return data
    try:
        if page:
            zone = temporal.parse_timezone(data.get("timezone"))
        else:
            zone, source = temporal.effective_timezone(data.get("timezone"))
    except ModuleError:
        return {**data, "timezone_warning": "View timezone unavailable. Showing original timestamps."}

    def local(event):
        if event.get("all_day"):
            return all_day(event)
        result = event.copy()
        if page and "timezone" in result:
            event_zone = result.pop("timezone")
            if details:
                result["event_timezone"] = event_zone
        converted = {}
        for key in ("start_at", "end_at"):
            if event.get(key) is None:
                continue
            try:
                instant = datetime.fromisoformat(event[key])
                if instant.tzinfo is None:
                    raise ValueError
                converted[key] = instant.astimezone(zone).isoformat()
            except (TypeError, ValueError, OverflowError):
                result["timezone_warning"] = "Cannot localize the event. Showing original timestamps."
                return result
            if details:
                converted[f"{key}_utc"] = event[key]
        return {**result, **converted}

    if not page:
        result = local(data)
        result["timezone"] = temporal.timezone_name(zone)
        if details:
            result["timezone_source"] = source
        return result
    result = {"timezone": data["timezone"], **data, "items": [local(item) for item in data["items"]]}
    if not details:
        result.pop("timezone_source", None)
        result.pop("reference_datetime", None)
        if isinstance(result.get("period"), dict):
            result["period"] = {key: value for key, value in data["period"].items()
                                if key in {"start_date", "end_date_exclusive"} and value is not None}
    return result


class ResultRenderer:
    """Render one result with literal user text and a width-aware layout."""

    def __init__(self, stream, *, details=False):
        width = get_terminal_size((100, 24)).columns
        self.console = Console(file=stream, width=max(width, 20), force_terminal=False,
                               color_system=None, highlight=False)
        self.details = details
        self.brief = False

    def line(self, value, depth=0):
        self.console.print(_text("  " * depth + value), overflow="fold")

    def contact_table(self, rows):
        gap = 2
        table = Table(box=None, pad_edge=False, padding=(0, gap, 0, 0))
        # Keep IDs intact while leaving both flexible columns room for their headers.
        id_limit = self.console.width - gap - 2 * max(len("Name") + gap, len("Surname"))
        id_width = max(len("ID"), max(len(str(row["id"])) for row in rows))
        table.add_column("ID", width=min(id_width, id_limit), overflow="fold")
        table.add_column("Name", overflow="fold")
        table.add_column("Surname", overflow="fold")
        for row in rows:
            name = Text(row["name"].translate(_CONTACT_CONTROL))
            surname = Text((row.get("surname") or "—").translate(_CONTACT_CONTROL))
            table.add_row(_text(row["id"]), name, surname)
        self.console.print(table)

    def brief_row(self, row, depth):
        """Keep short fields together without splitting dates or IDs across table columns."""
        line = ""
        prefix = "• "
        for key, value in row.items():
            if not _present(value):
                continue
            field = _cell(value) if not line and key in _NAME_FIELDS else f"{_label(key)}: {_cell(value)}"
            if line and ("\n" in line or "\n" in field or
                         cell_len(line + " · " + field) + depth * 2 > self.console.width):
                self.line(line, depth)
                line = ""
                prefix = "  "
            line = f"{line} · {field}" if line else prefix + field
        if line:
            self.line(line, depth)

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

        if self.brief and all(_row_key(row) or row.get("availability") for row in items):
            for row in items:
                self.brief_row(row, depth)
            return
        keys = dict.fromkeys(key for row in items for key, value in row.items() if _present(value))
        columns = [key for key in _PROMINENT_FIELDS if key in keys][:4]
        if not columns:
            columns = list(keys)[:4]
        remaining = [key for key in keys if key not in columns]

        if self.details or not columns or self.console.width - depth * 2 < 55:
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
            if key in pages or not self.details and not _present(value) and value != []:
                continue
            if key == "records" and value == [] and record.get("matching_count"):
                self.line("No records returned.", depth)
            elif key == "items" and isinstance(value, list):
                self.records(value, depth)
            elif self.details and not _present(value):
                self.line(f"{_label(key)}: {_scalar(value)}", depth)
            elif isinstance(value, dict) or isinstance(value, list) and not _plain_list(value):
                self.line(_label(key), depth)
                self.value(value, depth + 1)
            elif isinstance(value, list) and not value:
                self.line(f"{_label(key)}: " + ("No issues." if key == "issues" else "No results."), depth)
            else:
                self.line(f"{_label(key)}: {_cell(value)}", depth)
        if pages:
            fields = [f"{_label(key)}: {_scalar(record[key])}" for key in _PAGE_FIELDS
                      if key in pages and (self.details or record[key] is not None)]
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
        preview = payload.get("preview")
        if (command == "workspace migrate" and status == "success" and not self.details
                and isinstance(preview, dict) and preview.get("module") == "contacts"
                and preview.get("source_schema") == 9 and preview.get("target_schema") == 10):
            self.line("Contacts migration preview")
            self.line(f"Schema: {preview['source_schema']} to {preview['target_schema']}")
            self.line(f"Target: {preview['root']}")
            self.line(f"Safe relationships: {preview['safe_count']}")
            self.line(f"Needs decisions: {preview['unresolved_count']}")
            if preview["unresolved_count"]:
                self.line("Owner decision required.")
                self.line(preview["owner_decision"])
            if "mapped" in preview:
                self.line(f"Proposed mappings: {len(preview['mapped'])}")
                self.line(f"Proposed new types: {len(preview['new_types'])}")
            if preview["complete"]:
                self.line("Local owner confirmation required to apply.")
            self.line("No changes made.")
            return

        error = payload.get("error")
        details = {key: value for key, value in payload.items()
                   if key not in {"status", "operation", "error", "code", "message", "data"}}
        details = {key: value for key, value in details.items() if key != "warnings" or value}
        if status in {"success", "preview", "cancelled"}:
            for key in ("error", "code"):
                if key in payload:
                    details[key] = payload[key]
        if status == "cancelled":
            self.line("Operation cancelled.")
            if message := payload.get("message"):
                self.line(message)
        elif status in {"error", "confirmation_required", "failed", "interrupted"}:
            if isinstance(error, dict):
                code = error.get("code") or payload.get("code")
                message = error.get("message") or payload.get("message")
                details = {**error, **details}
                details.pop("code", None)
                details.pop("message", None)
            else:
                code, message = payload.get("code"), payload.get("message", error)
            label = status.replace("_", " ").capitalize()
            suffix = f" [{code}]" if code else ""
            self.line(f"{label}{suffix}: {message or 'The operation did not complete.'}")
        else:
            title = command or payload.get("operation", "").replace("_", " ")
            heading = title[0].upper() + title[1:] if title else "Success"
            self.line(f"{heading} preview" if status == "preview" else heading)
            if message := payload.get("message"):
                self.line(message)

        data = payload.get("data")
        if status == "success" and command == "init":
            self.line("Run cerebro user setup to choose a contact and preferences (optional, private workspaces only).")
        if status == "success" and command == "user":
            messages = {
                "unconfigured": "No contact selected. Run cerebro user setup in a private workspace.",
                "inaccessible": "User settings or Contacts are inaccessible. Check workspace access and module status.",
                "deleted": "The linked contact is deleted. Run cerebro user setup to choose another contact.",
            }
            if data["state"] in messages:
                self.line(messages[data["state"]])
            else:
                self.line("Local preferences only. Sender identity is unverified.")
                for key, value in data.items():
                    if key == "state":
                        continue
                    if key == "contact":
                        self.fields(value, 0)
                    else:
                        self.line(f"{_label(key)}: {_scalar(value)}")
            return
        route = command.removeprefix("modules ")
        domain = route.partition(" ")[0]
        action = route.rpartition(" ")[2]
        self.brief = status == "success" and not self.details and (
            (domain in _RECORD_DOMAINS and action in _PAGE_ACTIONS | _RECORD_ACTIONS)
            or route in {"search", "entity get"}
        )
        if status == "success" and isinstance(data, dict):
            if domain == "calendar":
                data = _calendar_view(data, self.details)
            elif route in {"tasks get", "tasks list", "tasks find", "tasks search", "tasks trash list"}:
                from cerebro.modules.tasks import service as tasks_service

                data = tasks_service.local_review(data)
            elif route == "entity get" and data.get("module") == "calendar":
                data = {**data, "record": _calendar_view(data["record"], self.details)}
        if self.brief:
            if domain == "contacts":
                if "contact" in details:
                    details["contact"] = _brief_record(details["contact"], identity=True)
                if route == "contacts list" and _short_contact_list(details.get("contacts")):
                    self.contact_table(details.pop("contacts"))
                elif "contacts" in details:
                    details["contacts"] = _brief_rows(details["contacts"], identities=True)
            if isinstance(data, dict):
                if domain == "timeline":
                    from cerebro.modules.calendar import temporal

                    zone, _ = temporal.effective_timezone(None)
                    data = (_timeline_page(data, zone) if action in _PAGE_ACTIONS
                            else _timeline_record(data, zone))
                elif route == "entity get":
                    data = {"record": _brief_record(data["record"], identity=False),
                            **{key: value for key, value in data.items() if key != "record"}}
                elif "items" in data or route in {"projects context", "projects summary", "timeline overview"}:
                    data = _brief_page(data, route)
                elif action in _RECORD_ACTIONS:
                    data = _brief_record(data, identity=True)
        if command == "modules list" and status == "success" and not self.details and "modules" in details:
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
    details: bool = False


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
                    renderer = ResultRenderer(self.stream, details=self.mode.details)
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
