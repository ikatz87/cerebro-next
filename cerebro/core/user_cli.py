"""Local CLI for an optional workspace contact and addressing preferences."""

import json
import os
import re
import sys
from typing import Annotated

import typer

from cerebro.modules import contacts

from . import user_settings as settings
from .access import require_local_owner
from .cli_common import JsonCommand, JsonGroup, module_error, module_result, resolve_workspace
from .cli_decisions import changed, decide, display, reviewed_change
from .profiles import ProfileError


app = typer.Typer(cls=JsonGroup, help=(
    "Show the private workspace contact and addressing preferences. "
    "Run cerebro user setup to choose a contact or edit preferences. This does not verify a sender."
))
JsonOption = Annotated[bool, typer.Option("--json", help="Emit the structured JSON result.")]
_LABELS = {
    "preferred_address": "Preferred form of address", "relationship": "Relationship label",
    "language": "Language", "style": "Reply style", "timezone": "Time zone (IANA, e.g. Europe/Belgrade)",
}


@app.callback(invoke_without_command=True)
def user(
    ctx: typer.Context,
    details: Annotated[bool, typer.Option("--details", help="Include the contact reference, nickname, city and company.")] = False,
    json_output: JsonOption = False,
):
    try:
        require_local_owner()
        if ctx.invoked_subcommand is not None:
            return
        root = resolve_workspace()
        data = settings.summary(root, details=details or ctx.meta.get("cerebro_details", False))
    except ProfileError as exc:
        if exc.code != "workspace_initialization_incomplete":
            module_error(str(exc), exc.code)
        data = {"state": "inaccessible"}
    typer.echo(json.dumps({"status": "success", "operation": "user", "data": data}, ensure_ascii=False))


def _show(message, *, nl=True):
    """Keep personal prompts and search matches off redirected diagnostics and JSON streams."""
    fd = sys.stdin.fileno()
    output = os.open(os.ttyname(fd), os.O_WRONLY | os.O_NOCTTY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(output, "w", encoding="utf-8") as stream:
        if not stream.isatty() or not os.path.samestat(os.fstat(fd), os.fstat(output)):
            changed()
        typer.echo(message, file=stream, nl=nl)


def _ask(prompt, *, optional=False):
    _show(prompt + ": ", nl=False)
    line = sys.stdin.readline(1025)
    if not line or not line.endswith("\n"):
        raise EOFError
    value = line.strip()
    if not value and not optional:
        raise EOFError
    return value


def _literal(value):
    return display(json.dumps(value, ensure_ascii=False))


def _describe(contact):
    name = " ".join(_literal(contact[key]) for key in ("name", "surname") if contact.get(key))
    hints = []
    for key in ("city", "company"):
        if value := contact.get(key):
            hints.append(f"{key}={_literal(value if len(value) <= 60 else value[:59] + '…')}")
    return " · ".join([f"contacts:contact:{contact['id']} {name}", *hints])


def _select(root, value, choices=None):
    match = re.fullmatch(r"(?:contacts:contact:)?([1-9][0-9]{0,18})", value)
    if not match:
        raise ProfileError("Enter an exact Contacts ID or contacts:contact:ID.", "invalid_contact_id")
    contact_id = int(match[1])
    if choices is not None and contact_id not in choices:
        raise ProfileError("Choose an ID from the displayed matches.", "invalid_contact_id")
    contact = contacts.user_contact(root, contact_id)
    if contact["deleted"]:
        raise ProfileError("This contact is deleted. Choose an active contact.", "contact_deleted")
    if choices is not None and _describe(contact) != choices[contact_id]:
        changed()
    return contact


def _matches(root, name, surname=None):
    contacts.require_user_contacts(root)
    records = contacts.find_contacts(root, name=name, surname=surname, limit=20, readonly=True)
    return {item["id"]: _describe(item) for item in records}


def _choose(root, current):
    options = "search, id or new"
    if current and not current["deleted"]:
        _show("Current link " + _describe(current))
        options = "edit, search, id or new"
    elif current:
        _show("The linked contact is deleted. Choose a replacement to continue.")
    action = _ask(f"Choose {options} (Enter cancels)")
    if action == "edit" and current and not current["deleted"]:
        return current, None, None
    if action == "id":
        return _select(root, _ask("Contacts ID or contacts:contact:ID")), None, None
    if action not in ("search", "new"):
        raise ProfileError(f"Choose {options}.", "invalid_arguments")

    create = None
    if action == "new":
        name = _ask("Given name or alias (Enter cancels)")
        surname = _ask("Surname (optional)", optional=True) or None
        if any(value and (not value.isprintable() or len(value) > 100) for value in (name, surname)):
            raise ProfileError("Use up to 100 printable characters per name.", "invalid_contact")
        create = {"name": name, "surname": surname}
        choices = _matches(root, **create)
    else:
        choices = _matches(root, _ask("Part of a given name or surname"))
    if choices:
        _show("Matching contacts (up to 20)")
        for line in choices.values():
            _show(line)
        question = "Enter a listed ID"
        if create:
            question += " or type new for a different person"
        value = _ask(question + " (Enter cancels)")
        if not create or value != "new":
            return _select(root, value, choices), None, None
    if not create:
        raise ProfileError("No match. Try a shorter name, an exact ID or new.", "contact_not_found")
    return None, create, choices


def _preferences(previous):
    _show("Preferences are optional. Enter keeps the displayed value. A single - clears it.")
    values = {}
    for key, label in _LABELS.items():
        old = previous.get(key)
        shown = _literal(old) if old else "unset"
        value = _ask(f"{label} [{shown}]", optional=True)
        values[key] = None if value == "-" else value or old
    settings.validate_preferences(values)
    return values


def _setup(root):
    # Keep interactive input and all data collection outside the mutation scope.
    decide(root, None)
    original = settings.binding(root, setup=True)
    identity, saved, current = original
    try:
        target, create, choices = _choose(root, current)
        keeping = target is not None and target == current
        preferences = _preferences(saved if keeping else {})
    except (EOFError, KeyboardInterrupt):
        return None

    def inspect():
        if settings.binding(root, setup=True) != original:
            changed()
        if create:
            if _matches(root, **create) != choices:
                changed()
        elif _select(root, str(target["id"])) != target:
            changed()
        return original

    def describe(_):
        if keeping:
            effect = "Update addressing preferences for " + _describe(target)
        else:
            effect = ""
            if saved:
                source = "a deleted contact" if current["deleted"] else f"contacts:contact:{current['id']}"
                effect = f"Replace the previous link to {source} and its preferences. The old contact is unchanged. "
            if create:
                effect += f"Create a Contacts record and link it as the workspace user {_literal(create)}"
            else:
                effect += "Link the workspace user to " + _describe(target)
        return (f"{effect}. Save preferences {_literal(preferences)}. "
                "Local user reads will show these details. This grants no rights and does not verify a sender.")

    return reviewed_change(
        root, inspect, describe,
        lambda _: settings.save(root, identity, preferences, contact=target, create=create),
    )


@app.command(cls=JsonCommand)
def setup(json_output: JsonOption = False):
    """Search or enter a Contacts ID, create a contact, change the link or edit preferences.
    Review the effect in your local terminal. Type yes to save or press Enter to cancel.
    """
    module_result("user.setup", _setup)
