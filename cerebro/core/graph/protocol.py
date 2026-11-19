"""Schema-independent entity snapshots and durable module delivery contract."""

from collections.abc import Iterable, Iterator, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Entity:
    entity_type: str
    entity_uid: str
    created_at: str
    updated_at: str
    deleted_at: str | None = None


class EntitySession(Protocol):
    def entities(self) -> Iterable[Entity]:
        """Return a complete authoritative snapshot, including soft-deleted rows."""
        ...

    def pending(self) -> Mapping[str, str]:
        """Return durable delivery keys and their current revision tokens."""
        ...

    def acknowledge(self, revisions: Mapping[str, str]) -> None:
        """Conditionally remove only these delivered revisions, after Graph commit."""
        ...


class ModuleAdapter(Protocol):
    module_key: str
    schema_version: int
    entity_types: tuple[str, ...]

    def session(self, root: Path) -> AbstractContextManager[EntitySession]:
        """Hold a consistent snapshot and transactional acknowledgement session."""
        ...


def validate_entities(adapter: ModuleAdapter, entities: Iterable[Entity]) -> Iterator[Entity]:
    seen = set()
    for entity in entities:
        if (entity.entity_type not in adapter.entity_types or not isinstance(entity.entity_uid, str)
                or not entity.entity_uid.strip() or len(entity.entity_uid) > 512
                or not isinstance(entity.created_at, str) or not entity.created_at
                or not isinstance(entity.updated_at, str) or not entity.updated_at
                or (entity.entity_type, entity.entity_uid) in seen
                or (entity.deleted_at is not None
                    and (not isinstance(entity.deleted_at, str) or not entity.deleted_at))):
            raise ValueError("Adapter returned an invalid or duplicate entity identity or lifecycle.")
        seen.add((entity.entity_type, entity.entity_uid))
        yield entity


@dataclass(frozen=True)
class ResolvedEntity:
    """Authoritative metadata plus the module's opaque or numeric local identity."""

    entity: Entity
    local_id: str | int


class EntityResolver(Protocol):
    """Optional read-only extension; synchronization adapters remain compatible."""

    def resolve_local(self, root: Path, entity_type: str, local_id: str) -> ResolvedEntity | None:
        ...

    def resolve_uid(self, root: Path, entity_type: str, entity_uid: str) -> ResolvedEntity | None:
        ...


class ReadOnlyModuleAdapter(Protocol):
    """Optional maintenance extension; diagnostics never use writable sessions."""

    def read_session(self, root: Path) -> AbstractContextManager[EntitySession]:
        """Validate and hold a complete snapshot without migration or writes."""
        ...


class RecoverableEntitySession(Protocol):
    """Optional backup capability required before durable delivery acknowledgement."""

    def backup(self, directory_fd: int) -> str:
        """Create and verify a private, unique backup in the pinned directory."""
        ...
