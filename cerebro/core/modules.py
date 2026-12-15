"""Module installation, skill seeding, and bounded file removal."""

from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import stat
from uuid import uuid4

from .paths import get_skills_dir, validate_skills_path, workspace_skills_path
from cerebro.modules.names import public_name
from cerebro.mutation import protect

from .profiles import ProfileError, _check_directory, _read_registration, _workspace_directory, _workspace_lock, register_profile, require_registration, resolve_workspace


CATALOG = Path(__file__).resolve().parents[1] / "modules" / "catalog"
MODULE_SOURCES = {
    "assets": Path(__file__).resolve().parents[1] / "modules" / "assets" / "service.py",
    "bills": Path(__file__).resolve().parents[1] / "modules" / "bills" / "service.py",
    "calendar": Path(__file__).resolve().parents[1] / "modules" / "calendar" / "service.py",
    "companies": Path(__file__).resolve().parents[1] / "modules" / "companies" / "service.py",
    "contacts": Path(__file__).resolve().parents[1] / "modules" / "contacts.py",
    "learning": Path(__file__).resolve().parents[1] / "modules" / "learning" / "service.py",
    "links": Path(__file__).resolve().parents[1] / "modules" / "links" / "service.py",
    "notes": Path(__file__).resolve().parents[1] / "modules" / "notes" / "service.py",
    "projects": Path(__file__).resolve().parents[1] / "modules" / "projects" / "service.py",
    "shopping": Path(__file__).resolve().parents[1] / "modules" / "shopping" / "service.py",
    "tasks": Path(__file__).resolve().parents[1] / "modules" / "tasks" / "service.py",
}
MAX_FILE_SIZE = 1024 * 1024


def _registrations():
    from cerebro.modules.registration import get_module_registrations
    return get_module_registrations()


def _registration(name):
    from cerebro.module_sdk import validate_registration
    registrations = _registrations()
    if not isinstance(name, str) or name not in registrations:
        _error(f"Unknown module: {name}. Available modules: {', '.join(sorted(registrations))}.", "unknown_module")
    registration = registrations[name]
    validate_registration(registration)
    return registration


def _catalog(name):
    # Preserve the existing bundled-catalog override used by offline validation.
    return CATALOG / name if name in MODULE_SOURCES else _registration(name).catalog


def _error(message, code="invalid_module"):
    raise ProfileError(message, code)


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def _catalog_manifest(name):
    """Read manifests only from the predefined module catalog."""
    _registration(name)
    folder = _catalog(name)
    try:
        if folder.resolve() != folder:
            _error("Bundled module directory must not contain symbolic links.")
        descriptor = json.loads(_package_file(folder / "module.json"))
    except (OSError, ValueError, UnicodeError, RecursionError) as exc:
        raise ProfileError("Bundled module manifest is missing or invalid.", "invalid_module") from exc
    paths = {key: descriptor.get(key) for key in ("module_path", "associated_skill")} if isinstance(descriptor, dict) else {}
    if paths != {"module_path": "module.py", "associated_skill": "SKILL.md"}:
        _error("Bundled module manifest has unsupported or unsafe paths.")
    return descriptor


def _descriptor(name):
    manifest = _catalog_manifest(name)
    return {key: manifest[key] for key in ("module_path", "associated_skill")}


def module_info(name):
    """Return descriptive catalog metadata without inspecting any other workspace."""
    metadata = _catalog_manifest(name)
    if any(not isinstance(metadata.get(key), str) or not metadata[key].strip()
           for key in ("description", "details")):
        _error("Bundled module description is missing or invalid.")
    declaration = _registration(name).declaration
    return {"name": name, "description": metadata["description"], "details": metadata["details"],
            "integration": {"module_key": declaration.module_key,
                            "module_version": declaration.module_version,
                            "graph_protocol": declaration.graph_protocol,
                            "entity_types": list(declaration.entity_types),
                            "capabilities": list(declaration.capabilities),
                            "compatibility": "supported" if declaration.entity_types else "not_applicable"}}



def module_cli_metadata(name):
    """Optional public navigation metadata from a trusted bundled manifest."""
    return _catalog_manifest(name).get("cli", {})


