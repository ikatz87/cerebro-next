"""Cerebro CLI; lifecycle commands never discover or execute skills."""

from copy import copy
import importlib.util
from enum import Enum
from importlib.metadata import PackageNotFoundError, version as package_version
import json
import os
from pathlib import Path
import sys
from typing import Annotated

import click
import typer
from typer.core import TyperGroup
from rich.console import Console
from rich.table import Table

if __package__:
    from .cli_common import JsonCommand, JsonGroup, argument_error, module_error, resolve_workspace, select_query
    from .cli_decisions import decide, reviewed_change
    from .cli_uninstall import (
        CliUninstallError, build_plan as build_cli_plan,
        execute_plan as execute_cli_plan,
    )
    from .modules import (
        install_module as install_workspace_module, build_module_plan, execute_module_plan, list_modules,
        module_info, install_new_workspace_module,
    )
    from .profiles import ProfileError, require_registration
    from ..modules.contacts import (
        create_contact, list_contacts, get_contact, find_contacts,
        update_contact, remove_relation, contacts_stats as get_contacts_stats, recent_contacts,
        change_trash_state, deletion_preview, trash_contacts, contacts_audit,
    )
    from ..modules import contacts_relations as relation_service
    from .service_manager import ServiceManager, ServiceStatus
    from .uninstall import UninstallError, build_plan, execute_plan
else:
    from cli_common import JsonCommand, JsonGroup, argument_error, module_error, resolve_workspace, select_query
    from profiles import ProfileError
    from service_manager import ServiceManager, ServiceStatus
    from uninstall import UninstallError, build_plan, execute_plan

    def unavailable_module(*args, **kwargs):
        raise ProfileError("Module commands require the packaged Cerebro CLI; legacy service wrappers are unsupported.")

    create_contact = list_contacts = require_registration = unavailable_module

    CliUninstallError = UninstallError
    build_cli_plan = execute_cli_plan = unavailable_module
    install_workspace_module = build_module_plan = execute_module_plan = list_modules = module_info = install_new_workspace_module = unavailable_module
    get_contact = find_contacts = update_contact = get_contacts_stats = recent_contacts = unavailable_module
    remove_relation = unavailable_module


service_app = typer.Typer(help="Manage the Cerebro background service.")
console = Console()
sm = ServiceManager()
contacts_app = typer.Typer(help="Manage personal knowledge in the current workspace Contacts database.")


class EngineGroup(TyperGroup):
    """Resolve user IDs only on explicit invocation. Keep the static catalog independent."""

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except click.UsageError as exc:
            argument_error(exc, ctx, exit_code=2)

    def get_command(self, ctx, cmd_name):
        if cmd_name not in self.commands:
            module_error(f"Unknown command or module: {cmd_name}. Run cerebro --help or cerebro modules list.",
                         "unknown_command")
        return super().get_command(ctx, cmd_name)

    def resolve_command(self, ctx, args):
        if (__package__ and args and args[0] not in self.commands
                and args[0].startswith(("user.", "demo."))):
            from .dynamic_module_cli import resolve_module

            return args[0], resolve_module(ctx, args[0], args[1:]), args[1:]
        return super().resolve_command(ctx, args)

    def format_help(self, ctx, formatter):
        if not __package__:
            return super().format_help(ctx, formatter)

        from .cli_help import workspace_help

        hidden, note = workspace_help()
        view = copy(self)
        view.commands = {name: command for name, command in self.commands.items() if name not in hidden}
        view.epilog = note
        return TyperGroup.format_help(view, ctx, formatter)


app = typer.Typer(
    help="Cerebro — CLI engine for AI agents. Local-first personal and household assistant. "
         "Run cerebro skill for workflows and cerebro capabilities for the catalog and workspace status.",
    add_completion=False, cls=EngineGroup,
)


modules_app = typer.Typer(help="Browse and enable or disable built-in modules. Run list for workspace status.")


@modules_app.callback()
def modules_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", is_eager=True, help="Workspace directory; defaults to CWD.")] = None,
) -> None:
    """Select an explicit workspace or the exact current working directory."""


@contacts_app.callback()
def contacts_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", is_eager=True,
                                                  help="Exact workspace directory; defaults to CWD.")] = None,
) -> None:
    """Use Contacts in the selected workspace; read skill for agent workflows."""


class ContactsCommand(JsonCommand):
    """Check workspace availability only when running an executable command."""

    def invoke(self, ctx):
        try:
            root = resolve_workspace()
            entries = list_modules(root)
            contacts = next(entry for entry in entries if entry["name"] == "contacts")
            if contacts.get("disabled"):
                raise ProfileError("Contacts is disabled. Run cerebro modules enable contacts.", "module_disabled")
            if contacts["status"] != "installed" and not contacts.get("legacy_database"):
                require_registration(root)
                raise ProfileError(
                    "Contacts is available but not installed in the current workspace. "
                    "Run cerebro init in the workspace. List modules with cerebro modules list.",
                    "module_not_installed",
                )
        except (ProfileError, OSError) as exc:
            if (getattr(exc, "code", None) == "workspace_initialization_incomplete"
                    and ctx.parent is not None and ctx.parent.info_name == "relations"):
                module_error(
                    "Workspace initialization is incomplete. Relationship commands require a new workspace "
                    "with the current Contacts schema. Existing data was not upgraded.", exc.code,
                )
            module_error(str(exc), getattr(exc, "code", "operation_failed"))
        return super().invoke(ctx)


contacts_groups_app = typer.Typer(cls=JsonGroup, help="Manage registered contact groups and memberships.")
contacts_app.add_typer(contacts_groups_app, name="groups")


def _contacts_result(operation, *args, **kwargs):
    try:
        result = operation(resolve_workspace(), *args, **kwargs)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=getattr(exc, "details", None))
    if result is None:
        typer.echo(json.dumps({"status": "cancelled"}))
        return
    typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))


@contacts_groups_app.command("list", cls=ContactsCommand)
def contacts_groups_list():
    from cerebro.modules.contacts_groups import list_groups

    _contacts_result(lambda root: {"groups": list_groups(root)})


@contacts_groups_app.command("create", cls=ContactsCommand)
def contacts_groups_create(name: Annotated[str, typer.Argument(help="Group display name (1–100 characters).")]):
    from cerebro.modules.contacts_groups import create_group

    _contacts_result(lambda root: {"group": create_group(root, name)})


@contacts_groups_app.command("add", cls=ContactsCommand)
def contacts_groups_add(name: str, contact_id: Annotated[int, typer.Argument(min=1)]):
    from cerebro.modules.contacts_groups import change_membership

    _contacts_result(change_membership, name, contact_id)


