"""Supported project fields and their input constraints."""

from enum import StrEnum
import unicodedata
from urllib.parse import urlsplit

from cerebro.module_sdk import ModuleError

from ..web_url import validate_web_url


class ProjectStatus(StrEnum):
    PLANNED = "planned"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class ProjectType(StrEnum):
    SOFTWARE = "software"
    HARDWARE = "hardware"
    AUTOMATION = "automation"
    RESEARCH = "research"
    PERSONAL = "personal"
    OTHER = "other"


class RecordType(StrEnum):
    DECISION = "decision"
    RATIONALE = "rationale"
    COMMAND = "command"
    PROBLEM = "problem"
    SOLUTION = "solution"
    REFERENCE = "reference"
    MILESTONE = "milestone"
    CONSTRAINT = "constraint"
    FINDING = "finding"


class RecordOptionalField(StrEnum):
    SOURCE = "source"


class OptionalField(StrEnum):
    DESCRIPTION = "description"
    PROJECT_TYPE = "project_type"
    LOCAL_PATH = "local_path"
    REPOSITORY_URL = "repository_url"
    DOCUMENTATION_PATH = "documentation_path"
    GOAL = "goal"
    NOTES = "notes"


_TEXT_LIMITS = {"name": 200, "description": 4096, "goal": 4096, "notes": 4096, "repository_url": 2048}
_PATH_FIELDS = {"local_path", "documentation_path"}
_RECORD_TEXT_LIMITS = {
    "title": 200, "content": 65536, "source": 4096, "created_by": 200, "query": 4096,
    "changed_by": 200, "change_reason": 4096,
}


def text(value, field):
    limit = _TEXT_LIMITS[field]
    allowed_controls = "\t\n\r" if field in {"description", "goal", "notes"} else ""
    if (not isinstance(value, str) or len(value) > limit or not value.strip()
            or any(unicodedata.category(char) in {"Cc", "Cs"} and char not in allowed_controls for char in value)):
        raise ModuleError(f"{field} must contain valid nonblank text of at most {limit} characters.",
                          "invalid_arguments")
    return value.strip()


def _path(value, field):
    # These are literal references. Neither existence nor containment is required.
    if (not isinstance(value, str) or len(value) > 4095 or not value.strip()
            or any(unicodedata.category(char) in {"Cc", "Cs"} for char in value)
            or len(value.encode("utf-8")) > 4095):
        raise ModuleError(f"{field} must be a nonblank path of at most 4095 UTF-8 bytes without control characters.",
                          "invalid_path")
    return value


def _choice(value, choices, field):
    try:
        return choices(value).value
    except ValueError as exc:
        raise ModuleError(f"{field} must be one of {', '.join(choices)}.", "invalid_arguments") from exc


def record_text(value, field):
    limit = _RECORD_TEXT_LIMITS[field]
    allowed_controls = "\t\n\r" if field in {"content", "source", "query"} else ""
    if (not isinstance(value, str) or len(value) > limit or not value.strip()
            or any(unicodedata.category(char) in {"Cc", "Cs"} and char not in allowed_controls for char in value)):
        raise ModuleError(f"{field} must contain valid nonblank text of at most {limit} characters.",
                          "invalid_arguments")
    return value


def normalize_record_type(value):
    return _choice(value, RecordType, "record_type")


def _repository_url(value):
    url = validate_web_url(text(value, "repository_url"))
    if "@" in urlsplit(url).netloc:
        raise ModuleError("Repository URLs must not contain embedded credentials.", "invalid_url")
    return url


def normalize(fields):
    normalized = {}
    for field, value in fields.items():
        if field in OptionalField and value is None:
            normalized[field] = None
        elif field in _PATH_FIELDS:
            normalized[field] = _path(value, field)
        elif field == "status":
            normalized[field] = _choice(value, ProjectStatus, field)
        elif field == "project_type":
            normalized[field] = _choice(value, ProjectType, field)
        elif field == "repository_url":
            normalized[field] = _repository_url(value)
        elif field in _TEXT_LIMITS:
            normalized[field] = text(value, field)
        else:
            raise ModuleError(f"Unknown Project field: {field}.", "invalid_arguments")
    return normalized
