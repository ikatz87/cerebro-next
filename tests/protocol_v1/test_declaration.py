"""Version negotiation and stable public SDK import compatibility."""

from dataclasses import replace
import importlib

import pytest

import cerebro.module_sdk as sdk
from cerebro.modules.registration import get_module_registrations


def declaration(**changes):
    base = sdk.ModuleDeclaration("example_inventory", "1.0.0", "1.0.0", ("item",), sdk.REQUIRED_CAPABILITIES)
    return replace(base, **changes)


def test_public_sdk_imports_and_independent_version():
    required = {
        "Entity", "EntitySession", "ModuleAdapter", "EntityResolver", "ReadOnlyModuleAdapter",
        "RecoverableEntitySession", "ResolvedEntity", "ModuleDeclaration", "ModuleRegistration",
        "register_module", "registered_modules", "validate_declaration", "validate_registration",
        "parse_reference", "synchronize", "ModuleError", "GRAPH_PROTOCOL_VERSION", "REQUIRED_CAPABILITIES",
    }
    assert required <= set(sdk.__all__)
    for symbol in required:
        assert getattr(sdk, symbol) is not None
    assert sdk.GRAPH_PROTOCOL_VERSION == "1.0.0"
    assert importlib.import_module("cerebro").__version__ != sdk.GRAPH_PROTOCOL_VERSION


@pytest.mark.parametrize("version", ["1.0.0", "1.0.1", "1.0.999"])
def test_exact_and_compatible_patch_versions(version):
    sdk.validate_declaration(declaration(graph_protocol=version))


@pytest.mark.parametrize("version", ["0.9.0", "1.1.0", "2.0.0", "9.0.0"])
def test_future_minor_and_incompatible_major_are_explicit(version):
    with pytest.raises(sdk.ModuleError) as caught:
        sdk.validate_declaration(declaration(graph_protocol=version))
    assert caught.value.code == "incompatible_graph_protocol"


@pytest.mark.parametrize("changes,code", [
    ({"module_key": "../bad"}, "invalid_module_declaration"),
    ({"module_version": "latest"}, "invalid_module_declaration"),
    ({"graph_protocol": None}, "missing_graph_protocol"),
    ({"graph_protocol": "1.0.0-rc1"}, "invalid_module_declaration"),
    ({"entity_types": ("item", "item")}, "invalid_module_declaration"),
    ({"entity_types": ("Bad Type",)}, "invalid_module_declaration"),
    ({"entity_types": ["item"]}, "invalid_module_declaration"),
    ({"capabilities": ()}, "invalid_module_declaration"),
])
def test_invalid_declarations(changes, code):
    with pytest.raises(sdk.ModuleError) as caught:
        sdk.validate_declaration(declaration(**changes))
    assert caught.value.code == code


def test_optional_capabilities_and_entityless_modules():
    sdk.validate_declaration(declaration(capabilities=(*sdk.REQUIRED_CAPABILITIES, "future_optional")))
    sdk.validate_declaration(declaration(graph_protocol=None, entity_types=(), capabilities=()))
    learning = get_module_registrations()["learning"].declaration
    assert learning.graph_protocol == sdk.GRAPH_PROTOCOL_VERSION
    assert learning.entity_types == ("concept",)
    assert learning.capabilities == sdk.REQUIRED_CAPABILITIES
    assert "example_inventory" not in get_module_registrations()


def test_registration_validation_is_atomic(example_module):
    before = sdk.registered_modules()
    with pytest.raises(sdk.ModuleError):
        sdk.register_module(example_module)
    assert sdk.registered_modules() == before
    bad = replace(example_module, declaration=declaration(module_key="incompatible", graph_protocol="2.0.0"))
    with pytest.raises(sdk.ModuleError) as caught:
        sdk.register_module(bad)
    assert caught.value.code == "incompatible_graph_protocol"
    assert sdk.registered_modules() == before
    detached = sdk.registered_modules()
    detached.clear()
    assert sdk.registered_modules() == before


@pytest.mark.parametrize("reference,expected", [
    ("example_inventory:item:15", "15"),
    ("example_inventory:item:opaque%2Fkey%3A%CE%B1", "opaque/key:α"),
    ("example_inventory:item:%252F", "%2F"),
    ("example_inventory:item:email@example.com+tag", "email@example.com+tag"),
])
def test_safe_reference_parsing(reference, expected):
    assert sdk.parse_reference(reference) == ("example_inventory", "item", expected)


@pytest.mark.parametrize("reference", [
    "example_inventory:item:raw:colon", "example_inventory:item:raw/slash",
    "example_inventory:item:%00", "example_inventory:item:%0A", "example_inventory:item:%FF",
    "example_inventory:item:%", "example_inventory:item:", "Example:item:one",
])
def test_unsafe_references_are_rejected(reference):
    with pytest.raises(sdk.ModuleError) as caught:
        sdk.parse_reference(reference)
    assert caught.value.code == "invalid_entity_reference"