@contacts_groups_app.command("remove", cls=ContactsCommand)
def contacts_groups_remove(name: str, contact_id: Annotated[int, typer.Argument(min=1)]):
    from cerebro.modules.contacts_groups import change_membership, group_deletion_preview

    def remove(root):
        def inspect():
            preview = group_deletion_preview(root, name)
            return preview["group"], get_contact(root, contact_id, readonly=True)["groups"]

        return reviewed_change(
            root, inspect,
            lambda state: (f"Remove contact {contact_id} from group {state[0]['name']}. The contact remains."
                           if state[0]["name"] in state[1] else None),
            lambda _: change_membership(root, name, contact_id, remove=True), direct=True,
        )

    _contacts_result(remove)


@contacts_groups_app.command("members", cls=ContactsCommand)
def contacts_groups_members(name: str):
    from cerebro.modules.contacts_groups import group_members

    _contacts_result(group_members, name)


@contacts_groups_app.command("delete", cls=ContactsCommand)
def contacts_groups_delete(name: str):
    from cerebro.modules.contacts_groups import group_deletion_preview, delete_group

    try:
        root = resolve_workspace()
        preview = group_deletion_preview(root, name)
        if not decide(root, f"Permanently delete group {preview['group']['name']} and remove "
                      f"{preview['affected_contacts']} memberships, including those in Trash. Contacts remain."):
            typer.echo(json.dumps({"status": "cancelled", "operation": "delete_group"}))
            return
        result = delete_group(root, name, expected=preview)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))


contacts_relations_app = typer.Typer(
    cls=JsonGroup,
    help="Manage Contacts relationships and their workspace vocabulary. Use types to discover registered directions.",
)
contacts_app.add_typer(contacts_relations_app, name="relations")

ContactID = Annotated[int, typer.Argument(min=1, help="Workspace-local contact ID.")]
RelationTarget = Annotated[int | None, typer.Option("--target-id", min=1, help="Limit to this contact pair.")]
RelationTypeID = Annotated[str, typer.Argument(help="Stable type ID from contacts relations types.")]
RelationLabel = Annotated[str, typer.Argument(
    help="Registered ID, unambiguous name or alias from the first contact's perspective. Use inverse:ID to reverse.",
)]
ExpectedRelation = Annotated[int, typer.Option(
    "--expected-id", min=1, help="Current relationship ID from contacts relations list. Reread on conflict.",
)]
RelationDate = Annotated[str | None, typer.Option(
    "--event-date", help="Known event date (YYYY-MM-DD). Omit when unknown. Recording time is tracked separately.",
)]
ProposalID = Annotated[int, typer.Argument(min=1, help="Proposal ID from contacts relations propose.")]


@contacts_relations_app.command("types", cls=ContactsCommand)
def contacts_relations_types():
    """List type IDs, names, directions, aliases, retirement and active exclusions."""
    _contacts_result(relation_service.vocabulary)


@contacts_relations_app.command("register", cls=ContactsCommand)
def contacts_relations_register(
    type_id: Annotated[str, typer.Argument(help="Start with a lowercase ASCII letter. Use a-z, 0-9 or _ (max 64).")],
    name: str,
    inverse: Annotated[str | None, typer.Option("--inverse", help="Inverse display name. Omit for symmetry.")] = None,
):
    """Register a new workspace type after an explicit decision to extend the vocabulary."""
    _contacts_result(relation_service.register_type, type_id, name, inverse=inverse)


@contacts_relations_app.command("rename", cls=ContactsCommand)
def contacts_relations_rename(
    type_id: RelationTypeID, name: str,
    inverse: Annotated[str | None, typer.Option("--inverse", help="New inverse name for a directional type.")] = None,
):
    """Change display names while preserving the type ID and relationships."""
    _contacts_result(relation_service.rename_type, type_id, name, inverse=inverse)


@contacts_relations_app.command("alias", cls=ContactsCommand)
def contacts_relations_alias(
    type_id: RelationTypeID, alias: str,
    inverse: Annotated[bool, typer.Option("--inverse", help="Assign the alias to the inverse direction.")] = False,
):
    """Register another unambiguous name for an existing type and direction."""
    _contacts_result(relation_service.add_alias, type_id, alias, inverse=inverse)


@contacts_relations_app.command("retire", cls=ContactsCommand)
def contacts_relations_retire(type_id: RelationTypeID):
    """Prevent new uses of this type. Existing relationships and history remain readable."""
    _contacts_result(relation_service.retire_type, type_id)


@contacts_relations_app.command("list", cls=ContactsCommand)
def contacts_relations_list(contact_id: ContactID, target_id: RelationTarget = None):
    """Show current relationships, their IDs and directions as seen from CONTACT_ID."""
    _contacts_result(relation_service.relationships, contact_id, target_id=target_id)


@contacts_relations_app.command("history", cls=ContactsCommand)
def contacts_relations_history(contact_id: ContactID, target_id: RelationTarget = None):
    """Inspect relationship history, including ended intervals and known event dates."""
    _contacts_result(relation_service.relationships, contact_id, target_id=target_id, history=True)


@contacts_relations_app.command("add", cls=ContactsCommand)
def contacts_relations_add(
    contact_id: ContactID, target_id: ContactID, relation_type: RelationLabel, event_date: RelationDate = None,
):
    """Add one compatible relationship. Conflicts require explicit replacement."""
    _contacts_result(relation_service.add_relation, contact_id, target_id, relation_type, event_date=event_date)


@contacts_relations_app.command("replace", cls=ContactsCommand)
def contacts_relations_replace(
    contact_id: ContactID, target_id: ContactID, old_type: RelationLabel, new_type: RelationLabel,
    expected_id: ExpectedRelation, event_date: RelationDate = None,
):
    """End one expected relationship and start another atomically. Preserve other roles."""
    _contacts_result(relation_service.replace_relation, contact_id, target_id, old_type, new_type,
                     expected_id=expected_id, event_date=event_date)


@contacts_relations_app.command("end", cls=ContactsCommand)
def contacts_relations_end(
    contact_id: ContactID, target_id: ContactID, relation_type: RelationLabel,
    expected_id: ExpectedRelation, event_date: RelationDate = None,
):
    """End only the expected relationship, retaining its history."""
    _contacts_result(relation_service.end_relation, contact_id, target_id, relation_type,
                     expected_id=expected_id, event_date=event_date)


