"""Cerebro CLI; lifecycle commands never discover or execute skills."""

import importlib.util
import json
import os
from pathlib import Path
import sys
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

if __package__:
    from .cli_uninstall import CliUninstallError, build_plan as build_cli_plan, execute_plan as execute_cli_plan
    from .profiles import ProfileError, register_profile, require_registration
    from ..modules.contacts import create_contact, install_contacts, list_contacts
    from .service_manager import ServiceManager, ServiceStatus
    from .uninstall import UninstallError, build_plan, execute_plan
else:
    from profiles import ProfileError
    from service_manager import ServiceManager, ServiceStatus
    from uninstall import UninstallError, build_plan, execute_plan

    def unavailable_module(*args, **kwargs):
        raise ProfileError("Module commands require the packaged Cerebro CLI; legacy service wrappers are unsupported.")

    create_contact = install_contacts = list_contacts = register_profile = require_registration = unavailable_module

    CliUninstallError = UninstallError
    build_cli_plan = execute_cli_plan = unavailable_module


app = typer.Typer(help="Cerebro: a CLI engine for agents to access module databases.")
service_app = typer.Typer(help="Manage the Cerebro background service.")
console = Console()
sm = ServiceManager()
contacts_app = typer.Typer(help="Store contacts in the current workspace's installed SQLite module.")


def module_error(message: str, code: str = "operation_failed") -> None:
    typer.echo(json.dumps({"status": "error", "error": message, "code": code}, ensure_ascii=False), err=True)
    raise typer.Exit(code=1)


@app.command("uninstall")
def uninstall_cli(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Validate and display removal without changes.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Confirm removal of the displayed CLI installation.")] = False,
) -> None:
    """Remove this bundled user CLI; preserve external workspace data and shell settings."""
    try:
        plan = build_cli_plan()
        for action in plan.actions():
            typer.echo(action)
        if dry_run:
            typer.echo("Dry run complete. No changes made.")
            return
        if not yes and not typer.confirm("Remove this CLI installation and launcher?", default=False):
            typer.echo("Uninstallation cancelled.")
            return
        execute_cli_plan(plan)
    except (CliUninstallError, ProfileError, OSError) as exc:
        module_error(str(exc), "uninstall_failed")
    typer.echo("Cerebro CLI removed. External workspace data and shell settings were preserved.")


@app.command("install")
def install_module(
    module: Annotated[str | None, typer.Argument(help="Bundled module to install: contacts.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Confirm installation in the current workspace.")] = False,
) -> None:
    """Install a module in the current registered workspace only."""
    root = Path.cwd()
    try:
        require_registration(root)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    if module is None:
        module_error("Choose a module to install. Run cerebro install contacts.", "module_required")
    if module != "contacts":
        module_error(f"Unknown module: {module}. Available modules: contacts.", "unknown_module")
    if not yes and not typer.confirm(f"Install contacts in {root}?", default=False):
        typer.echo(json.dumps({"status": "cancelled"}))
        return
    try:
        result = install_contacts(root)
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


@contacts_app.command("create")
def contacts_create(
    name: Annotated[str, typer.Option("--name", "-n", help="Contact's given name.")],
    surname: Annotated[str, typer.Option("--surname", "-s", help="Contact's surname.")],
    phone: Annotated[str, typer.Option("--phone", help="Contact's phone number.")],
) -> None:
    """Create a contact in this workspace's database and return JSON."""
    try:
        contact = create_contact(Path.cwd(), name, surname, phone)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contact": contact}, ensure_ascii=False))


@contacts_app.command("list")
def contacts_list() -> None:
    """List this workspace's contacts as JSON for persistence verification."""
    try:
        contacts = list_contacts(Path.cwd())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    typer.echo(json.dumps({"status": "success", "contacts": contacts}, ensure_ascii=False))


app.add_typer(contacts_app, name="contacts")


def print_version(value: bool) -> None:
    if value:
        console.print("Cerebro 0.1.0")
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
    reserved = {"service", "ps", "contacts", "install", "register", "uninstall"}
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
        len(sys.argv) < 2 or sys.argv[1] not in {"service", "install", "contacts", "register", "uninstall"}
    ):
        skills_dir = os.environ.get("CEREBRO_SKILLS_DIR")
        if skills_dir:
            discover_modules(Path(skills_dir))
    app(prog_name="cerebro")


if __name__ == "__main__":
    main()
