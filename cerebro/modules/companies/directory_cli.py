"""Explicit organization directory commands."""

from enum import StrEnum
from typing import Annotated

import typer

from cerebro.core.cli_decisions import FLAG_HELP, relationship_message, reviewed_change
from cerebro.core.cli_common import JsonCommand, module_result, module_error
from . import directory


class Kind(StrEnum):
    EMPLOYS = "EMPLOYS"
    HAS_BRANCH_AT = "HAS_BRANCH_AT"


class Action(StrEnum):
    END = "end"
    RESTORE = "restore"


class Channel(StrEnum):
    EMAIL = "email"
    PHONE = "phone"


class LegacyField(StrEnum):
    ADDRESS = "address"
    WORKING_HOURS = "working_hours"


def register(app):
    @app.command("link-types", cls=JsonCommand)
    def types(company_id: str):
        """Discover registered types with direction and endpoint requirements."""
        from cerebro.application.companies import _relationships
        module_result("link-types", _relationships, company_id, detail="types")

    @app.command("branch-link", cls=JsonCommand)
    def branch_link(company_id: str, place_id: str, expected_legacy_address: str | None = None):
        """Link an exact organization and Place, or resume their pending link."""
        module_result("branch-link", directory.link_branch, company_id, place_id, expected_legacy_address=expected_legacy_address)

    @app.command("branches", cls=JsonCommand)
    def branches(company_id: str, city: str | None = None, include_inactive: bool = False):
        """List all branches matching the selected organization and city."""
        module_result("branches", directory.list_branches, company_id, city=city, include_inactive=include_inactive)

    @app.command("branch-get", cls=JsonCommand)
    def branch_get(company_id: str, relationship_uid: str, include_inactive: bool = False):
        """Get the selected organization's exact branch."""
        module_result("branch-get", directory.get_branch, company_id, relationship_uid, include_inactive=include_inactive)

    @app.command("branch-update", cls=JsonCommand)
    def branch_update(company_id: str, relationship_uid: str, label: str | None = None, working_hours: str | None = None,
                      clear_label: bool = False, clear_working_hours: bool = False):
        """Update the selected branch's local label or working hours."""
        fields = {}
        for field, value, clear in (("label", label, clear_label), ("working_hours", working_hours, clear_working_hours)):
            if clear and value is not None:
                module_error(f"Cannot set and clear {field} together.", "invalid_arguments")
            if clear or value is not None:
                fields[field] = value
        module_result("branch-update", directory.update_branch, company_id, relationship_uid, **fields)

    @app.command("central-channels", cls=JsonCommand)
    def central(company_id: str):
        """Read explicitly confirmed central channels."""
        module_result("central-channels", directory.central_channels, company_id)

    @app.command("channel", cls=JsonCommand)
    def channel(company_id: str, purpose: Annotated[str, typer.Option()], kind: Annotated[Channel, typer.Option()],
                value: Annotated[str, typer.Option()], relationship_uid: str | None = None,
                remove: bool = False, confirm_legacy: bool = False):
        """Add or remove one confirmed central channel or one selected branch channel."""
        def change(root):
            def apply(_):
                return directory.set_channel(root, company_id, relationship_uid=relationship_uid,
                                             purpose=purpose, kind=kind.value, value=value, remove=remove,
                                             confirm_legacy=confirm_legacy)

            if not remove:
                return apply(None)

            def inspect():
                if relationship_uid is None:
                    return directory.central_channels(root, company_id)
                return directory.get_branch(root, company_id, relationship_uid)

            def describe(state):
                target = f"organization {company_id}"
                key = "central_channels"
                if relationship_uid is not None:
                    target += f", branch {relationship_uid}"
                    key = "channels"
                channel = {"purpose": purpose.strip(), "kind": kind.value, "value": value.strip()}
                if channel in state[key]:
                    return (f"Permanently remove {channel['purpose']} {channel['kind']} "
                            f"{channel['value']} from {target}. The organization remains.")

            return reviewed_change(root, inspect, describe, apply, direct=True)

        module_result("channel", change)

    @app.command("confirm-legacy", cls=JsonCommand)
    def legacy(company_id: str, relationship_uid: str, field: LegacyField, expected_value: str):
        """Confirm an exact legacy address against a Place or copy verified hours to the branch."""
        module_result("confirm-legacy", directory.confirm_legacy_detail, company_id, relationship_uid,
                      field=field.value, expected_value=expected_value)

    @app.command("complaint-contact", cls=JsonCommand)
    def complaint(company_id: str, city: str | None = None, relationship_uid: str | None = None):
        """Identify a complaint channel after selecting a branch. Sends nothing."""
        module_result("complaint-contact", directory.complaint, company_id, city=city, relationship_uid=relationship_uid)

    @app.command("employ", cls=JsonCommand)
    def employ(company_id: str, contact_ref: str):
        """Record this organization's employment of the selected Contact."""
        module_result("employ", directory.employ, company_id, contact_ref)

    @app.command("employments", cls=JsonCommand)
    def employments(company_id: str, include_inactive: bool = False, limit: int = 50, offset: int = 0):
        """List directed employment links by organization."""
        module_result("employments", directory.employments, company_id, include_inactive=include_inactive,
                      limit=limit, offset=offset)

    @app.command("link-get", cls=JsonCommand)
    def link_get(company_id: str, relationship_uid: str, kind: Kind, include_inactive: bool = False):
        """Get an exact directed relationship and check both endpoints."""
        module_result("link-get", directory.directory_edge, company_id, relationship_uid,
                      kind=kind.value, include_inactive=include_inactive)

    @app.command("link-lifecycle", cls=JsonCommand)
    def link_lifecycle(company_id: str, relationship_uid: str, kind: Kind, action: Action,
                       yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False):
        """End or restore the same relationship UID."""
        def change(root):
            def apply(_):
                return directory.link_lifecycle(root, company_id, relationship_uid, kind=kind.value, action=action.value)

            if action != Action.END:
                return apply(None)
            return reviewed_change(
                root, lambda: directory.directory_edge(root, company_id, relationship_uid, kind.value, include_inactive=True),
                lambda edge: relationship_message(edge) if edge["status"] != "soft_deleted" else None,
                apply, automation=yes,
            )
        module_result("link-lifecycle", change)
