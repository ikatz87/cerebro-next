"""Workspace-local editable Markdown instructions; never execute their contents."""

from cerebro.core.modules import CATALOG, _child, _package_file, _read_file, _skills, _write_file
from cerebro.core.profiles import ProfileError, _read_registration, _workspace_directory


def seed_skill(root, legacy_skills):
    """Seed only during explicit installation, preserving every existing customization."""
    with _workspace_directory(root, write=True) as (canonical, workspace_fd):
        _read_registration(workspace_fd, canonical)
        with _child(workspace_fd, "contacts") as module_fd:
            with _child(module_fd, "skills", create=True) as skills_fd:
                if _read_file(skills_fd, "skill.md", missing=True) is not None:
                    return
                content = _package_file(CATALOG / "contacts" / "skillInit.md")
                with _skills(legacy_skills, "contacts") as old_fd:
                    old = _read_file(old_fd, "SKILL.md", missing=True) if old_fd is not None else None
                if old is not None:
                    # The source remains untouched for manual comparison/recovery.
                    content = old[0]
                legacy_json = _read_file(workspace_fd, "contacts-skill.json", missing=True)
                if legacy_json is not None:
                    content += (b"\n\n## Preserved legacy JSON customization\n\n"
                                b"Review this historical guidance against current --help.\n\n```json\n"
                                + legacy_json[0] + b"\n```\n")
                try:
                    content.decode("utf-8")
                except UnicodeError as exc:
                    raise ProfileError("Legacy skill is not UTF-8; it was preserved. Repair it before retrying installation.",
                                       "invalid_skill") from exc
                _write_file(skills_fd, "skill.md", content)


def read_skill(root):
    """Read fresh UTF-8 Markdown without installing, regenerating, or touching SQLite."""
    with _workspace_directory(root) as (canonical, workspace_fd):
        _read_registration(workspace_fd, canonical)
        with _child(workspace_fd, "contacts") as module_fd:
            with _child(module_fd, "skills") as skills_fd:
                record = _read_file(skills_fd, "skill.md", missing=True)
                if record is None:
                    raise ProfileError("Contacts skill is missing; restore your Markdown file or run cerebro modules install contacts explicitly.",
                                       "skill_not_found")
                return record[0].decode("utf-8")