@contacts_relations_app.command("propose", cls=ContactsCommand)
def contacts_relations_propose(
    first_type: RelationTypeID, second_type: RelationTypeID,
    allow: Annotated[bool, typer.Option("--allow", help="Propose removing an existing exclusion.")] = False,
):
    """Save a proposed exclusion between two types. The active rules stay unchanged."""
    _contacts_result(relation_service.propose_exclusion, first_type, second_type, allow=allow)


@contacts_relations_app.command("preview", cls=ContactsCommand)
def contacts_relations_preview(proposal_id: ProposalID):
    """Read the current revision and conflicting pairs. Resolve conflicts explicitly, then preview again."""
    _contacts_result(relation_service.preview_exclusion, proposal_id)


@contacts_relations_app.command("activate", cls=ContactsCommand)
def contacts_relations_activate(
    proposal_id: ProposalID,
    revision: Annotated[int, typer.Option("--revision", min=1, help="Revision returned by the latest preview.")],
):
    """Activate a reviewed exclusion change if its revision is current and it has no conflicts."""
    _contacts_result(relation_service.activate_exclusion, proposal_id, revision=revision)


DELETE_PROMPT = "Are you and your user sure for this deletion? If yes, type DELETE"


def confirm_operation(message: str, expected: set[str], *, require_input: bool = False, nonblocking: bool = False,
                      prompt_on_empty: bool = True, **details) -> bool:
    """Emit a JSON confirmation request and read the response without stripping whitespace."""
    if "workspace" not in details and click.get_current_context(silent=True) is not None:
        context = click.get_current_context()
        path = context.command_path.split()[1:]
        if path and path[0] not in {"workspace", "uninstall", "service"}:
            root = resolve_workspace()
            profile = require_registration(root)
            details["workspace"] = {"root": str(root), "profile_id": profile["profile_id"]}
    prompt = json.dumps({"status": "confirmation_required", "message": message, **details}, ensure_ascii=False)
    no_stream = not prompt_on_empty and (sys.stdin is None or sys.stdin.closed)
    defer_prompt = not prompt_on_empty and (no_stream or not sys.stdin.isatty())
    if not defer_prompt:
        typer.echo(prompt, err=True)
    try:
        if no_stream:
            answer = ""
        else:
            answer = confirmation_line() if nonblocking else sys.stdin.readline()
    except (EOFError, OSError):
        answer = ""
    if defer_prompt and answer:
        typer.echo(prompt, err=True)
    if not answer and require_input:
        raise ProfileError("Confirmation is required; provide an explicit response.", "confirmation_required",
                           details=details if not prompt_on_empty else None)
    return answer.removesuffix("\n").removesuffix("\r") in expected


@app.command("uninstall", cls=JsonCommand, rich_help_panel="Engine administration")
def uninstall_cli(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Validate and return targets without deleting.")] = False,
) -> None:
    """Uninstall Cerebro CLI after an exact DELETE response."""
    try:
        plan = build_cli_plan()
        targets = {"application": str(plan.prefix), "launcher": str(plan.launcher)}
        if plan.auxiliary is not None:
            targets["workspace_launcher"] = str(plan.auxiliary)
            if plan.preserve_legacy:
                targets["application"] = str(plan.prefix / "releases")
                targets["installation_state"] = str(plan.prefix / ".cerebro-engine")
                targets["active_pointer"] = str(plan.prefix / "current")
        if dry_run:
            typer.echo(json.dumps({"status": "preview", "module": None, "targets": targets}))
            return
        if not confirm_operation(DELETE_PROMPT, {"DELETE"}, module=None, targets=targets):
            typer.echo(json.dumps({"status": "cancelled", "module": None}))
            return
        if plan.path_updates and confirm_operation(
            "Remove installer-added PATH configuration? [y/N]", {"y", "Y", "yes", "YES"},
            files=[path for path, _ in plan.path_updates],
        ):
            execute_cli_plan(plan, remove_path=True)
        else:
            execute_cli_plan(plan)
    except (CliUninstallError, ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "uninstall_failed"))
    typer.echo(json.dumps({"status": "success", "operation": "uninstall", "module": None,
                           "targets": targets, "data_preserved": True}))


def _require_extension(module):
    from cerebro.core.initialization import DEFAULT_MODULES
    from cerebro.modules.names import module_owner
    owner = module_owner(module)
    if owner in DEFAULT_MODULES:
        message = "Built-in modules are prepared by cerebro init. Use modules enable or disable."
        if owner == "contacts":
            message += (
                " Neither cerebro init nor modules enable migrates existing Contacts data. "
                "For Contacts schema 9, get a read-only preview of the migration to schema 10 with "
                "cerebro workspace migrate --module contacts --preview"
            )
        module_error(message, "builtin_module")


@modules_app.command("uninstall", cls=JsonCommand, hidden=True)
def uninstall_module(
    module: Annotated[str, typer.Argument(help="Registered extension to remove.")],
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Workspace directory; defaults to CWD.")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Preview removal without changes.")] = False,
) -> None:
    """Remove files and any managed legacy skill for a registered extension only.

    Local data and editable CLI skills are preserved. Run cerebro init to prepare built-in modules.
    Use cerebro modules enable NAME or cerebro modules disable NAME to change their availability.
    """
    _require_extension(module)
    try:
        root = resolve_workspace(directory)
        plan = build_module_plan(root, module)
        if dry_run:
            typer.echo(json.dumps({"status": "preview", "module": module, "targets": plan}))
            return
        if not confirm_operation(DELETE_PROMPT, {"DELETE"}, require_input=True, module=module, targets=plan):
            typer.echo(json.dumps({"status": "cancelled", "module": module}))
            return
        execute_module_plan(root, module, plan)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "uninstall_failed"))
    typer.echo(json.dumps({"status": "success", "operation": "uninstall", "module": module,
                           "targets": plan, "data_preserved": True}))


def registration_answer(module: str, root: Path) -> str:
    typer.echo(f"Module: {module}\nWorkspace: {root}\n\nThis workspace is not registered.\n\n"
               f"Register this directory and install {module}?\n\n[Y] Yes\n[N] No\n[D] Different directory", err=True)
    try:
        answer = sys.stdin.readline()
    except (EOFError, OSError):
        answer = ""
    if not answer:
        raise ProfileError("Registration confirmation is required; provide Y/yes or use --yes for an authorized installation.",
                           "confirmation_required")
    return answer.strip().lower()


@modules_app.command("enable", cls=JsonCommand)
def enable_module(
    module: str,
    directory: Annotated[Path | None, typer.Option("--directory", "-d")] = None,
):
    """Enable an initialized module without modifying its data or integrations."""
    _module_availability(module, directory, True)


