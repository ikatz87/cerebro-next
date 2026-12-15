"""Endpoint policies composed for owner-approved directory relationships."""

DIRECTORY_TYPES = {
    "EMPLOYS": (("companies", "company"), ("contacts", "contact"),
                "The source organization employs the target person."),
    "HAS_BRANCH_AT": (("companies", "company"), ("places", "place"),
                      "The source organization has a branch at the target place."),
}


def prepare_directory_types(root, *, apply=False, module_version=None):
    from cerebro.core.graph.relationships import prepare_owned_types
    return prepare_owned_types(root, DIRECTORY_TYPES, apply=apply, module_version=module_version)
