"""Lightweight Click menu for packaged agent integrations."""

import json
from pathlib import Path
import subprocess
import sys

import click

from cerebro import tool_manager as manager
from cerebro.core.profiles import ProfileError
from cerebro.installation_menu import choose


def tools_command(workspace, install_prefix, mode):
    def emit(data, *, status="success"):
        click.echo(json.dumps({"status": status, **data}))

    def interactive():
        return not mode.json and sys.stdin.isatty()

    def confirm(message):
        return interactive() and click.confirm(message, default=False, err=True)

    def run(action, integration=None, directory=None, profile=None, groups=None,
            allow_write=None, read_only=False, yes=False, trust_project=False):
        try:
            if integration is None:
                integration = (choose("Select AI integration", [("Hermes", "hermes")])
                               if action == "install" and interactive() else "hermes")
            if integration != "hermes":
                raise manager.IntegrationError("Only the hermes integration is supported.", "unknown_integration")
            if install_prefix is None:
                raise manager.IntegrationError("Run tools through the managed cerebro-next launcher.", "installation_required")
            prefix = Path(install_prefix)
            if action == "install" and interactive() and directory is None and profile is None:
                choice = choose("Select destination type", [
                    ("Hermes profile (recommended)", "profile"),
                    (f"Current directory · {Path.cwd()}", "cwd"),
                    ("Choose another directory…", "custom"),
                ])
                if choice == "profile":
                    profiles = manager.discover_profiles()
                    profile = choose("Select Hermes profile", [(name, name) for name in profiles]) if profiles else None
                    if profile is None:
                        raise manager.IntegrationError("No Hermes profiles were discovered; choose a directory or provide --profile.", "profile_required")
                elif choice == "custom":
                    directory = Path(click.prompt("Project directory", type=str, err=True)).expanduser()
                else:
                    directory = Path.cwd()
            target = manager.destination(directory=directory, profile=profile)
            if action in {"status", "doctor"}:
                state = manager.inspect(target, prefix)
                if state["installed"]:
                    state["missing_modules"] = manager.missing_modules(workspace, state["binding"]["groups"])
                    state.update(manager.activation(target, profile))
                    if profile:
                        state.update(manager.hermes_runtime.status(manager.runtime_hermes, profile, state["binding"]["groups"]))
                if action == "doctor":
                    if not state["installed"]:
                        raise manager.IntegrationError("The integration is not installed.", "not_installed")
                    if state["modified_files"] or state["missing_modules"] or profile and state.get("runtime_ready") is False:
                        emit({**state, "code": "integration_unhealthy"}, status="error")
                        raise click.exceptions.Exit(1)
                    if profile is None and not trust_project:
                        emit({**state, "message": "Use --trust-project to run Hermes Doctor for this project."},
                             status="confirmation_required")
                        raise click.exceptions.Exit(1)
                    expected = manager.hermes_manifest.render(manager.ASSETS / "plugin.yaml", target)
                    if (target / "plugin.yaml").read_text(encoding="utf-8") != expected:
                        emit({**state, "code": "stale_manifest", "message": "Run tools update to refresh the active registry declarations."}, status="error")
                        raise click.exceptions.Exit(1)
                    manager.check_hermes_version()
                    arguments = ["-p", profile] if profile else []
                    state["hermes_doctor"] = manager.hermes(
                        [*arguments, "plugins", "doctor", str(target)],
                        cwd=target.parents[2] if profile is None else target.parent.parent,
                        project=profile is None,
                    )
                emit(state)
                return
            if action == "uninstall":
                emit(manager.uninstall(target, prefix, profile=profile))
                return
            if allow_write and read_only:
                raise manager.IntegrationError("Choose --allow-write or --read-only.", "invalid_arguments")
            previous = manager.binding(target, prefix) if target.exists() else None
            if target.exists():
                manager.inspect(target, prefix)
            elif action == "update":
                raise manager.IntegrationError("Install the integration before updating it.", "not_installed")
            if groups is None and previous is None and interactive():
                available = manager.catalog(workspace)
                selected_groups = choose("Select tool groups", [
                    (f"{item['name']} · {item['tools']} tools ({item['read']} read, {item['write']} write)", item['name'])
                    for item in available
                ], multi=True, defaults=(item["name"] for item in available))
                groups = "all" if set(selected_groups) == {item["name"] for item in available} else ",".join(selected_groups)
                if not selected_groups:
                    raise manager.IntegrationError("Select at least one tool group.", "unknown_group")
            prior_receipt = manager._receipt(target, prefix) if target.exists() and manager.inspect(target, prefix).get("managed") else {}
            selection = groups or ("all" if prior_receipt.get("group_selection") == "all" else None)
            selected = manager.select_groups(
                workspace, selection if selection is not None else ",".join(previous["groups"]) if previous else "all",
            )
            effects = list(previous["allowed_effects"]) if previous else ["read"]
            if read_only:
                effects = ["read"]
            elif allow_write:
                effects = ["read", "write"]
            elif previous is None and interactive() and confirm("Allow Cerebro write operations?"):
                effects = ["read", "write"]
            missing = manager.missing_modules(workspace, selected)
            if missing and not yes and not confirm(
                f"Initialize required modules in {workspace}: {', '.join(missing)}? This may register the workspace",
            ):
                emit({"message": "Module initialization requires --yes or manual approval.",
                      "missing_modules": missing, "workspace": str(workspace)}, status="confirmation_required")
                raise click.exceptions.Exit(1)
            if missing:
                manager.initialize_modules(workspace, missing)
            config = {"install_prefix": str(prefix), "groups": selected, "allowed_effects": effects}
            result = manager.install(target, prefix, config, update=action == "update", profile=profile,
                                     selection="all" if selection == "all" or previous is None and groups is None else "explicit")
            activation = manager.activation(target, profile)
            emit({**result, **activation, **({"runtime_ready": True} if profile else {})})
        except click.exceptions.Exit:
            raise
        except (OSError, ValueError, ProfileError, RuntimeError, subprocess.SubprocessError) as exc:
            # Hermes output can contain private configuration; do not echo its captured diagnostics.
            message = str(exc) if not isinstance(exc, subprocess.SubprocessError) else "Hermes command failed or timed out. Check the selected profile locally."
            emit({"code": getattr(exc, "code", "integration_error"), "message": message}, status="error")
            raise click.exceptions.Exit(1) from None

    @click.group("tools", invoke_without_command=True, help="Install and manage agent tool integrations.")
    @click.pass_context
    def tools(ctx):
        if ctx.invoked_subcommand is None:
            if interactive():
                choice = choose("Select tools action", [(name.capitalize(), name) for name in
                                ("list", "install", "status", "update", "uninstall", "doctor")])
                if choice != "list":
                    run(choice)
                    return
            show_list()

    def show_list():
        emit({"integrations": [{"name": "hermes", "version": "0.22.2", "groups": manager.catalog(workspace)}]})

    tools.command("list", help="List integrations and the active registry's groups and tool counts.")(show_list)

    for action in ("install", "status", "update", "uninstall", "doctor"):
        def make_command(action):
            def command(**options):
                run(action, **options)
            command = click.option("--profile", help="Verified Hermes profile ID; mutually exclusive with --directory.")(command)
            command = click.option("--directory", type=click.Path(path_type=Path), help="Project directory; defaults to CWD.")(command)
            if action == "install":
                command = click.argument("integration", required=False)(command)
            if action in {"install", "update"}:
                command = click.option("--groups", help="Comma-separated registry groups or all; existing selection is preserved.")(command)
                command = click.option("--allow-write", is_flag=True, default=None, help="Explicitly authorize write operations.")(command)
                command = click.option("--read-only", is_flag=True, help="Explicitly replace existing grants with read-only access.")(command)
                command = click.option("--yes", "-y", is_flag=True, help="Authorize initialization of missing workspace modules.")(command)
            if action == "doctor":
                command = click.option("--trust-project", is_flag=True, help="Trust this project's plugins for this diagnostic invocation only.")(command)
            return click.command(action, help=f"{action.capitalize()} the Cerebro Hermes integration.")(command)
        tools.add_command(make_command(action))
    return tools