@modules_app.command("disable", cls=JsonCommand)
def disable_module(
    module: str,
    directory: Annotated[Path | None, typer.Option("--directory", "-d")] = None,
):
    """Disable access while preserving all module data, skills and Graph identities."""
    _module_availability(module, directory, False)


def _module_availability(module, directory, enabled):
    from cerebro.modules.names import module_owner, public_name
    from .modules import set_module_enabled

    module = module_owner(module)
    try:
        root = resolve_workspace(directory)
        module_info(module)

        def inspect():
            entry = next(entry for entry in list_modules(root) if entry["name"] == module)
            if entry["status"] not in {"installed", "disabled"}:
                raise ProfileError("Module is not initialized. Inspect modules list.", "module_not_installed")
            return entry["status"] == "installed"

        def describe(current):
            if current == enabled:
                return None
            action = "Enable access under existing grants to" if enabled else "Disable access to"
            return f"{action} {public_name(module)}, including for integrations. Data and grants remain."

        result = reviewed_change(root, inspect, describe,
                                 lambda _: set_module_enabled(root, module, enabled), direct=True)
        if result is None:
            typer.echo(json.dumps({"status": "cancelled"}))
            return
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))


@modules_app.command("install", cls=JsonCommand, hidden=True)
def install_module(
    module: Annotated[str | None, typer.Argument(help="Registered extension to install.")] = None,
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Workspace directory; defaults to CWD.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Explicitly authorize registration, module and skill installation.")] = False,
) -> None:
    """Install a registered extension only.

    Registering a new workspace requires confirmation (default No). Run cerebro init to prepare built-in modules.
    Use cerebro modules enable NAME or cerebro modules disable NAME to change their availability.
    """
    _require_extension(module)
    try:
        if module is None:
            raise ProfileError("Specify an extension name. Run cerebro init to prepare built-in modules.", "module_required")
        module_info(module)
        root = resolve_workspace(directory)
        while True:
            try:
                require_registration(root)
            except ProfileError as exc:
                if exc.code != "workspace_not_registered":
                    raise
                if not yes:
                    answer = registration_answer(module, root)
                    if answer == "d":
                        typer.echo("Different workspace directory: ", err=True)
                        try:
                            selected = sys.stdin.readline().strip()
                        except (EOFError, OSError):
                            selected = ""
                        if not selected:
                            raise ProfileError("A workspace directory is required.", "confirmation_required")
                        from .workspaces import select

                        # The explicit interactive choice replaces the validated CLI selection.
                        root = select(directory=Path(selected))
                        continue
                    if answer not in {"y", "yes"}:
                        typer.echo(json.dumps({"status": "cancelled"}))
                        return
                result = install_new_workspace_module(root, module)
            else:
                result = install_workspace_module(root, module)
            break
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=getattr(exc, "details", None))
    typer.echo(json.dumps({**result, "installation": result["status"], "status": "success"}, ensure_ascii=False))


@contacts_app.command("create", cls=ContactsCommand, help="Create a contact with --name and optional fields; use the returned numeric ID to manage it.")
def contacts_create(
    name: Annotated[str, typer.Option("--name", "-n", help="Contact's given name.")],
    surname: Annotated[str | None, typer.Option("--surname", "-s", help="Contact's surname.")] = None,
    mobile_phone: Annotated[str | None, typer.Option("--mobile-phone", "--mobile_phone", "--phone", "-p", help="Contact's mobile phone number.")] = None,
    nickname: Annotated[str | None, typer.Option("--nickname")] = None,
    dob: Annotated[str | None, typer.Option("--dob")] = None,
    gender: Annotated[str | None, typer.Option("--gender")] = None,
    photo_path: Annotated[str | None, typer.Option("--photo-path", "--photo_path")] = None,
    fixed_phone: Annotated[str | None, typer.Option("--fixed-phone", "--fixed_phone")] = None,
    additional_phone: Annotated[str | None, typer.Option("--additional-phone", "--additional_phone")] = None,
    business_phone: Annotated[str | None, typer.Option("--business-phone", "--business_phone")] = None,
    personal_email: Annotated[str | None, typer.Option("--personal-email", "--personal_email", "--email", "-e")] = None,
    business_email: Annotated[str | None, typer.Option("--business-email", "--business_email")] = None,
    other_email: Annotated[str | None, typer.Option("--other-email", "--other_email")] = None,
    street: Annotated[str | None, typer.Option("--street")] = None,
    city: Annotated[str | None, typer.Option("--city")] = None,
    country: Annotated[str | None, typer.Option("--country")] = None,
    category: Annotated[str | None, typer.Option("--category")] = None,
    notes: Annotated[str | None, typer.Option("--notes")] = None,
    tags: Annotated[str | None, typer.Option("--tags", help="JSON array of tag strings.")] = None,
    groups: Annotated[str | None, typer.Option("--groups", help="JSON array of group strings.")] = None,
    relations: Annotated[str | None, typer.Option("--relations", help=(
        "JSON array of objects with type and target_id. Use registered types from contacts relations types."
    ))] = None,
    company: Annotated[str | None, typer.Option("--company")] = None,
    position: Annotated[str | None, typer.Option("--position")] = None,
    middle_name: Annotated[str | None, typer.Option("--middle-name", "--middle_name")] = None,
    name_day: Annotated[str | None, typer.Option("--name-day", "--name_day")] = None,
    anniversary: Annotated[str | None, typer.Option("--anniversary")] = None,
    website: Annotated[str | None, typer.Option("--website")] = None,
    social_profiles: Annotated[str | None, typer.Option("--social-profiles", "--social_profiles")] = None,
    preferred_contact_method: Annotated[str | None, typer.Option("--preferred-contact-method", "--preferred_contact_method")] = None,
    language: Annotated[str | None, typer.Option("--language")] = None,
    timezone: Annotated[str | None, typer.Option("--timezone")] = None,
    meeting_details: Annotated[str | None, typer.Option("--meeting-details", "--meeting_details")] = None,
    is_favorite: Annotated[bool, typer.Option("--is-favorite", "--is_favorite", "--favorite", "-f")] = False,
) -> None:
    """Upisuje kontakt u bazu tekućeg profila i vraća JSON."""
    fields = locals()
    try:
        contact = create_contact(resolve_workspace(), **fields)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contact": contact}, ensure_ascii=False))


class ContactListDetail(str, Enum):
    short = "short"
    standard = "standard"
    full = "full"


CONTACT_LIST_SHORT_FIELDS = {"id", "name", "surname", "relations"}
CONTACT_LIST_STANDARD_FIELDS = CONTACT_LIST_SHORT_FIELDS | {
    "middle_name", "nickname", "phone", "fixed_phone", "additional_phone", "business_phone",
    "email", "business_email", "other_email", "company", "position", "is_favorite", "groups", "tags",
}


