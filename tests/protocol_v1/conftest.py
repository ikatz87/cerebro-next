"""Reusable installation fixture for an independent module implementation."""

import importlib

import pytest

from cerebro.module_sdk import register_module
from cerebro.modules.registration import get_module_registrations
from .example_inventory import KEY, registration


@pytest.fixture
def example_module(tmp_path, monkeypatch):
    """Register trusted test code temporarily; keep normal discovery unchanged."""
    existing = get_module_registrations()
    registry = importlib.import_module("cerebro.module_sdk.registration")
    monkeypatch.setattr(registry, "_REGISTRATIONS", dict(existing))
    definition = registration(tmp_path / "example_catalog")
    register_module(definition)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    assert KEY in get_module_registrations()
    return definition
