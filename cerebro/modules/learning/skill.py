"""Editable local Markdown, seeded only during explicit module installation."""

from cerebro.core.modules import CATALOG, _child, _package_file, _read_file, _write_file
from cerebro.core.profiles import ProfileError, _read_registration, _workspace_directory


def seed_skill(root, legacy_skills):
    with _workspace_directory(root, write=True) as (canonical, workspace_fd):
        _read_registration(workspace_fd, canonical)
        with _child(workspace_fd, "learning") as module_fd:
            with _child(module_fd, "skills", create=True) as skills_fd:
                if _read_file(skills_fd, "skill.md", missing=True) is None:
                    _write_file(skills_fd, "skill.md", _package_file(CATALOG / "learning/SKILL.md"))


def read_skill(root):
    with _workspace_directory(root) as (canonical, workspace_fd):
        _read_registration(workspace_fd, canonical)
        with _child(workspace_fd, "learning") as module_fd:
            with _child(module_fd, "skills") as skills_fd:
                record = _read_file(skills_fd, "skill.md", missing=True)
                if record is None:
                    raise ProfileError("Learning skill is missing; restore it or run cerebro modules install learning.", "skill_not_found")
                try:
                    return record[0].decode("utf-8")
                except UnicodeError as exc:
                    raise ProfileError("Learning skill must be UTF-8 Markdown.", "invalid_skill") from exc
