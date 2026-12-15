"""Typed organization directory operations alongside the legacy Companies tools."""

from cerebro.modules.companies import directory
from cerebro.modules.directory_types import DIRECTORY_TYPES
from .operations import Effect, Operation, Parameter


def register_directory(registry):
    text = Parameter("string", "Nonempty text.", min_length=1)
    flag = Parameter("boolean", "Include authorized inactive history.")
    company = {"company_id": Parameter("string", "Selected organization UUID.", min_length=1)}
    uid = {"relationship_uid": Parameter("string", "Selected relationship UID from this organization.", min_length=1)}
    link = company | uid
    kind = Parameter("string", "Directed directory type. Discover with cerebro_companies_relationships detail=types.",
                     choices=tuple(DIRECTORY_TYPES))
    def add(name, description, effect, handler, parameters, required, *, endpoint=None):
        registry.register(Operation("cerebro_companies_" + name, description, "companies", effect, handler,
                                    parameters, tuple(required), required_modules=frozenset({endpoint}) if endpoint else frozenset()))

    add("branch_link", "Link one confirmed Place to this organization. Repeat the same pair to resume a pending link.",
        Effect.WRITE, directory.link_branch, company | {"place_id": text, "expected_legacy_address": Parameter(
            "string", "If structuring a legacy address, require its exact current value on both records.", min_length=1)},
        ("company_id", "place_id"), endpoint="places")
    add("branches", "Read all matching branch addresses in this organization, optionally by city. Requires Places.",
        Effect.READ, directory.list_branches, company | {"city": text, "include_inactive": flag}, company, endpoint="places")
    add("branch_get", "Read the exact organization/branch pair and its local channels.", Effect.READ,
        directory.get_branch, link | {"include_inactive": flag}, link, endpoint="places")
    add("branch_update", "Update or clear local branch data.", Effect.WRITE, directory.update_branch, link |
        dict.fromkeys(("label", "working_hours"), Parameter("string", "Text; null clears this field.", nullable=True)), link, endpoint="places")
    add("central_channels", "Get confirmed central organization channels.", Effect.READ, directory.central_channels,
        company, company)
    add("channel", "Set one central channel, or local channel with an explicit branch UID. Preserve legacy values.",
        Effect.WRITE, directory.set_channel, link | {"purpose": text, "kind": Parameter("string", "Channel kind.", choices=("email", "phone")),
        "value": text, "remove": Parameter("boolean", "Remove exactly this structured channel."),
        "confirm_legacy": Parameter("boolean", "Require exact current value in the legacy collection.")},
        ("company_id", "purpose", "kind", "value"))
    add("confirm_legacy", "Confirm one unchanged legacy field for the selected branch and Place.", Effect.WRITE,
        directory.confirm_legacy_detail, link | {"field": Parameter("string", "Legacy source field.", choices=("working_hours", "address")),
        "expected_value": text}, (*link, "field", "expected_value"), endpoint="places")
    add("complaint_contact", "Find local complaint channels. Ask the user to select any ambiguous branch. Sends nothing.",
        Effect.READ, directory.complaint, link | {"city": text}, company, endpoint="places")
    add("employ", "Record this organization -> selected active Contact. Requires Contacts.",
        Effect.WRITE, directory.employ, company | {"contact_ref": text}, (*company, "contact_ref"), endpoint="contacts")
    add("employments", "List directed employment links. Increase offset to continue.", Effect.READ,
        directory.employments, company | {"include_inactive": flag, "limit": Parameter("integer", "Page size.", minimum=1, maximum=500),
                                         "offset": Parameter("integer", "Prior links.", minimum=0)}, company, endpoint="contacts")
    add("link_get", "Read the checked organization relationship by type and UID.", Effect.READ, directory.directory_edge,
        link | {"kind": kind, "include_inactive": flag}, (*link, "kind"))
    add("link_lifecycle", "End or restore the same UID with active authorized endpoints.", Effect.WRITE,
        directory.link_lifecycle, link | {"kind": kind, "action": Parameter("string", "Lifecycle action.", choices=("end","restore"))},
        (*link, "kind", "action"))
