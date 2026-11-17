"""Stable data contracts independent of terminal formatting."""

from typing import TypedDict


class LearningStatus(TypedDict):
    module: str
    available: bool
    initialized: bool
    database_id: str
    profile_id: str
    database: str
    schema_version: int
    supported_schema_version: int
    migrations_valid: bool
    integrity: str