def _package_file(path):
    """Read a regular packaged file without following symbolic links."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_SIZE:
            _error("Bundled module files must be bounded regular files.")
        content = stream.read(MAX_FILE_SIZE + 1)
        if len(content) > MAX_FILE_SIZE:
            _error("Bundled module file is too large.")
        return content


def _read_file(directory_fd, name, *, missing=False):
    """Read a private file through a pinned directory and verify its identity."""
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    except FileNotFoundError:
        if missing:
            return None
        _error(f"Module file is missing: {name}.", "module_not_installed")
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or info.st_size > MAX_FILE_SIZE):
            _error(f"Module file is unsafe: {name}.", "unsafe_module")
        content = stream.read(MAX_FILE_SIZE + 1)
        if len(content) > MAX_FILE_SIZE:
            _error(f"Module file is too large: {name}.", "unsafe_module")
        return content, (info.st_dev, info.st_ino, _digest(content))


def _write_file(directory_fd, name, content):
    """Publish a new private file without overwriting an existing file."""
    from cerebro.mutation import before_path_change
    before_path_change(directory_fd)
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory_fd)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        os.unlink(name, dir_fd=directory_fd)
        raise


def _publish_file(directory_fd, name, content, *, replace=False):
    """Publish complete bytes while holding the workspace lock."""
    temporary = f".module-{uuid4()}.tmp"
    _write_file(directory_fd, temporary, content)
    try:
        if not replace:
            try:
                os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError(name)
        os.replace(temporary, name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        os.fsync(directory_fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory_fd)
        except FileNotFoundError:
            pass


def _replace_file(directory_fd, name, content):
    """Atomically replace a previously validated managed manifest."""
    _publish_file(directory_fd, name, content, replace=True)


def _json(content):
    return (json.dumps(content, sort_keys=True, ensure_ascii=False) + "\n").encode()


@contextmanager
def _child(parent_fd, name, *, create=False, missing=False):
    """Open a private subdirectory without following links."""
    if create:
        if not os.path.lexists(f"/proc/self/fd/{parent_fd}/{name}"):
            from cerebro.mutation import before_path_change
            before_path_change(parent_fd)
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent_fd)
        except FileExistsError:
            pass
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    except FileNotFoundError:
        if missing:
            yield None
            return
        _error(f"Module directory is missing: {name}.", "module_not_installed")
    try:
        _check_directory(os.fstat(descriptor), private=True)
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def _storage(root, *, create=False, missing=False):
    """Lock installations only within the registered workspace."""
    with _workspace_directory(Path(root), write=create) as (canonical, workspace_fd):
        profile = _read_registration(workspace_fd, canonical)
        with _child(workspace_fd, "modules", create=create, missing=missing) as modules_fd, ExitStack() as locks:
            if modules_fd is not None:
                locks.enter_context(_workspace_lock(modules_fd))
            yield canonical, profile, modules_fd


@contextmanager
def _skills(base, name, *, create=False):
    """Open the skill destination through descriptors without following links."""
    validate_skills_path(base)
    descriptor = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in base.parts[1:]:
            if create:
                try:
                    from cerebro.mutation import before_path_change
                    if not os.path.lexists(f"/proc/self/fd/{descriptor}/{part}"):
                        before_path_change(descriptor)
                    os.mkdir(part, mode=0o700, dir_fd=descriptor)
                except FileExistsError:
                    pass
            try:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            except FileNotFoundError:
                yield None
                return
            os.close(descriptor)
            descriptor = child
        validate_skills_path(base)
        with _child(descriptor, f"cerebro-{name}", create=create, missing=not create) as skill_fd:
            yield skill_fd
    finally:
        os.close(descriptor)


def _receipt(module_fd, descriptor, root, profile, skills_dir=None):
    """Verify that the manifest describes only the current profile installation."""
    record = _read_file(module_fd, "module.json", missing=True)
    if record is None:
        return None
    try:
        receipt = json.loads(record[0])
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ProfileError("Installed module manifest is invalid.", "invalid_module") from exc
    required = {*descriptor, "root", "profile_id", "skills_dir", "module_hash", "skill_hash", "state"}
    if (not isinstance(receipt, dict) or set(receipt) not in (required, required | {"skill_mode"})
            or receipt.get("module_path") != descriptor["module_path"]
            or receipt.get("associated_skill") != descriptor["associated_skill"]
            or receipt.get("root") != str(root) or receipt.get("profile_id") != profile["profile_id"]
            or receipt.get("skill_mode", "cli") != "cli"
            or receipt.get("state") not in ("installing", "installed")
            or any(not isinstance(receipt.get(key), str) or len(receipt[key]) != 64
                   or any(char not in "0123456789abcdef" for char in receipt[key])
                   for key in ("module_hash", "skill_hash"))):
        _error("Installed module manifest does not match this profile.", "invalid_module")
    if not isinstance(receipt["skills_dir"], str):
        _error("Installed module manifest has no valid skills directory.", "invalid_module")
    # Recovery supplies a path it has already validated in the staged workspace.
    if skills_dir is None:
        skills_dir = workspace_skills_path(root, Path(receipt["skills_dir"]))
    if str(skills_dir) != receipt["skills_dir"]:
        _error("Installed module manifest does not match the validated skills directory.", "invalid_module")
    return receipt, record[1]


def _marker(modules_fd, name, root, profile, *, create=False, suffix="disabled"):
    """Use a profile-bound marker to prevent access to a partially removed module."""
    expected = _json({"module": name, "root": str(root), "profile_id": profile["profile_id"]})
    record = _read_file(modules_fd, f"{name}.{suffix}", missing=True)
    if record is not None and record[0] != expected:
        _error("Module activation marker does not match this profile.", "unsafe_module")
    if create and record is None:
        _publish_file(modules_fd, f"{name}.{suffix}", expected)
    return record is not None


def ensure_module_enabled(root, name, *, require_receipt=False):
    """Check activation, allowing legacy modules to operate without a receipt."""
    descriptor = _descriptor(name)
    with _storage(root, missing=True) as (canonical, profile, modules_fd):
        if modules_fd is not None and _marker(modules_fd, name, canonical, profile, suffix="inactive"):
            _error(f"Module {name} is disabled; run cerebro modules enable {public_name(name)}.", "module_disabled")
        if modules_fd is not None and _marker(modules_fd, name, canonical, profile):
            _error(f"Module {name} is uninstalled or incomplete. Inspect cerebro modules list.", "module_not_installed")
        if require_receipt:
            if modules_fd is not None:
                with _child(modules_fd, name, missing=True) as module_fd:
                    record = _receipt(module_fd, descriptor, canonical, profile) if module_fd is not None else None
                    if record is not None and record[0]["state"] == "installed":
                        if _check_content(module_fd, descriptor["module_path"], record[0]["module_hash"]) is not None:
                            return
            _error(f"Module {name} is not installed. Inspect cerebro modules list.", "module_not_installed")


def _check_content(directory_fd, filename, expected_hash):
    record = _read_file(directory_fd, filename, missing=True) if directory_fd is not None else None
    if record is not None and record[1][2] != expected_hash:
        _error(f"Managed file was modified and will be preserved: {filename}.", "modified_module")
    return record


@contextmanager
def _installation_parent(root_fd, relative):
    """Inspect a bounded installation path without traversing directory links."""
    descriptor = os.dup(root_fd)
    try:
        for part in relative.parts[:-1]:
            try:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            except FileNotFoundError:
                yield None
                return
            try:
                _check_directory(os.fstat(child), private=relative.parts[0] == ".cerebro")
            except Exception:
                os.close(child)
                raise
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)



def _installation_skills_dir(root, name):
    try:
        return get_skills_dir(root, require_registered=False)
    except ProfileError as exc:
        if (exc.code != "invalid_skills_path" or "HERMES_SKILLS_DIR" in os.environ
                or name not in MODULE_SOURCES or name == "contacts"):
            raise
        # CLI-only modules have no files to import from the unrelated default legacy path.
        return workspace_skills_path(root, root / ".cerebro" / name / "skills")


def install_new_workspace_module(root, name):
    _descriptor(name)
    from cerebro.recovery_validation import require_module_support
    require_module_support(name, _registration(name))
    root = resolve_workspace(root)
    _installation_skills_dir(root, name)
    try:
        return _install_with_recovery(root, name)
    except ProfileError as exc:
        if exc.code != "registration_race":
            raise
    return _install_with_recovery(root, name)


def _install_with_recovery(root, name):
    from .profiles import registration_scope

    with registration_scope(root, retained_database_code="database_error"):
        return _install_new_workspace_module(root, name)


def _install_new_workspace_module(root, name):
    """Roll back only new installation paths if automatic registration/install fails.

    Never recurse or remove pre-existing paths. Directory descriptors and no-follow
    opens retain the existing filesystem boundaries; same-uid hostile races are
    outside the CLI's security boundary.
    """
    _descriptor(name)
    root = resolve_workspace(root)
    skills = _installation_skills_dir(root, name).relative_to(root)
    files = [Path(".cerebro/modules") / f"{name}.disabled",
             Path(".cerebro/modules") / name / "module.py",
             Path(".cerebro/modules") / name / "module.json",
             skills / f"cerebro-{name}/SKILL.md",
             Path(f".cerebro/{name}.sqlite3"),
             Path(f".cerebro/{name}/skills/skill.md"),
             Path(f".cerebro/{name}/{name}.sqlite3"),
             *(Path(f".cerebro/{name}/{name}.sqlite3{suffix}") for suffix in ("-journal", "-wal", "-shm")),
             Path(".cerebro/graph.sqlite3"),
             *(Path(f".cerebro/graph.sqlite3{suffix}") for suffix in ("-journal", "-wal", "-shm")),
             Path(".cerebro/profile.json")]
    directories = sorted({parent for path in files for parent in path.parents if parent != Path(".")},
                         key=lambda path: len(path.parts), reverse=True)
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    locks = ExitStack()
    try:
        locks.enter_context(_workspace_lock(root_fd))
        # A concurrent first installation may have completed while waiting.
        try:
            require_registration(root)
        except ProfileError as exc:
            if exc.code != "workspace_not_registered":
                raise
        else:
            return install_module(root, name)
        existing = set()
        for path in [*files, *directories]:
            with _installation_parent(root_fd, path) as parent_fd:
                if parent_fd is not None:
                    try:
                        os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        existing.add(path)
        # A migrated database is existing user data even at its new pathname.
        # Rollback must never mistake it for disposable installation output.
        if Path(f".cerebro/{name}.sqlite3") in existing:
            existing.add(Path(f".cerebro/{name}/{name}.sqlite3"))
        try:
            register_profile(root)
            return install_module(root, name)
        except BaseException:
            try:
                for path in files:
                    if path in existing:
                        continue
                    with _installation_parent(root_fd, path) as parent_fd:
                        if parent_fd is None:
                            continue
                        try:
                            info = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
                        except FileNotFoundError:
                            continue
                        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                                or info.st_nlink != 1 or info.st_mode & 0o077):
                            _error("Automatic installation rollback encountered an unsafe file.", "rollback_failed")
                        os.unlink(path.name, dir_fd=parent_fd)
                for path in directories:
                    if path in existing:
                        continue
                    with _installation_parent(root_fd, path) as parent_fd:
                        if parent_fd is not None:
                            try:
                                os.rmdir(path.name, dir_fd=parent_fd)
                            except FileNotFoundError:
                                pass
                            except OSError as exc:
                                import errno
                                if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                                    raise
            except (OSError, ProfileError) as exc:
                raise ProfileError("Automatic installation failed and rollback could not finish. Existing data was preserved; inspect this workspace before retrying.",
                                   "rollback_failed") from exc
            raise
    finally:
        locks.close()
        os.close(root_fd)


def install_module(root, name, *, allow_migrations=True):
    """Install code and database; preserve legacy Skills and discover instructions via CLI."""
    descriptor = _descriptor(name)
    registration = _registration(name)
    from cerebro.recovery_validation import require_module_support
    require_module_support(name, registration)
    return _install_module(root, name, descriptor, registration, allow_migrations=allow_migrations)


@protect
def _install_module(root, name, descriptor, registration, *, allow_migrations):
    code = _package_file(registration.source)
    skill = _package_file(_catalog(name) / descriptor["associated_skill"])
    try:
        with ExitStack() as stack:
            preflight_complete = True
            if registration.preflight_install is not None:
                # Keep compatibility checks and activation under the same workspace lock.
                canonical, _ = stack.enter_context(_workspace_directory(Path(root)))
                preflight_complete = registration.preflight_install(canonical)
            canonical, profile, modules_fd = stack.enter_context(_storage(root, missing=True))
            if not allow_migrations:
                _require_current_storage(canonical, name, preflight_complete)
            module_fd = None
            if modules_fd is not None:
                _marker(modules_fd, name, canonical, profile)
                module_fd = stack.enter_context(_child(modules_fd, name, missing=True))
            previous = None
            existing_code = None
            if module_fd is not None:
                previous = _receipt(module_fd, descriptor, canonical, profile)
            skills_dir = Path(previous[0]["skills_dir"]) if previous else _installation_skills_dir(canonical, name)
            with _skills(skills_dir, name, create=False):
                if module_fd is not None:
                    existing_code = _read_file(module_fd, descriptor["module_path"], missing=True)
                if previous is None and existing_code is not None:
                    _error("Unmanaged module or skill already exists; it was preserved.", "module_conflict")
                if previous is not None:
                    _check_content(module_fd, descriptor["module_path"], previous[0]["module_hash"])
                    if existing_code is not None:
                        # This is an inert historical snapshot, never executed.
                        # Preserve its validated bytes/hash across runtime upgrades.
                        code = existing_code[0]
            receipt = {**descriptor, "root": str(canonical), "profile_id": profile["profile_id"],
                       "skills_dir": str(skills_dir), "module_hash": _digest(code),
                       "skill_hash": _digest(skill), "state": "installing", "skill_mode": "cli"}
            if not preflight_complete:
                # The explicit install must recover storage and validate compatibility first.
                result = registration.install(canonical)
            if modules_fd is None:
                _, _, modules_fd = stack.enter_context(_storage(root, create=True))
            if module_fd is None:
                module_fd = stack.enter_context(_child(modules_fd, name, create=True))
            _marker(modules_fd, name, canonical, profile, create=True)
            if previous is None:
                _publish_file(module_fd, "module.json", _json(receipt))
            else:
                _replace_file(module_fd, "module.json", _json(receipt))
            if existing_code is None:
                _publish_file(module_fd, descriptor["module_path"], code)
            if preflight_complete:
                result = registration.install(canonical)
            registration.seed_skill(canonical, skills_dir)
            if registration.declaration.entity_types:
                from cerebro.core.graph.registry import synchronize
                # Keep failed/interrupted installs unavailable until delivery succeeds.
                synchronize(canonical, registration.adapter)
            receipt["state"] = "installed"
            _replace_file(module_fd, "module.json", _json(receipt))
            from cerebro.mutation import before_path_change
            before_path_change(modules_fd)
            os.unlink(f"{name}.disabled", dir_fd=modules_fd)
            if _marker(modules_fd, name, canonical, profile, suffix="inactive"):
                from cerebro.mutation import before_path_change
                before_path_change(modules_fd)
                os.unlink(f"{name}.inactive", dir_fd=modules_fd)
            os.fsync(modules_fd)
            return {**result, "status": "already_installed" if previous else "installed",
                    "module_path": str(canonical / ".cerebro/modules" / name / descriptor["module_path"]),
                    "associated_skill": str(canonical / f".cerebro/{name}/skills/skill.md"),
                    "skills_dir": str(skills_dir)}
    except OSError as exc:
        raise ProfileError("Module installation stopped; existing data was preserved. Retry with the same paths to complete it.", "module_install_failed") from exc


def _plan(canonical, profile, modules_fd, name, descriptor):
    with _child(modules_fd, name) as module_fd:
        record = _receipt(module_fd, descriptor, canonical, profile)
        if record is None:
            _error("Module manifest is missing; no removal was attempted.", "module_not_installed")
        receipt, manifest_id = record
        code = _check_content(module_fd, descriptor["module_path"], receipt["module_hash"])
        skill = None
        skill_path = canonical / ".cerebro" / name / "skills" / "skill.md"
        if receipt.get("skill_mode") != "cli":
            skills_dir = Path(receipt["skills_dir"])
            skill_path = skills_dir / f"cerebro-{name}" / descriptor["associated_skill"]
            with _skills(skills_dir, name) as skill_fd:
                skill = _check_content(skill_fd, descriptor["associated_skill"], receipt["skill_hash"])
        return {"module": name, "root": str(canonical), "profile_id": profile["profile_id"],
                "module_path": str(canonical / ".cerebro/modules" / name / descriptor["module_path"]),
                "associated_skill": str(skill_path),
                "manifest": str(canonical / ".cerebro/modules" / name / "module.json"),
                "manifest_identity": list(manifest_id),
                "module_identity": list(code[1]) if code else None,
                "skill_identity": list(skill[1]) if skill else None}


def build_module_plan(root, name):
    """Prepare a removal plan without writing or deleting files."""
    descriptor = _descriptor(name)
    try:
        with _storage(root) as (canonical, profile, modules_fd):
            _marker(modules_fd, name, canonical, profile)
            return _plan(canonical, profile, modules_fd, name, descriptor)
    except OSError as exc:
        raise ProfileError("Module removal targets cannot be safely inspected.", "unsafe_module") from exc


@protect
def execute_module_plan(root, name, plan):
    """Revalidate the plan and delete only the three managed module files."""
    descriptor = _descriptor(name)
    try:
        with _storage(root) as (canonical, profile, modules_fd):
            if _plan(canonical, profile, modules_fd, name, descriptor) != plan:
                _error("Module installation changed after the removal plan was displayed.", "module_changed")
            _marker(modules_fd, name, canonical, profile, create=True)
            if _registration(name).declaration.entity_types:
                from cerebro.core.graph.storage import mark_unavailable
                mark_unavailable(canonical, name)
            with _child(modules_fd, name) as module_fd:
                with ExitStack() as stack:
                    skill_fd = None
                    if plan["skill_identity"] is not None:
                        skills_dir = Path(plan["associated_skill"]).parent.parent
                        skill_fd = stack.enter_context(_skills(skills_dir, name))
                    # Verify identities through the same descriptors used for deletion.
                    code = _read_file(module_fd, descriptor["module_path"], missing=True)
                    skill = (_read_file(skill_fd, descriptor["associated_skill"], missing=True)
                             if skill_fd is not None and plan["skill_identity"] is not None else None)
                    manifest = _read_file(module_fd, "module.json")
                    if (list(code[1]) if code else None) != plan["module_identity"]:
                        _error("Module code changed immediately before removal.", "module_changed")
                    if (list(skill[1]) if skill else None) != plan["skill_identity"]:
                        _error("Associated skill changed immediately before removal.", "module_changed")
                    if list(manifest[1]) != plan["manifest_identity"]:
                        _error("Module manifest changed immediately before removal.", "module_changed")
                    from cerebro.mutation import before_path_change
                    before_path_change(module_fd)
                    try:
                        if code is not None:
                            os.unlink(descriptor["module_path"], dir_fd=module_fd)
                        if skill is not None:
                            os.unlink(descriptor["associated_skill"], dir_fd=skill_fd)
                        os.unlink("module.json", dir_fd=module_fd)
                    except OSError as exc:
                        raise ProfileError(
                            "Module removal stopped; some managed files may already be removed. Database and profile were preserved.",
                            "module_uninstall_failed",
                        ) from exc
            try:
                os.rmdir(name, dir_fd=modules_fd)
            except OSError:
                pass
            return {"status": "uninstalled", "module": name, "root": str(canonical),
                    "preserved": [f"{name}.sqlite3", "profile.json"]}
    except OSError as exc:
        raise ProfileError("Module removal stopped; some managed files may already be removed. Database and profile were preserved.", "module_uninstall_failed") from exc


def _inventory_entry(root, profile, modules_fd, name, local_names):
    """Određuje stanje podržanog modula bez menjanja instalacije ili baze."""
    entry = {"name": name, "status": "available"}
    descriptor = _descriptor(name)
    from .profiles import _database_present

    with _workspace_directory(root) as (_, workspace_fd):
        legacy = name == "contacts" and _database_present(workspace_fd)
        with _child(workspace_fd, name, missing=True) as data_fd:
            current = data_fd is not None and _database_present(data_fd, filename=f"{name}.sqlite3")
        if legacy and current:
            _error("Both legacy and current module databases exist; neither was selected.", "database_conflict")
        data_present = legacy or current
    if data_present:
        entry["data_present"] = True
    if modules_fd is None:
        if data_present and name == "contacts":
            entry["legacy_database"] = True
        return entry
    inactive = _marker(modules_fd, name, root, profile, suffix="inactive")
    disabled = _marker(modules_fd, name, root, profile)
    if disabled:
        entry["disabled"] = True
    if name not in local_names:
        if data_present and not disabled and name == "contacts":
            entry["legacy_database"] = True
        return entry
    with _child(modules_fd, name) as module_fd:
        inspected = _receipt(module_fd, descriptor, root, profile)
        if inspected is None:
            return {**entry, "status": "incomplete", "error": "Installed module manifest is missing.",
                    "code": "module_not_installed"}
        receipt, _ = inspected
        code = _check_content(module_fd, descriptor["module_path"], receipt["module_hash"])
        missing = []
        # A legacy database cannot stand in for the module's current local storage.
        if not current:
            missing.append("database")
        if code is None:
            missing.append("module_code")
        entry.update({"module_path": str(root / ".cerebro/modules" / name / descriptor["module_path"]),
                      "associated_skill": str(root / f".cerebro/{name}/skills/skill.md"),
                      "manifest": str(root / ".cerebro/modules" / name / "module.json")})
        if missing:
            entry["missing"] = missing
        entry["status"] = ("incomplete" if missing or disabled or receipt["state"] != "installed"
                           else "installed")
        if entry["status"] == "installed" and inactive:
            entry.update(status="disabled", disabled=True)
        return entry


def _unregistered_inventory(root):
    """Inspect local installation remnants without trusting or creating a profile."""
    entries = [{**module_info(name), "status": "available", "initialized": False,
                "enabled": False, "available": False} for name in sorted(_registrations())]
    try:
        with _workspace_directory(root) as (_, workspace_fd):
            with _child(workspace_fd, "modules", missing=True) as modules_fd:
                if modules_fd is None:
                    return entries
                for entry in entries:
                    try:
                        with _child(modules_fd, entry["name"], missing=True) as module_fd:
                            if module_fd is not None:
                                entry.update({"status": "incomplete", "code": "workspace_not_registered",
                                              "error": "Local module directory exists but workspace registration is missing."})
                    except (ProfileError, OSError) as exc:
                        entry.update({"status": "invalid", "code": getattr(exc, "code", "unsafe_module"),
                                      "error": "Module installation cannot be safely inspected."})
    except ProfileError as exc:
        if exc.code != "workspace_not_registered":
            raise
    return entries


def list_modules(root):
    """Prikazuje dostupnost kataloga i proverava lokalne instalacije modula u profilu."""
    root = resolve_workspace(Path(root))
    try:
        require_registration(root)
    except ProfileError as exc:
        if exc.code != "workspace_not_registered":
            raise
        return _unregistered_inventory(root)
    with _storage(root, missing=True) as (canonical, profile, modules_fd):
        local_names = set(os.listdir(modules_fd)) if modules_fd is not None else set()
        names = set(_registrations())
        entries = []
        for name in sorted(names):
            try:
                if name not in _registrations():
                    _error("Module is not registered in the bundled catalog.", "unknown_module")
                result = _inventory_entry(canonical, profile, modules_fd, name, local_names)
            except ProfileError as exc:
                result = {"name": name, "status": "invalid", "error": str(exc), "code": exc.code}
            except (OSError, ValueError, UnicodeError, RecursionError, TypeError):
                result = {"name": name, "status": "invalid",
                          "error": "Module installation cannot be safely inspected.", "code": "unsafe_module"}
            if name in _registrations() and result["status"] != "invalid":
                result = {**module_info(name), **result}
            result["initialized"] = result["status"] in {"installed", "disabled"}
            result["enabled"] = result["status"] == "installed"
            result["available"] = result["enabled"] or bool(result.get("legacy_database") and not result.get("disabled"))
            entries.append(result)
        return entries



def module_skill_present(root, name):
    """Check the private editable skill file without reading its contents."""
    with _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, name, missing=True) as module_fd:
            if module_fd is None:
                return False
            with _child(module_fd, "skills", missing=True) as skills_fd:
                if skills_fd is None:
                    return False
                try:
                    info = os.stat("skill.md", dir_fd=skills_fd, follow_symlinks=False)
                except FileNotFoundError:
                    return False
                return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                        and bool(info.st_mode & stat.S_IRUSR) and not info.st_mode & 0o077
                        and info.st_size <= MAX_FILE_SIZE)


def available_module_keys(root):
    """Return active Graph participants with valid lifecycle state."""
    registrations = _registrations()
    return {entry["name"] for entry in list_modules(root)
            if registrations[entry["name"]].declaration.entity_types
            and (entry["status"] == "installed" or (entry.get("legacy_database") and not entry.get("disabled")))}


def _require_current_storage(root, name, preflight_complete=True):
    """Lifecycle toggles and default initialization never authorize migrations."""
    if name == "assets" and not preflight_complete:
        from cerebro.modules.assets.storage import database
        with database(root, graph_delivery=True):
            preflight_complete = True
    if not preflight_complete:
        _error(f"Module {name} requires owner-authorized recovery or migration.",
               "migration_required")
    if name == "learning":
        from cerebro.modules.learning.storage import database, SCHEMA_VERSION
        try:
            with database(root) as (db, *_):
                if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                    _error("Learning requires owner-authorized migration.", "migration_required")
        except ProfileError as exc:
            if exc.code != "module_not_installed":
                raise
    if name == "contacts":
        from cerebro.core.profiles import contacts_database
        from cerebro.modules.contacts import SCHEMA_VERSION
        try:
            with contacts_database(root, readonly=True) as (db, *_):
                if db.execute("SELECT schema_version FROM profile").fetchone()[0] != SCHEMA_VERSION:
                    _error("Contacts requires owner-authorized migration.", "migration_required")
        except ProfileError as exc:
            if exc.code != "module_not_installed":
                raise


@protect
def set_module_enabled(root, name, enabled):
    """Change availability only; retain every managed file and Graph identity."""
    descriptor = _descriptor(name)
    with _storage(root) as (canonical, profile, modules_fd):
        entry = _inventory_entry(canonical, profile, modules_fd, name, set(os.listdir(modules_fd)))
        if entry["status"] not in {"installed", "disabled"}:
            _error(f"Module {name} is incomplete. Inspect cerebro modules list before retrying cerebro init.", "module_not_installed")
        if enabled:
            registration = _registration(name)
            complete = registration.preflight_install(canonical) if registration.preflight_install else True
            _require_current_storage(canonical, name, complete)
            with _child(modules_fd, name) as module_fd:
                _receipt(module_fd, descriptor, canonical, profile)
            if _marker(modules_fd, name, canonical, profile, suffix="inactive"):
                from cerebro.mutation import before_path_change
                before_path_change(modules_fd)
                os.unlink(f"{name}.inactive", dir_fd=modules_fd)
                os.fsync(modules_fd)
        else:
            _marker(modules_fd, name, canonical, profile, create=True, suffix="inactive")
        return {"module": name, "enabled": enabled, "initialized": True,
                "available": enabled, "root": str(canonical)}


def module_preparation_pending(root, name):
    """Only a validated installation receipt and its durable guard authorize resumption."""
    with _storage(root, missing=True) as (canonical, profile, modules_fd):
        if modules_fd is None or not _marker(modules_fd, name, canonical, profile):
            return False
        with _child(modules_fd, name, missing=True) as fd:
            if fd is None:
                return False
            receipt = _receipt(fd, _descriptor(name), canonical, profile)
            return receipt is not None and receipt[0]["state"] == "installing"


def module_is_disabled(root, name):
    """Read the explicit availability toggle separately from uninstall markers."""
    with _storage(root, missing=True) as (canonical, profile, modules_fd):
        return modules_fd is not None and _marker(modules_fd, name, canonical, profile, suffix="inactive")


def ensure_module_active(root, name):
    """Enforce explicit availability while retaining legacy storage diagnostics."""
    if module_is_disabled(root, name):
        _error(f"Module {name} is disabled; run cerebro modules enable {public_name(name)}.", "module_disabled")