def contact_list_record(contact: dict, detail: ContactListDetail) -> dict:
    """Filtrira samo CLI prikaz bez promene potpunog zapisa ili baze."""
    fields = (CONTACT_LIST_SHORT_FIELDS if detail == ContactListDetail.short
              else CONTACT_LIST_STANDARD_FIELDS if detail == ContactListDetail.standard else contact.keys())
    return {key: value for key, value in contact.items()
            if key in fields and value is not None and value != [] and value != {}}


@contacts_app.command("list", cls=ContactsCommand, help="List contacts as JSON; omit null fields and empty collections.")
def contacts_list(
    detail: Annotated[ContactListDetail, typer.Argument(help=(
        "short: ID, name, surname, relations (default). standard: also names, phones, emails, "
        "company, position, favorite, groups and tags. full: all existing fields, including aliases, "
        "notes and timestamps. Valid values: short, standard, full."
    ))] = ContactListDetail.short,
) -> None:
    """Vraća izabrani nivo detalja kontakata kao strukturirani JSON."""
    try:
        contacts = list_contacts(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    records = [contact_list_record(contact, detail) for contact in contacts]
    typer.echo(json.dumps({"status": "success", "contacts": records}, ensure_ascii=False))


@modules_app.command("list", cls=JsonCommand, help="List available modules and workspace installation status.")
def modules_list(
    context: typer.Context,
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Workspace directory; defaults to CWD.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Return machine-readable installation details.")] = False,
) -> None:
    """Discover the catalog even when the selected workspace is unregistered."""
    try:
        root = resolve_workspace(directory, allow_incomplete=True)
        modules = list_modules(root)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    from cerebro.modules.names import public_name
    from .dynamic_module_cli import available_commands, inventory_entry

    commands = available_commands(context, expected_root=root)
    modules.extend(inventory_entry(name, operations) for name, operations in commands.items())
    if json_output:
        modules = [{**entry, "command": public_name(entry["name"])} if public_name(entry["name"]) != entry["name"]
                   else entry for entry in modules]
        typer.echo(json.dumps({"status": "success", "modules": modules}, ensure_ascii=False))
        return
    typer.echo("AVAILABLE MODULES — selected workspace status\n")
    for entry in modules:
        typer.echo(f"{public_name(entry['name']):<14} {entry.get('description', entry.get('error', ''))}  [{entry['status']}]")


@modules_app.command("info", cls=JsonCommand)
def modules_info(
    module: Annotated[str, typer.Argument(help="Catalog module name.")],
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Workspace directory; defaults to CWD.")] = None,
) -> None:
    """Show module information and its status in the selected workspace."""
    try:
        from cerebro.modules.names import module_owner, public_name
        module = module_owner(module)
        information = module_info(module)
        entry = next(entry for entry in list_modules(resolve_workspace(directory, allow_incomplete=True)) if entry["name"] == module)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(f"{public_name(module)} — {information['description']}\n\n{information['details']}\n\nStatus: {entry['status']}")


@contacts_app.command("get", cls=ContactsCommand, help="Get a contact with current names for its Contacts relationships.")
def contacts_get(
    contact_id: Annotated[int, typer.Argument(min=1, help="Positive integer record ID from Contacts.")],
    include_deleted: Annotated[bool, typer.Option(help="Also accept a contact in Trash.")] = False,
) -> None:
    """Vraća kontakt i izvedena imena njegovih povezanih kontakata."""
    try:
        contact = get_contact(resolve_workspace(), contact_id, include_deleted=include_deleted)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contact": contact}, ensure_ascii=False))


@contacts_app.command("remove-relation", cls=ContactsCommand, help=(
    "End every relationship between two contacts and retain history. Use relations end for a single role."
))
def contacts_remove_relation(
    id_a: Annotated[int, typer.Argument(min=1, help="First contact ID.")],
    id_b: Annotated[int, typer.Argument(min=1, help="Second contact ID; either order is accepted.")],
) -> None:
    """Uklanja vezu nezavisno od strane sa koje je prvobitno dodata."""
    try:
        root = resolve_workspace()

        def inspect():
            first = get_contact(root, id_a, include_deleted=True, readonly=True)
            second = get_contact(root, id_b, include_deleted=True, readonly=True)
            return first, second

        def describe(pair):
            count = sum(item["target_id"] == id_b for item in pair[0]["relations"])
            if count:
                return f"Remove all {count} relationships between contacts {id_a} and {id_b}. Both contacts remain."

        result = reviewed_change(root, inspect, describe, lambda _: remove_relation(root, id_a, id_b), direct=True)
        if result is None:
            typer.echo(json.dumps({"status": "cancelled"}))
            return
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))


@contacts_app.command("search", cls=ContactsCommand, help="Search Contacts using the same inputs as find.")
@contacts_app.command("find", cls=ContactsCommand, help=(
    "Without filters, search names, nicknames, email, tags, and directly related active contacts' names with fuzzy matching. "
    "With filters, use case-insensitive literal substrings and combine all filters with AND. "
    "With filters, a positional query or --query adds a name/surname filter that also matches nicknames. "
    "Groups, categories, and favorite status use exact matching; phones match digits. "
    "Relation ID and type must match the same current connection, from the result contact's perspective. "
    "Examples: cerebro contacts find --first-name Ilija --country Serbia; "
    "cerebro contacts find Ilija --group Work --favorite; "
    "cerebro contacts find --phone '+381 (64) 123-456' --no-favorite; "
    "cerebro contacts find --relation 5 --relation-type friend."
))
def contacts_find(
    query: Annotated[str | None, typer.Argument(help="Default: name, nickname, email, tags, or related names. With filters: own name or nickname.")] = None,
    limit: Annotated[int, typer.Option("--limit", "-l", min=1, max=1000)] = 50,
    name: Annotated[str | None, typer.Option("--name", "-n", help="Search first name or surname.")] = None,
    city: Annotated[str | None, typer.Option("--city", "-c", help="Search city.")] = None,
    tag: Annotated[str | None, typer.Option("--tag", "-t", help="Search stored tag values using plain text.")] = None,
    first_name: Annotated[str | None, typer.Option("--first-name", help="Search first name only (literal substring).")] = None,
    surname: Annotated[str | None, typer.Option("--surname", help="Search surname only (literal substring).")] = None,
    email: Annotated[str | None, typer.Option("--email", help="Search personal email only (literal substring).")] = None,
    phone: Annotated[str | None, typer.Option("--phone", help="Search mobile phone digits; ignore +, spaces, parentheses, and hyphens.")] = None,
    company: Annotated[str | None, typer.Option("--company", help="Search company (literal substring).")] = None,
    group: Annotated[str | None, typer.Option("--group", help="Match a complete group name, case-insensitively; plain text.")] = None,
    country: Annotated[str | None, typer.Option("--country", help="Search country (literal substring).")] = None,
    category: Annotated[str | None, typer.Option("--category", help="Match the complete category, case-insensitively.")] = None,
    favorite: Annotated[bool | None, typer.Option("--favorite/--no-favorite", help="Filter favorites or non-favorites; omit for both.")] = None,
    relation: Annotated[int | None, typer.Option("--relation", min=1, help="Find contacts connected to this active contact ID in either direction.")] = None,
    relation_type: Annotated[str | None, typer.Option("--relation-type", help=(
        "Registered ID, name or alias from the result contact's perspective. romantic_partner includes spouse."
    ))] = None,
    named_query: Annotated[str | None, typer.Option("--query", help="Search text.")] = None,
) -> None:
    """Pretražuje kontakte i vraća JSON sa ograničenim brojem rezultata."""
    query = select_query(named_query, query, "positional QUERY")
    try:
        contacts = find_contacts(
            resolve_workspace(), query, limit=limit, name=name, city=city, tag=tag,
            first_name=first_name, surname=surname, email=email, phone=phone, company=company,
            group=group, country=country, category=category, favorite=favorite,
            relation=relation, relation_type=relation_type,
        )
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contacts": contacts}, ensure_ascii=False))


