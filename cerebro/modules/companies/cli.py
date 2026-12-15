"""Public commands for workspace-local organizations."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, confirmed_trash, module_error, module_result, select_query

from . import directory_cli, service, storage


app = typer.Typer(cls=JsonGroup, help="Manage organizations, their contact details, and roles offline.")

CompanyID = Annotated[str, typer.Argument(help="Organization UUID.")]
Name = Annotated[str, typer.Option(help="Organization name. Names may be shared by different companies.")]
OrganizationType = Annotated[str | None, typer.Option("--type", help="User-defined organization type.")]
Roles = Annotated[list[str] | None, typer.Option("--role", help="Role. Repeat to supply the full set of roles.")]
Phones = Annotated[list[str] | None, typer.Option("--phone", help="Phone number. Repeat to supply all numbers.")]
Emails = Annotated[list[str] | None, typer.Option("--email", help="Email address. Repeat to supply all addresses.")]
Website = Annotated[str | None, typer.Option(help="HTTP or HTTPS website URL.")]
Address = Annotated[str | None, typer.Option(help="Human-readable address.")]
WorkingHours = Annotated[str | None, typer.Option("--working-hours", help="Human-readable working hours.")]
Description = Annotated[str | None, typer.Option(help="Organization description.")]
Notes = Annotated[str | None, typer.Option(help="User notes.")]


class Lifecycle(StrEnum):
    ACTIVE = "active"
    DELETED = "soft_deleted"
    ALL = "all"


class ClearField(StrEnum):
    ORGANIZATION_TYPE = "organization_type"
    ROLES = "roles"
    PHONES = "phones"
    EMAILS = "emails"
    WEBSITE = "website"
    ADDRESS = "address"
    WORKING_HOURS = "working_hours"
    DESCRIPTION = "description"
    NOTES = "notes"


@app.callback()
def companies_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Select a workspace for Organizations."""


@app.command("create", cls=JsonCommand)
def create(
    name: Name,
    organization_type: OrganizationType = None,
    roles: Roles = None,
    phones: Phones = None,
    emails: Emails = None,
    website: Website = None,
    address: Address = None,
    working_hours: WorkingHours = None,
    description: Description = None,
    notes: Notes = None,
):
    """Create an organization with its own UUID."""
    module_result("create", service.create_company, name=name, organization_type=organization_type,
                  roles=roles, phones=phones, emails=emails, website=website, address=address,
                  working_hours=working_hours, description=description, notes=notes)


@app.command("get", cls=JsonCommand)
def get(
    company_id: CompanyID,
    include_deleted: Annotated[bool, typer.Option(help="Also accept a company in Trash.")] = False,
):
    """Read a company by UUID."""
    module_result("get", service.get_company, company_id, include_deleted=include_deleted)


@app.command("list", cls=JsonCommand, help="List companies newest first. Combined filters must all match.")
@app.command("search", cls=JsonCommand, help="Search records using the same filters as find.")
@app.command("find", cls=JsonCommand, help="Find companies with case-insensitive filters combined with AND.")
def search(
    context: typer.Context,
    name: Annotated[str | None, typer.Option(help="Company name substring.")] = None,
    organization_type: Annotated[str | None, typer.Option("--type", help="Organization type substring.")] = None,
    roles: Annotated[list[str] | None, typer.Option("--role", help="Exact role. Repeat to require every role.")] = None,
    phone: Annotated[str | None, typer.Option(help="Phone number substring.")] = None,
    email: Annotated[str | None, typer.Option(help="Email address substring.")] = None,
    website: Annotated[str | None, typer.Option(help="Website substring.")] = None,
    address: Annotated[str | None, typer.Option(help="Address substring.")] = None,
    status: Annotated[Lifecycle, typer.Option(help="Select active companies, Trash, or both.")] = Lifecycle.ACTIVE,
    query: Annotated[str | None, typer.Option(help="Search text for the record name.")] = None,
):
    name = select_query(query, name, "--name")
    module_result(context.info_name, service.list_companies, items=True, name=name,
                  organization_type=organization_type, roles=roles, phone=phone, email=email,
                  website=website, address=address, status=status.value)


@app.command("update", cls=JsonCommand)
def update(
    company_id: CompanyID,
    name: Annotated[str | None, typer.Option(help="New organization name.")] = None,
    organization_type: OrganizationType = None,
    roles: Roles = None,
    phones: Phones = None,
    emails: Emails = None,
    website: Website = None,
    address: Address = None,
    working_hours: WorkingHours = None,
    description: Description = None,
    notes: Notes = None,
    clear: Annotated[list[ClearField] | None, typer.Option(help="Clear an optional field or collection. Repeat as needed.")] = None,
):
    """Update supplied fields. Supplied collections replace existing values, and omitted ones are preserved."""
    fields = dict(name=name, organization_type=organization_type, roles=roles, phones=phones, emails=emails,
                  website=website, address=address, working_hours=working_hours, description=description, notes=notes)
    changes = {field: value for field, value in fields.items() if value is not None}
    for field in dict.fromkeys(clear or ()):
        if field.value in changes:
            module_error(f"Cannot set and clear {field.value} in the same update.", "invalid_arguments")
        changes[field.value] = None
    module_result("update", service.update_company, company_id, **changes)


@app.command("delete", cls=JsonCommand)
def delete(
    company_id: CompanyID,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm the move to Trash.")] = False,
):
    """Move a company to recoverable Trash after confirmation."""
    module_result("delete", confirmed_trash, company_id, yes,
                  service.get_company, service.delete_company, "company", "name")


@app.command("restore", cls=JsonCommand)
def restore(company_id: CompanyID):
    """Restore a company with its original UUID and details."""
    module_result("restore", service.restore_company, company_id)


@app.command("skill", cls=JsonCommand)
def skill():
    """Read the editable Organizations instructions for the selected workspace."""
    module_result("skill", lambda root: {"markdown": storage.read_skill(root)})


directory_cli.register(app)
