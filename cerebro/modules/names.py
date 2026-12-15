"""Stable module owners and public directory command names."""


def module_owner(name):
    return "companies" if name == "organizations" else name


def public_name(owner):
    return "organizations" if owner == "companies" else owner


def storage_entity_type(name):
    return "company" if name == "organization" else name
