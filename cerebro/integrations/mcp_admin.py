"""Trusted administration of persistent MCP bindings and generic client JSON."""

from copy import deepcopy
import json

from cerebro.core.profiles import ProfileError
from cerebro.core.workspaces import select
from . import mcp_bindings as bindings


def configure_parser(commands):
    from .hermes_mcp import configure_parser as configure_hermes
    configure_hermes(commands)
    administration = commands.add_parser("binding", help="Administer explicit persistent MCP grants.", allow_abbrev=False)
    actions = administration.add_subparsers(dest="action", required=True)
    for name in ("create", "update"):
        action = actions.add_parser(name, allow_abbrev=False)
        if name == "update":
            action.add_argument("identity")
        selection = action.add_mutually_exclusive_group(required=True)
        selection.add_argument("--workspace", help="Administrative workspace name or UUID.")
        selection.add_argument("--directory", help="Explicit canonical registered workspace path.")
        action.add_argument("--client-profile", required=True)
        action.add_argument("--module", action="append", required=True)
        action.add_argument("--allow-write", action="store_true")
        action.add_argument("--share", action="store_true", help="Explicitly authorize access alongside other client profiles.")
        action.add_argument("--yes", "-y", action="store_true", help="Authorize this complete binding grant.")
    for name in ("show", "revoke"):
        action = actions.add_parser(name, allow_abbrev=False)
        action.add_argument("identity")
        if name == "revoke":
            action.add_argument("--yes", "-y", action="store_true")
    actions.add_parser("list", allow_abbrev=False)
    config = commands.add_parser("config", help="Print generic MCP client JSON without editing client files.", allow_abbrev=False)
    config.add_argument("--binding", required=True)


def execute(prefix, options):
    if prefix is None:
        raise ProfileError("Binding administration requires a managed installation.", "invalid_binding")
    if options.command in {"install", "update", "status", "uninstall"}:
        from .hermes_mcp import execute as execute_hermes
        return execute_hermes(prefix, options)
    if options.command == "config":
        return bindings.configuration(prefix, options.binding)
    action = options.action
    if action in {"create", "update", "revoke"} and not options.yes:
        raise ProfileError("Specify --yes to authorize binding changes.", "confirmation_required")
    if action in {"create", "update"}:
        root = select(options.workspace, options.directory)
        return bindings.authorize(prefix, root, options.client_profile, options.module,
                                  allow_write=options.allow_write, share=options.share,
                                  identity=getattr(options, "identity", None))
    if action == "revoke":
        return bindings.revoke(prefix, options.identity)
    with bindings.store() as state:
        if action == "show":
            return deepcopy(bindings.lookup(state, options.identity))
        return deepcopy(state["bindings"])


def emit(prefix, options):
    try:
        result = execute(prefix, options)
    except (ProfileError, OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "code": getattr(exc, "code", "invalid_binding"),
                          "message": str(exc)}))
        return 1
    print(json.dumps({"status": "success", "data": result}, ensure_ascii=False))
    return 0
