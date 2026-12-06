"""Trusted administration of persistent MCP bindings and generic client JSON."""

import json
import sys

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
        action.add_argument("identity", metavar="BINDING_UUID")
        if name == "revoke":
            action.description = "Permanently revoke an owner-authorized MCP binding."
            action.add_argument("--expected-installation-id", metavar="INSTALLATION_UUID",
                                help="Require this exact recorded installation ID when revoking a stale binding.")
            action.add_argument("--yes", "-y", action="store_true", help="Confirm permanent revocation.")
        else:
            action.description = "Inspect a binding's recorded installation and active, revoked or stale status."
    actions.add_parser("list", description="List active, revoked and stale bindings.", allow_abbrev=False)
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
        if action == "revoke" and options.expected_installation_id is not None:
            plan = bindings.inspect(prefix, options.identity)
            print(json.dumps({"plan": {"action": "revoke", "binding": plan,
                                       "expected_installation_id": options.expected_installation_id}}), file=sys.stderr)
        raise ProfileError("Specify --yes to authorize binding changes.", "confirmation_required")
    if action in {"create", "update"}:
        root = select(options.workspace, options.directory)
        return bindings.authorize(prefix, root, options.client_profile, options.module,
                                  allow_write=options.allow_write, share=options.share,
                                  identity=getattr(options, "identity", None))
    if action == "revoke":
        return bindings.revoke(prefix, options.identity, expected_installation_id=options.expected_installation_id)
    return bindings.inspect(prefix, getattr(options, "identity", None))


def emit(prefix, options):
    try:
        result = execute(prefix, options)
    except (ProfileError, OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "code": getattr(exc, "code", "invalid_binding"),
                          "message": str(exc)}))
        return 1
    print(json.dumps({"status": "success", "data": result}, ensure_ascii=False))
    return 0