@contacts_app.command("update", cls=ContactsCommand, help="Update only the supplied contact fields.")
def contacts_update(
    contact_id: Annotated[int, typer.Argument(min=1, help="Contact ID.")],
    name: Annotated[str | None, typer.Option("--name", "-n", help="Contact's given name.")] = None,
    surname: Annotated[str | None, typer.Option("--surname", "-s", help="Contact's surname.")] = None,
    mobile_phone: Annotated[str | None, typer.Option("--mobile-phone", "--mobile_phone", "--phone", "-p", help="Contact's mobile phone number.")] = None,
    nickname: Annotated[str | None, typer.Option("--nickname")] = None,
    dob: Annotated[str | None, typer.Option("--dob")] = None,
    gender: Annotated[str | None, typer.Option("--gender")] = None,
    photo_path: Annotated[str | None, typer.Option("--photo-path", "--photo_path")] = None,
    fixed_phone: Annotated[str | None, typer.Option("--fixed-phone", "--fixed_phone")] = None,
    additional_phone: Annotated[str | None, typer.Option("--additional-phone", "--additional_phone")] = None,
    business_phone: Annotated[str | None, typer.Option("--business-phone", "--business_phone")] = None,
    personal_email: Annotated[str | None, typer.Option("--personal-email", "--personal_email", "--email", "-e")] = None,
    business_email: Annotated[str | None, typer.Option("--business-email", "--business_email")] = None,
    other_email: Annotated[str | None, typer.Option("--other-email", "--other_email")] = None,
    street: Annotated[str | None, typer.Option("--street")] = None,
    city: Annotated[str | None, typer.Option("--city")] = None,
    country: Annotated[str | None, typer.Option("--country")] = None,
    category: Annotated[str | None, typer.Option("--category")] = None,
    notes: Annotated[str | None, typer.Option("--notes")] = None,
    tags: Annotated[str | None, typer.Option("--tags", help="JSON array of tag strings.")] = None,
    groups: Annotated[str | None, typer.Option("--groups", help="JSON array of group strings.")] = None,
    relations: Annotated[str | None, typer.Option("--relations", help=(
        "Replace this contact's entire collection with a JSON array of registered type and target_id pairs. "
        "Omitted relationships end for both sides. Use contacts relations add to keep other roles."
    ))] = None,
    company: Annotated[str | None, typer.Option("--company")] = None,
    position: Annotated[str | None, typer.Option("--position")] = None,
    middle_name: Annotated[str | None, typer.Option("--middle-name", "--middle_name")] = None,
    name_day: Annotated[str | None, typer.Option("--name-day", "--name_day")] = None,
    anniversary: Annotated[str | None, typer.Option("--anniversary")] = None,
    website: Annotated[str | None, typer.Option("--website")] = None,
    social_profiles: Annotated[str | None, typer.Option("--social-profiles", "--social_profiles")] = None,
    preferred_contact_method: Annotated[str | None, typer.Option("--preferred-contact-method", "--preferred_contact_method")] = None,
    language: Annotated[str | None, typer.Option("--language")] = None,
    timezone: Annotated[str | None, typer.Option("--timezone")] = None,
    meeting_details: Annotated[str | None, typer.Option("--meeting-details", "--meeting_details")] = None,
    is_favorite: Annotated[bool | None, typer.Option("--favorite/--no-favorite", help="Set or clear favorite status.")] = None,
    clear_field: Annotated[list[str] | None, typer.Option(
        "--clear-field",
        help="Clear an optional Contacts field. Repeat as needed. Use --relations [] to clear relationships.",
    )] = None,
) -> None:
    """Menja samo navedena polja kontakta, uz eksplicitno pražnjenje vrednosti."""
    values = locals()
    fields = {key: value for key, value in values.items()
              if key not in {"contact_id", "clear_field"} and value is not None}
    try:
        for field in clear_field or []:
            field = field.replace("-", "_")
            if field in fields:
                raise ProfileError(f"Cannot set and clear the same field: {field}.", "invalid_contact")
            fields[field] = None
        root = resolve_workspace()
        if {"relations", "groups"} & fields.keys():
            from cerebro.modules.contacts import _group_key, _values

            normalized = _values(fields)

            def inspect():
                current = get_contact(root, contact_id, readonly=True)
                desired = None
                if "relations" in normalized:
                    desired = relation_service.canonical_relations(root, contact_id, json.loads(normalized["relations"]))
                return current, desired

            def describe(state):
                current, desired = state
                removed = []
                if desired is not None:
                    removed.extend(f"{item['type']} with contact {item['target_id']}"
                                   for item in current["relations"] if item not in desired)
                if "groups" in normalized:
                    wanted = {_group_key(name) for name in json.loads(normalized["groups"])}
                    removed.extend(f"group {name}" for name in current["groups"] if _group_key(name) not in wanted)
                if len(removed) > 5:
                    return (f"Update contact {contact_id} and remove {len(removed)} connections. "
                            "Inspect contacts get for the complete current list.")
                if removed:
                    return f"Update contact {contact_id} and remove these connections: {', '.join(removed)}."

            contact = reviewed_change(root, inspect, describe,
                                      lambda _: update_contact(root, contact_id, **fields), direct=True)
            if contact is None:
                typer.echo(json.dumps({"status": "cancelled", "operation": "update"}))
                return
        else:
            contact = update_contact(root, contact_id, **fields)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contact": contact}, ensure_ascii=False))


