"""CLI commands for the local workspace Inbox."""

from typing import Annotated

import typer

from . import inbox
from .cli_common import JsonCommand, JsonGroup, module_result


app = typer.Typer(cls=JsonGroup, help="Store and read local workspace messages.")
JsonOption = Annotated[bool, typer.Option("--json", help="Emit the structured JSON result.")]


@app.command(cls=JsonCommand)
def add(
    title: Annotated[str, typer.Option("--title", help="Literal message title.")],
    body: Annotated[str, typer.Option("--body", help="Literal message body.")],
    json_output: JsonOption = False,
):
    """Add an unread message."""
    module_result("inbox.add", inbox.add, title, body)


@app.command("list", cls=JsonCommand)
def list_messages(
    unread: Annotated[bool, typer.Option("--unread", help="Only show unread messages.")] = False,
    json_output: JsonOption = False,
):
    """List messages, newest first."""
    module_result("inbox.list", inbox.list_messages, unread=unread, items=True)


@app.command(cls=JsonCommand)
def get(message_id: Annotated[str, typer.Argument(metavar="ID")], json_output: JsonOption = False):
    """Read a message without changing its status."""
    module_result("inbox.get", inbox.get, message_id)


@app.command("mark-read", cls=JsonCommand)
def mark_read(message_id: Annotated[str, typer.Argument(metavar="ID")], json_output: JsonOption = False):
    """Mark a message as read."""
    module_result("inbox.mark-read", inbox.mark_read, message_id)
