"""Cerebro CLI; lifecycle commands never discover or execute skills."""

import importlib.util
from importlib.metadata import PackageNotFoundError, version as package_version
import json
import os
from pathlib import Path
import sys
from typing import Annotated

import click
import typer
from typer.core import TyperCommand
from rich.console import Console
from rich.table import Table

if __package__:
    from .cli_uninstall import (
        CliUninstallError, build_plan as build_cli_plan,
        execute_plan as execute_cli_plan, remove_path_configuration,
    )
    from .modules import (
        install_module as install_workspace_module, build_module_plan, execute_module_plan, list_modules,
    )
    from .profiles import ProfileError, register_profile, require_registration, resolve_workspace
    from ..modules.contacts import (
        create_contact, install_contacts, list_contacts, get_contact, find_contacts,
        update_contact, contacts_stats as get_contacts_stats, recent_contacts,
    )
    from .service_manager import ServiceManager, ServiceStatus
    from .uninstall import UninstallError, build_plan, execute_plan
else:
    from profiles import ProfileError
    from service_manager import ServiceManager, ServiceStatus
    from uninstall import UninstallError, build_plan, execute_plan

    def unavailable_module(*args, **kwargs):
        raise ProfileError("Module commands require the packaged Cerebro CLI; legacy service wrappers are unsupported.")

    create_contact = install_contacts = list_contacts = register_profile = require_registration = resolve_workspace = unavailable_module

    CliUninstallError = UninstallError
    build_cli_plan = execute_cli_plan = unavailable_module
    install_workspace_module = build_module_plan = execute_module_plan = list_modules = unavailable_module
    get_contact = find_contacts = update_contact = get_contacts_stats = recent_contacts = unavailable_module


app = typer.Typer(help="Cerebro: a CLI engine for agents to access module databases.")
service_app = typer.Typer(help="Manage the Cerebro background service.")
console = Console()
sm = ServiceManager()
contacts_app = typer.Typer(help="Manage personal knowledge in the current workspace Contacts database.")
modules_app = typer.Typer(help="Inspect installed workspace modules and the bundled catalog.")


def module_error(message: str, code: str = "operation_failed") -> None:
    typer.echo(json.dumps({"status": "error", "error": message, "code": code}, ensure_ascii=False), err=True)
    raise typer.Exit(code=1)


class JsonCommand(TyperCommand):
    """Return CLI argument errors as JSON for automated callers."""

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except click.UsageError as exc:
            module_error(exc.format_message(), "invalid_arguments")


DELETE_PROMPT = "Are you and your user sure for this deletion? If yes, type DELETE"


def confirm_operation(message: str, expected: set[str], **details) -> bool:
    """Emit a JSON confirmation request and read the response without stripping whitespace."""
    typer.echo(json.dumps({"status": "confirmation_required", "message": message, **details}), err=True)
    try:
        answer = sys.stdin.readline()
    except (EOFError, OSError):
        return False
    return answer.removesuffix("\n").removesuffix("\r") in expected


@app.command("uninstall", cls=JsonCommand)
def uninstall_cli(
    module: Annotated[str | None, typer.Argument(help="Module to remove; omit to remove the running CLI installation.")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Validate and return targets without deleting.")] = False,
) -> None:
    """Remove a validated module or application only after an exact DELETE response."""
    try:
        if module is None:
            plan = build_cli_plan()
            targets = {"application": str(plan.prefix), "launcher": str(plan.launcher)}
        else:
            root = resolve_workspace()
            plan = build_module_plan(root, module)
            targets = plan
        if dry_run:
            typer.echo(json.dumps({"status": "preview", "module": module, "targets": targets}))
            return
        if not confirm_operation(DELETE_PROMPT, {"DELETE"}, module=module, targets=targets):
            typer.echo(json.dumps({"status": "cancelled", "module": module}))
            return
        if module is None:
            if plan.path_updates and confirm_operation(
                "Remove installer-added PATH configuration? [y/N]", {"y", "Y", "yes", "YES"},
                files=[path for path, _ in plan.path_updates],
            ):
                remove_path_configuration(plan)
            execute_cli_plan(plan)
        else:
            execute_module_plan(root, module, plan)
    except (CliUninstallError, ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "uninstall_failed"))
    typer.echo(json.dumps({"status": "success", "operation": "uninstall", "module": module,
                           "targets": targets, "data_preserved": True}))


@app.command("install", cls=JsonCommand)
def install_module(
    module: Annotated[str | None, typer.Argument(help="Bundled module to install: contacts.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Confirm module and skill installation.")] = False,
) -> None:
    """Install a module and its associated skill in the selected registered workspace."""
    try:
        root = resolve_workspace()
        require_registration(root)
        if module is None:
            raise ProfileError("Choose a module to install. Run cerebro install contacts.", "module_required")
        if module != "contacts":
            raise ProfileError(f"Unknown module: {module}. Available modules: contacts.", "unknown_module")
        if not yes and not confirm_operation(f"Install {module} in {root}? [y/N]", {"y", "Y", "yes", "YES"}):
            typer.echo(json.dumps({"status": "cancelled"}))
            return
        result = install_workspace_module(root, module)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({**result, "installation": result["status"], "status": "success"}, ensure_ascii=False))