@contacts_app.command("stats", cls=ContactsCommand, help="Summarize contacts, groups, tags, and the last update.")
def contacts_statistics() -> None:
    """Vraća ukupan broj kontakata i raspodelu grupa i tagova."""
    try:
        stats = get_contacts_stats(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "stats": stats}, ensure_ascii=False))


@contacts_app.command("recent", cls=ContactsCommand, help="List the most recently created or modified contacts.")
def contacts_recent(
    limit: Annotated[int, typer.Option("--limit", "-l", min=1, max=1000)] = 10,
) -> None:
    """Vraća nedavno kreirane ili izmenjene kontakte po vremenu poslednje promene."""
    try:
        contacts = recent_contacts(resolve_workspace(), limit=limit)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contacts": contacts}, ensure_ascii=False))


trash_app = typer.Typer(help="Inspect recoverable deleted contacts; no automatic expiration.")


def confirmation_line():
    """Read bounded ready pipe input without waiting for a newline or an open writer."""
    import select

    if sys.stdin.isatty():
        return sys.stdin.readline(257)
    try:
        descriptor = sys.stdin.fileno()
    except (OSError, ValueError):
        return sys.stdin.readline(257)  # In-memory input streams cannot block on a pipe writer.
    response = bytearray()
    while len(response) < 256:
        if not select.select([descriptor], [], [], 0)[0]:
            return ""
        chunk = os.read(descriptor, 1)
        if not chunk or chunk == b"\n":
            return response.decode("utf-8", errors="replace") + ("\n" if chunk else "")
        response.extend(chunk)
    return "invalid confirmation"


@contacts_app.command("delete", cls=ContactsCommand, help="Move one exact contact ID to recoverable Trash directly at the local terminal.")
def contacts_delete(contact_id: Annotated[int, typer.Argument(min=1, help="Exact contact ID; names are not accepted.")]):
    try:
        root = resolve_workspace()
        preview = deletion_preview(root, contact_id)
        decide(root, None)
        contact = change_trash_state(root, contact_id, delete=True, expected=preview)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "operation": "delete", "contact": contact}, ensure_ascii=False))


@contacts_app.command("restore", cls=ContactsCommand, help="Restore a deleted contact with its original ID and relationships.")
def contacts_restore(contact_id: Annotated[int, typer.Argument(min=1, help="Contact ID from trash list.")]):
    try:
        contact = change_trash_state(resolve_workspace(), contact_id)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "operation": "restore", "contact": contact}, ensure_ascii=False))


@trash_app.command("list", cls=ContactsCommand)
def contacts_trash_list():
    """List deleted contacts in the current workspace only."""
    try:
        contacts = trash_contacts(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contacts": contacts}, ensure_ascii=False))


@contacts_app.command("audit", cls=ContactsCommand)
def contacts_audit_list():
    """Read successful DELETE/RESTORE events; history cannot be edited through Contacts."""
    try:
        events = contacts_audit(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "events": events}, ensure_ascii=False))


@contacts_app.command("skill", cls=ContactsCommand)
def contacts_skill():
    """Print the current workspace's editable Markdown instructions without changing storage."""
    from cerebro.modules.contacts_skill import read_skill

    try:
        content = read_skill(resolve_workspace())
    except (ProfileError, OSError, UnicodeError) as exc:
        module_error(str(exc), getattr(exc, "code", "invalid_skill"))
    typer.echo(content, nl=False)


@contacts_app.command("import", cls=ContactsCommand)
def contacts_import(file_path: Annotated[Path, typer.Argument(help="UTF-8 CSV or JSON contact data.")]):
    """Import contacts atomically; exact duplicates fail without merging or partial changes."""
    from cerebro.modules.contacts_transfer import import_contacts

    try:
        result = import_contacts(resolve_workspace(), file_path)
    except (ProfileError, OSError, UnicodeError) as exc:
        module_error(str(exc), getattr(exc, "code", "import_failed"))
    typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))


@contacts_app.command("export", cls=ContactsCommand)
def contacts_export(file_path: Annotated[Path, typer.Argument(help="New .csv or .json destination; never overwritten.")]):
    """Export active contact data; JSON preserves portable fields and remappable relationships."""
    from cerebro.modules.contacts_transfer import export_contacts

    try:
        result = export_contacts(resolve_workspace(), file_path)
    except (ProfileError, OSError, UnicodeError) as exc:
        module_error(str(exc), getattr(exc, "code", "export_failed"))
    typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))


def _register_domain(name, domain_app, *, legacy_alias=True):
    app.add_typer(domain_app, name=name)
    if legacy_alias:
        # Keep Click's parent context so workspace selectors are parsed at
        # their original level and checked together by workspace_selectors.
        modules_app.add_typer(domain_app, name=name, hidden=True)


contacts_app.add_typer(trash_app, name="trash")
_register_domain("contacts", contacts_app)
app.add_typer(modules_app, name="modules")

if __package__:
    from ..modules.assets.cli import app as assets_app
    from ..modules.bills.cli import app as bills_app
    from ..modules.calendar.cli import app as calendar_app
    from ..modules.companies.cli import app as companies_app
    from ..modules.learning.cli import app as learning_app
    from ..modules.links.cli import app as links_app
    from ..modules.timeline.cli import app as timeline_app, context_app
    from ..modules.notes.cli import app as notes_app
    from ..modules.places.cli import app as places_app
    from ..modules.projects.cli import app as projects_app
    from ..modules.shopping.cli import app as shopping_app
    from ..modules.tasks.cli import app as tasks_app
    _register_domain("assets", assets_app)
    _register_domain("bills", bills_app)
    _register_domain("calendar", calendar_app)
    _register_domain("organizations", companies_app, legacy_alias=False)
    app.add_typer(companies_app, name="companies", hidden=True)
    modules_app.add_typer(companies_app, name="companies", hidden=True)
    _register_domain("places", places_app, legacy_alias=False)
    _register_domain("learning", learning_app)
    _register_domain("links", links_app)
    _register_domain("timeline", timeline_app)
    app.add_typer(context_app, name="context")
    _register_domain("notes", notes_app)
    _register_domain("projects", projects_app)
    _register_domain("shopping", shopping_app, legacy_alias=False)
    _register_domain("tasks", tasks_app)


