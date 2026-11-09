"""Cerebro CLI; lifecycle commands never discover or execute skills."""

import importlib.util
import os
from pathlib import Path
import sys
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

if __package__:
    from .service_manager import ServiceManager, ServiceStatus
    from .uninstall import UninstallError, build_plan, execute_plan
else:
    from service_manager import ServiceManager, ServiceStatus
    from uninstall import UninstallError, build_plan, execute_plan


app = typer.Typer(help="Cerebro personal assistant engine.")
service_app = typer.Typer(help="Manage the Cerebro background service.")
console = Console()
sm = ServiceManager()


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
    reserved = {"service", "ps"}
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
    # Root must never execute a user-selected plugin during lifecycle management.
    # All service invocations bypass discovery, including help and dry-run.
    if os.geteuid() != 0 and "--version" not in sys.argv[1:] and (len(sys.argv) < 2 or sys.argv[1] != "service"):
        skills_dir = os.environ.get("CEREBRO_SKILLS_DIR")
        if skills_dir:
            discover_modules(Path(skills_dir))
    app(prog_name="cerebro")


if __name__ == "__main__":
    main()