@app.command("register")
def register_workspace() -> None:
    """Register a profile in the current workspace without installing modules."""
    try:
        result = register_profile(Path.cwd())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({**result, "registration": result["status"], "status": "success"}, ensure_ascii=False))


@contacts_app.command("create", cls=JsonCommand, help="Create a contact in the current workspace.")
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
    relations: Annotated[str | None, typer.Option("--relations", help="JSON array of objects with type and target_id.")] = None,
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


@contacts_app.command("list", cls=JsonCommand, help="List all contacts in the current workspace.")
def contacts_list() -> None:
    """Vraća potpune kontakte tekućeg profila kao JSON."""
    try:
        contacts = list_contacts(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contacts": contacts}, ensure_ascii=False))


@modules_app.command("list", cls=JsonCommand, help="List workspace installation states and available catalog modules.")
def modules_list() -> None:
    """Prikazuje stanje modula tekućeg profila i raspoloživog kataloga kao JSON."""
    try:
        modules = list_modules(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "modules": modules}, ensure_ascii=False))


@contacts_app.command("get", cls=JsonCommand, help="Get a contact with resolved relation names.")
def contacts_get(contact_id: Annotated[int, typer.Argument(min=1, help="Contact ID.")]) -> None:
    """Vraća kontakt i izvedena imena njegovih povezanih kontakata."""
    try:
        contact = get_contact(resolve_workspace(), contact_id)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contact": contact}, ensure_ascii=False))


@contacts_app.command("find", cls=JsonCommand, help=(
    "Without filters, search names, email, and tags with fuzzy matching. "
    "With filters, use case-insensitive literal substrings and combine all filters with AND. "
    "A positional query with filters adds a name/surname filter. "
    "Groups, categories, and favorite status use exact matching; phones match digits. "
    "Examples: cerebro contacts find --first-name Ilija --country Serbia; "
    "cerebro contacts find Ilija --group Work --favorite; "
    "cerebro contacts find --phone '+381 (64) 123-456' --no-favorite."
))
def contacts_find(
    query: Annotated[str | None, typer.Argument(help="Default: name, email, or tag text; with filters: name/surname text.")] = None,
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
) -> None:
    """Pretražuje kontakte i vraća JSON sa ograničenim brojem rezultata."""
    try:
        contacts = find_contacts(
            resolve_workspace(), query, limit=limit, name=name, city=city, tag=tag,
            first_name=first_name, surname=surname, email=email, phone=phone, company=company,
            group=group, country=country, category=category, favorite=favorite,
        )
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contacts": contacts}, ensure_ascii=False))


@contacts_app.command("update", cls=JsonCommand, help="Update only the supplied contact fields.")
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
    relations: Annotated[str | None, typer.Option("--relations", help="JSON array of objects with type and target_id.")] = None,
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
    clear_field: Annotated[list[str] | None, typer.Option("--clear-field", help="Clear a field; repeat to clear several.")] = None,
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
        contact = update_contact(resolve_workspace(), contact_id, **fields)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contact": contact}, ensure_ascii=False))


@contacts_app.command("stats", cls=JsonCommand, help="Summarize contacts, groups, tags, and the last update.")
def contacts_statistics() -> None:
    """Vraća ukupan broj kontakata i raspodelu grupa i tagova."""
    try:
        stats = get_contacts_stats(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "stats": stats}, ensure_ascii=False))


@contacts_app.command("recent", cls=JsonCommand, help="List the most recently created or modified contacts.")
def contacts_recent(
    limit: Annotated[int, typer.Option("--limit", "-l", min=1, max=1000)] = 10,
) -> None:
    """Vraća nedavno kreirane ili izmenjene kontakte po vremenu poslednje promene."""
    try:
        contacts = recent_contacts(resolve_workspace(), limit=limit)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contacts": contacts}, ensure_ascii=False))


app.add_typer(contacts_app, name="contacts")
app.add_typer(modules_app, name="modules")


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
) -> None:
    """Run Cerebro commands."""


def discover_modules(skills_dir: Path) -> None:
    """Load trusted local skills, each exposing a Typer app."""
    if not skills_dir.is_dir():
        return
    reserved = {"service", "ps", "contacts", "modules", "install", "register", "uninstall"}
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


app.add_typer(service_app, name="service")


@app.command("ps")
def ps() -> None:
    """Quick service status check."""
    status = sm.get_status()
    console.print(f"Cerebro Engine: {status.state} (PID: {status.pid or 'N/A'})", style="green" if status.state == "active" else "yellow", markup=False)
    if status.state == "unknown":
        raise typer.Exit(code=1)


def main() -> None:
    # Packaged commands use only bundled modules. Dynamic discovery is legacy-only.
    # Root and all service invocations must also bypass legacy discovery.
    if not __package__ and os.geteuid() != 0 and "--version" not in sys.argv[1:] and (
        len(sys.argv) < 2 or sys.argv[1] not in {"service", "install", "contacts", "modules", "register", "uninstall"}
    ):
        skills_dir = os.environ.get("CEREBRO_SKILLS_DIR")
        if skills_dir:
            discover_modules(Path(skills_dir))
    app(prog_name="cerebro")


if __name__ == "__main__":
    main()