def print_version(value: bool) -> None:
    if value:
        try:
            installed_version = package_version("cerebro-engine")
        except PackageNotFoundError:
            from cerebro import __version__
            installed_version = __version__
        console.print(f"Cerebro {installed_version}")
        raise typer.Exit()


@app.callback()
def cli_options(
    version: Annotated[
        bool,
        typer.Option("--version", callback=print_version, is_eager=True, help="Show the application version."),
    ] = False,
    directory: Annotated[Path | None, typer.Option(
        "--directory", "-d", is_eager=True, help="Select the exact workspace. Place before --help.",
    )] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", "-w", is_eager=True, help="Select a registered workspace name or UUID.")] = None,
) -> None:
    """Run Cerebro commands."""
    if workspace is not None and directory is not None:
        module_error("Supply either --workspace or --directory, not both.", "workspace_selector_conflict")


def discover_modules(skills_dir: Path) -> None:
    """Load trusted local skills, each exposing a Typer app."""
    if not skills_dir.is_dir():
        return
    reserved = {"service", "ps", "graph", "contacts", "learning", "bills", "calendar", "assets", "links", "companies", "organizations", "places", "notes", "projects", "shopping", "tasks", "timeline", "forge", "workflows", "context", "modules", "workspace", "user", "init", "install", "register", "uninstall"}
    for module_dir in sorted(skills_dir.iterdir()):
        if not module_dir.is_dir():
            continue
        for py_file in sorted(module_dir.glob("*.py")):
            if py_file.name == "__init__.py" or py_file.stem in reserved:
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"cerebro_skill_{py_file.stem}", py_file)
                if spec is None or spec.loader is None:
                    continue
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                if isinstance(getattr(module, "app", None), typer.Typer):
                    app.add_typer(module.app, name=py_file.stem)
                    reserved.add(py_file.stem)
            except Exception as exc:
                console.print(f"Skill {py_file.stem} could not be loaded: {exc}", style="yellow", markup=False)


def print_status_table(status: ServiceStatus) -> None:
    table = Table(title="Cerebro Service Status", header_style="bold magenta")
    table.add_column("Property", style="cyan")
    table.add_column("Value")
    table.add_row("State", status.state)
    table.add_row("PID", str(status.pid) if status.pid else "N/A")
    table.add_row("Active since", status.uptime or "N/A")
    table.add_row("Main status", status.main_status or "N/A")
    console.print(table)


def report_result(result: dict[str, str]) -> None:
    success = result["status"] == "success"
    console.print(result["message"], style="green" if success else "red", markup=False)
    if not success:
        raise typer.Exit(code=1)


@service_app.command("start")
def service_start() -> None:
    """Start the Cerebro engine service."""
    report_result(sm.start())


@service_app.command("stop")
def service_stop() -> None:
    """Stop the Cerebro engine service."""
    report_result(sm.stop())


@service_app.command("enable")
def service_enable() -> None:
    """Enable Cerebro on system boot."""
    report_result(sm.enable())


@service_app.command("disable")
def service_disable() -> None:
    """Disable Cerebro on system boot."""
    report_result(sm.disable())


@service_app.command("status")
def service_status() -> None:
    """Display service status without requiring root."""
    status = sm.get_status()
    print_status_table(status)
    if status.state == "unknown":
        console.print(status.raw_output or "Status unavailable", style="red", markup=False)
        raise typer.Exit(code=1)


@service_app.command("uninstall")
def service_uninstall(
    purge: Annotated[bool, typer.Option(help="Also remove explicitly selected user data directories.")] = False,
    data_dir: Annotated[list[Path] | None, typer.Option("--data-dir", help="Absolute Cerebro data directory; repeat to select multiple.")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Validate and display the plan without changes.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Confirm the displayed removal plan.")] = False,
) -> None:
    """Remove the installation tree; preserve external data unless purged."""
    try:
        plan = build_plan(purge=purge, data_dirs=tuple(data_dir or ()))
        for action in plan.actions():
            console.print(f"  {action}", markup=False)
        if dry_run:
            console.print("Dry run complete. No changes made.", style="cyan")
            return
        if not yes and not typer.confirm("Remove the resources listed above?", default=False):
            console.print("Uninstallation cancelled.", style="yellow")
            return
        execute_plan(plan, sm)
    except (UninstallError, OSError) as exc:
        console.print(f"Uninstallation stopped: {exc}", style="red", markup=False)
        raise typer.Exit(code=1) from exc
    console.print("Cerebro installation tree removed. External data was preserved except explicitly selected purge directories.", style="green")


if __package__:
    from .graph.cli import graph_app
    app.add_typer(graph_app, name="graph")

    from cerebro.recovery_cli import app as recovery_app
    app.add_typer(recovery_app, name="recovery")

    from .workspace_cli import app as workspace_app, init
    app.command("init", cls=JsonCommand)(init)
    app.add_typer(workspace_app, name="workspace")
    from .user_cli import app as user_app
    app.add_typer(user_app, name="user")
    from .inbox_cli import app as inbox_app
    app.add_typer(inbox_app, name="inbox")
    from .definitions_cli import app as definitions_app
    app.add_typer(definitions_app, name="definitions")
    from .execution_cli import register_execution_cli
    register_execution_cli(app)
    from .discovery import register_discovery
    from .entity import register_entity
    from .search import register_search
    register_discovery(app)
    register_entity(app)
    register_search(app)


app.add_typer(service_app, name="service", rich_help_panel="Engine administration")


@app.command("ps", rich_help_panel="Engine administration")
def ps() -> None:
    """Quick service status check."""
    status = sm.get_status()
    console.print(f"Cerebro Engine: {status.state} (PID: {status.pid or 'N/A'})", style="green" if status.state == "active" else "yellow", markup=False)
    if status.state == "unknown":
        raise typer.Exit(code=1)


def main() -> None:
    # Script discovery is legacy-only. Packaged user modules bind trusted record commands.
    # Root and all service invocations must also bypass legacy discovery.
    if not __package__ and os.geteuid() != 0 and "--version" not in sys.argv[1:] and (
        len(sys.argv) > 1 and not sys.argv[1].startswith("-") and sys.argv[1] not in {
            "service", "graph", "install", "contacts", "learning", "bills", "calendar", "assets", "links", "companies", "organizations", "places", "notes", "projects", "shopping", "tasks", "timeline", "context", "modules", "register", "uninstall"
        }
    ):
        skills_dir = os.environ.get("CEREBRO_SKILLS_DIR")
        if skills_dir:
            discover_modules(Path(skills_dir))
    app(prog_name="cerebro")


if __name__ == "__main__":
    main()
