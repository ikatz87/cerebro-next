"""Explicit registration of trusted packaged code; metadata is never executed."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .declaration import ModuleDeclaration, ModuleError, validate_declaration
from cerebro.core.graph.protocol import ModuleAdapter


@dataclass(frozen=True)
class ModuleRegistration:
    """Static composition hooks; no user/workspace metadata may supply callables."""

    declaration: ModuleDeclaration
    source: Path
    catalog: Path
    install: Callable[[Path], dict]
    seed_skill: Callable[[Path, Path], None]
    adapter: ModuleAdapter
    # False defers validation to the installer before any activation writes.
    preflight_install: Callable[[Path], bool] | None = None
    readers: Mapping[str, Callable[..., dict]] = field(default_factory=dict)
    searchers: Mapping[str, Callable[[Path, str, int], list[dict]]] = field(default_factory=dict)


_REGISTRATIONS: dict[str, ModuleRegistration] = {}


def validate_registration(registration: ModuleRegistration) -> None:
    """Validate the entire integration before registration or filesystem writes."""
    if not isinstance(registration, ModuleRegistration):
        raise ModuleError("An explicit ModuleRegistration is required.", "invalid_module_declaration")
    validate_declaration(registration.declaration)
    adapter = registration.adapter
    required = ["session", "read_session"]
    if registration.declaration.entity_types:
        required.extend(("resolve_local", "resolve_uid"))
    if (not isinstance(registration.source, Path) or not registration.source.is_absolute()
            or not isinstance(registration.catalog, Path) or not registration.catalog.is_absolute()
            or not callable(registration.install) or not callable(registration.seed_skill)
            or (registration.preflight_install is not None and not callable(registration.preflight_install))
            or not isinstance(registration.readers, Mapping)
            or any(not isinstance(kind, str) or not callable(reader)
                   for kind, reader in registration.readers.items())
            or not isinstance(registration.searchers, Mapping)
            or any(kind not in registration.readers or not callable(search)
                   for kind, search in registration.searchers.items())
            or getattr(adapter, "module_key", None) != registration.declaration.module_key
            or getattr(adapter, "entity_types", None) != registration.declaration.entity_types
            or type(getattr(adapter, "schema_version", None)) is not int or adapter.schema_version < 1
            or any(not callable(getattr(adapter, name, None)) for name in required)):
        raise ModuleError("Module hooks, adapter, paths or declaration do not match.", "invalid_module_declaration")


def register_module(registration: ModuleRegistration) -> None:
    """Register reviewed Python code explicitly, without dynamic imports or I/O."""
    validate_registration(registration)
    key = registration.declaration.module_key
    if key in _REGISTRATIONS:
        raise ModuleError(f"Module {key} is already registered.", "invalid_module_declaration")
    _REGISTRATIONS[key] = registration


def registered_modules() -> dict[str, ModuleRegistration]:
    """Return a detached registry mapping; modules cannot mutate it accidentally."""
    for registration in _REGISTRATIONS.values():
        validate_registration(registration)
    return dict(_REGISTRATIONS)
