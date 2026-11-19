"""Versioned declarations for trusted, explicitly registered module code."""

from dataclasses import dataclass
import re

from cerebro.core.profiles import ProfileError as ModuleError


GRAPH_PROTOCOL_VERSION = "1.0.0"
REQUIRED_CAPABILITIES = (
    "entity_registration", "entity_resolution", "lifecycle_sync", "reconciliation",
)
_IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,63}")
_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


@dataclass(frozen=True)
class ModuleDeclaration:
    """A protocol requirement, independent of SQLite and engine versions.

    Unknown capabilities are optional extensions. A module requiring an unknown
    mandatory feature must require a newer protocol minor version instead.
    """

    module_key: str
    module_version: str
    graph_protocol: str | None
    entity_types: tuple[str, ...]
    capabilities: tuple[str, ...]


def _invalid(message: str) -> None:
    raise ModuleError(message, "invalid_module_declaration")


def validate_declaration(declaration: ModuleDeclaration) -> None:
    """Reject malformed/unsupported declarations without performing I/O."""
    if not isinstance(declaration, ModuleDeclaration):
        _invalid("An explicit ModuleDeclaration is required.")
    if not isinstance(declaration.module_key, str) or not _IDENTIFIER.fullmatch(declaration.module_key):
        _invalid("Module key must be a lowercase identifier of at most 64 characters.")
    if not isinstance(declaration.module_version, str) or not _VERSION.fullmatch(declaration.module_version):
        _invalid("Module version must use major.minor.patch without prerelease suffixes.")
    for name, values in (("entity_types", declaration.entity_types), ("capabilities", declaration.capabilities)):
        if (not isinstance(values, tuple)
                or any(not isinstance(value, str) or not _IDENTIFIER.fullmatch(value) for value in values)
                or len(set(values)) != len(values)):
            _invalid(f"{name} must be a tuple of unique lowercase identifiers.")
    if not declaration.entity_types:
        if declaration.graph_protocol is not None or declaration.capabilities:
            _invalid("Modules without Graph entities must declare graph_protocol=None and no capabilities.")
        return
    if declaration.graph_protocol is None:
        raise ModuleError("Entity modules must declare a Graph protocol version.", "missing_graph_protocol")
    version = _VERSION.fullmatch(declaration.graph_protocol) if isinstance(declaration.graph_protocol, str) else None
    if version is None:
        _invalid("Graph protocol version must use major.minor.patch without prerelease suffixes.")
    # A module declares its minimum protocol requirement. Future minors can add
    # required functionality, so this engine cannot promise to implement them.
    major, minor, _ = version.groups()
    if major != "1" or minor != "0":
        raise ModuleError("Module requires an unsupported Graph protocol version.", "incompatible_graph_protocol")
    if not set(REQUIRED_CAPABILITIES).issubset(declaration.capabilities):
        _invalid("Entity modules must declare registration, resolution, lifecycle sync and reconciliation.")
