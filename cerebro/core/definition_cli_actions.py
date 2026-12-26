"""File handling and local-owner RecordHost calls for the definitions CLI."""

from contextlib import contextmanager
from difflib import unified_diff
from hashlib import sha256
import json
import os
import stat

from cerebro.application.definitions import record_recovery
from cerebro.application.definitions.format import DefinitionError, MAX_BYTES, load_definition
from cerebro.application.definitions.record_host import (
    RecordHost, _RIGHTS, _identity, _load, _module_id, _supported_rights,
)
from cerebro.application.definitions.record_pilot import (
    Confirmation, ModuleAvailabilityConfirmation, _OPERATIONS, _check_compatible,
)
from cerebro.recovery_storage import RecoveryStorage
from cerebro.workspace_recovery import RecoveryError, _absolute, _check_locked_path, _open_dir, _reject_unbound_record_storage

from .access import require_local_owner
from .cli_common import workspace_selectors
from .cli_decisions import TerminalRequired, decide
from .profiles import ProfileError
from .workspaces import select


def _parse(payload):
    document = load_definition(payload)
    if document["kind"] != "module" or not _module_id(document["id"]):
        raise DefinitionError("invalid_module_identity", "$.id")
    seen = set()
    for index, pin in enumerate(document["operations"]):
        if pin["id"] not in _OPERATIONS or pin["contract_version"] != 1 or pin["id"] in seen:
            raise DefinitionError("invalid_record_operation", f"$.operations[{index}]")
        seen.add(pin["id"])
    return document


def _file_parent(path):
    parent = _absolute(path.parent)
    if (".cerebro" in parent.parts or parent.is_relative_to(RecoveryStorage().root.parent)
            or any(char in path.name for char in "\r\n")):
        raise ProfileError("Use a file outside managed storage.", "unsafe_path")
    return parent


def _read(path):
    path = _file_parent(path) / path.name
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ProfileError("Use a regular JSON file.", "invalid_arguments")
        payload = stream.read(MAX_BYTES + 1)
    return payload, _parse(payload)


def _summary(payload, document):
    return {"module_id": document["id"], "revision": document["revision"], "sha256": sha256(payload).hexdigest()}


def _save(destination, payload):
    document = _parse(payload)
    parent = _file_parent(destination)
    if destination.suffix != ".json":
        raise ProfileError("Choose a new .json file.", "invalid_arguments")
    with _open_dir(parent) as directory:
        _check_locked_path(parent, directory)
        try:
            fd = os.open(destination.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
        except FileExistsError as exc:
            raise ProfileError("Destination already exists. Choose a new .json file.", "destination_exists") from exc
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(fd)
    return {**_summary(payload, document), "file": str(destination)}


def _encode(document):
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _draft(root, identity, module, destination, name):
    document = {
        "schema_version": "1.0", "kind": "module", "id": module, "revision": 1,
        "name": module if name is None else name, "fields": {"label": {"type": "string"}},
        "operations": [{"id": operation, "contract_version": 1}
                       for operation in ("record.create", "record.read", "record.list")],
    }
    return _save(destination, _encode(document))


def _edit(root, identity, source, destination, name, add_field, next_revision):
    payload, original = _read(source)
    if name is None and add_field is None and not next_revision:
        raise ProfileError("Choose --name, --add-field or --next.", "invalid_arguments")
    # The Core parser uses Decimal. Never silently round a numeric annotation when reformatting.
    document = json.loads(payload)
    if "annotations" in original:
        try:
            annotations = _parse(_encode(document))["annotations"]
        except DefinitionError:
            annotations = None
        if annotations != original["annotations"]:
            raise ProfileError("Edit these numeric annotations in a text editor to preserve precision.",
                               "invalid_arguments")
    if name is not None:
        document["name"] = name
    if add_field is not None:
        field, separator, kind = add_field.partition(":")
        if not separator or field in document["fields"]:
            raise ProfileError("Supply a new optional field as NAME:TYPE.", "invalid_arguments")
        document["fields"][field] = {"type": kind, "required": False}
    if next_revision:
        document["revision"] += 1
    return _save(destination, _encode(document))


def _validate(root, identity, source):
    return _summary(*_read(source))


def _host(root, identity, module, *, rights_only=False):
    host = RecordHost(identity)
    # The selected registration and the immutable catalog entry must describe the same path.
    with host._locked(module, rights_only=rights_only) as locked:
        if locked[1].inventory.workspace != root:
            raise ProfileError("The workspace does not match its Recovery catalog.", "profile_mismatch")
    return host


def _history(root, identity, module):
    host = _host(root, identity, module)
    return {"module_id": module, "revisions": host.revisions(module)}


def _export(root, identity, module, destination, revision):
    host = _host(root, identity, module)
    payload = host.export(module, revision=revision)
    if payload is None:
        raise ProfileError("Definition revision not found.", "definition_revision_not_found")
    return _save(destination, payload)


def _snapshot(host, module, required):
    revision, rights = host.rights(module)
    if not required <= rights:
        raise ProfileError("Missing module rights.", "operation_unavailable")
    with host._locked(module) as locked:
        return revision, host._checkpoint(locked)


def _review(root, identity, consequence):
    try:
        return decide(root, consequence, identity=identity)
    except TerminalRequired:
        return False


def _confirm(host, root, request, snapshot, consequence):
    if not _review(root, request.profile_id, consequence):
        return None
    # RecordHost atomically rechecks the grant token, checkpoint and exact request.
    approval = host.confirm(request, approved=True)
    grant_revision, checkpoint = snapshot
    if approval.checkpoint != checkpoint or host.rights(request.module_id)[0] != grant_revision:
        raise ProfileError("Authorization changed.", "confirmation_required")
    return approval


def _enrollment_target(locked, root):
    catalog, initial, _, workspace_fd, private_fd, _, mount = locked
    if initial.inventory.workspace != root:
        raise ProfileError("Wrong Recovery workspace.", "profile_mismatch")
    # Reject even a completed record intent with missing enrollment evidence.
    if catalog._ordinary_pending() is not None:
        raise ProfileError("Pending Recovery operation.", "recovery_pending")
    try:
        _reject_unbound_record_storage(private_fd)
    except RecoveryError as exc:
        raise ProfileError("Unbound record storage.", "unbound_record_storage") from exc
    return (_identity(locked), mount, record_recovery._identity(workspace_fd),
            record_recovery._identity(private_fd), _load(locked)[0])


class _ReviewedEnrollment:
    """Keep the reviewed target locked through the existing initializer's write."""

    def __init__(self, storage, root, target):
        self.root = storage.root
        self._storage = storage
        self._workspace = root
        self._target = target

    @contextmanager
    def workspace(self, workspace_id):
        require_local_owner()
        # Acquire Recovery only once. The initializer can nest the workspace lock.
        with record_recovery._locked_host(self._storage, workspace_id) as locked:
            if _enrollment_target(locked, self._workspace) != self._target:
                raise ProfileError("Workspace changed.", "confirmation_required")
            yield locked[0]


def _prepare_recovery(root, identity):
    storage = RecoveryStorage()
    with record_recovery._locked_host(storage, identity) as locked:
        target = _enrollment_target(locked, root)
    # The locked initializer creates only an empty checkpoint. It cannot adopt data.
    if not _review(root, identity, None):
        return None
    # Re-resolve the original selector without following a new name binding.
    if select(*workspace_selectors()) != root:
        raise ProfileError("Workspace changed.", "confirmation_required")
    reviewed = _ReviewedEnrollment(storage, root, target)
    record_recovery._initialize_record_checkpoint(reviewed, identity, approved=True)
    return {"workspace": {"root": str(root), "profile_id": identity}, "recovery_prepared": True,
            "rights_granted": False, "modules_activated": False}


def _list_rights(root, identity):
    return {"supported_rights": sorted(_RIGHTS)}


_RIGHT_NAMES = {
    "definition.read": "inspect definitions", "definition.use": "use the module",
    "definition.edit": "edit definitions", "definition.activate": "activate definitions",
    "definition.history": "read definition history", "module.lifecycle": "enable or disable the module",
    "effect.read": "perform reads", "effect.write": "perform writes", "record.history": "read previous results",
    "record.read": "read a record", "record.list": "list records", "record.search": "search records",
    "record.create": "create records", "record.update": "edit records", "record.delete": "move records to Trash",
    "graph.sync": "synchronize Graph", "graph.link": "link Graph entities",
}


def _rights_message(module, revision, current, proposed):
    contacts = module == "builtin.contacts"
    target = "Contacts (builtin.contacts) for Workflow" if contacts else module
    parts = [f"{target}, rights revision {revision}."]
    for verb, delta in (("Grant", proposed - current), ("Remove", current - proposed)):
        if delta:
            names = [_RIGHT_NAMES[right] for right in sorted(delta)]
            parts.append(f"{verb} permission to {', '.join(names)}.")
    if proposed == current:
        parts.append("Renew the same rights at a new revision. Earlier authorizations may expire.")
    if contacts:
        needed = {"definition.read", "effect.read", "record.list"}
        if needed <= current and not needed <= proposed:
            history = " and access to previous results" if "record.history" in current else ""
            parts.append(f"Workflow loses contact counts{history}.")
        elif needed <= proposed and not needed <= current:
            parts.append("Workflow can count contacts under an approved plan.")
        elif needed <= proposed and "record.history" in current - proposed:
            parts.append("Workflow can still count contacts but cannot read earlier results.")
        parts.append("Contacts remain unchanged.")
    else:
        parts.append("Stored records remain. Module availability is unchanged.")
    return " ".join(parts)


def _rights(root, identity, module, expected=None, names=None, *, revoke=False):
    supported = _supported_rights(module)
    if not supported:
        raise ProfileError("Invalid module ID.", "invalid_module_identity")
    host = _host(root, identity, module, rights_only=True)
    revision, current = host.rights(module)
    if expected is None:
        return {"module_id": module, "rights_revision": revision, "rights": sorted(current)}
    if revision != expected:
        raise ProfileError("Stale rights revision.", "declarative_policy_conflict")
    if revoke:
        if not current:
            raise ProfileError("No rights to revoke.", "rights_already_empty")
        proposed = frozenset()
    else:
        if not names or len(set(names)) != len(names) or not supported.issuperset(names):
            raise ProfileError("Invalid rights.", "invalid_arguments")
        proposed = frozenset(names)
    message = _rights_message(module, revision, current, proposed)
    if not _review(root, identity, message):
        return None
    # RecordHost revalidates the registered workspace and compares the revision under lock.
    revision = host.set_rights(module, proposed, expected_revision=revision, approved=True)
    return {"module_id": module, "rights_revision": revision, "rights": sorted(proposed)}


def _previous(host, module, revision):
    # An empty, explicitly enrolled checkpoint has no read view yet. Test only
    # membership here. All existing definitions go through the normal read gate.
    with host._operation(module, mode="write") as ((publication, _), authority):
        if not all(authority.access.allows(module, right)
                   for right in ("definition.read", "definition.edit", "effect.read")):
            raise ProfileError("Missing module rights.", "operation_unavailable")
        if not any(entry.module_id == module for entry in publication.checkpoint.inventory.databases):
            if revision != 1:
                raise ProfileError("Unexpected initial revision.", "definition_revision_conflict")
            return b""
    previous = host.export(module)
    if previous is None or load_definition(previous)["revision"] != revision - 1:
        raise ProfileError("Unexpected revision.", "definition_revision_conflict")
    return previous


def _lines(payload):
    # Preserve JSON text and numeric precision. Escape terminal controls in the preview.
    return ["".join(char if char.isprintable() else ascii(char)[1:-1] for char in line)
            for line in payload.decode("utf-8").split("\n")]


def _proposal(root, identity, source, *, activate):
    payload, document = _read(source)
    module, revision = document["id"], document["revision"]
    host = _host(root, identity, module)
    required = {"definition.read", "definition.edit", "effect.read"}
    if activate:
        required.update({"definition.activate", "effect.write"})
    snapshot = _snapshot(host, module, required)
    previous = _previous(host, module, revision)
    _check_compatible(load_definition(previous) if previous else None, document)
    expected = revision - 1 if previous else None
    summary = _summary(payload, document)
    if not activate:
        return {
            **summary, "previous_revision": expected,
            "diff": "\n".join(unified_diff(_lines(previous) if previous else [], _lines(payload),
                                          fromfile=f"revision {expected}" if previous else "new module",
                                          tofile=f"revision {revision}", lineterm="")),
        }
    request = Confirmation(identity, module, "definition.activate", expected, summary["sha256"])
    operations = ", ".join(_RIGHT_NAMES[item["id"]] for item in document["operations"])
    message = (f"Activate {module} revision {revision} from {source}. "
               f"Available under existing rights: {operations}. No rights granted.")
    approval = _confirm(host, root, request, snapshot, message)
    if approval is None:
        return None
    if _read(source)[0] != payload:
        raise ProfileError("Draft changed.", "confirmation_required")
    active = host.activate(module, payload, expected=expected, approval=approval)
    return {"module_id": module, "revision": active, "sha256": summary["sha256"]}


def _availability(root, identity, module, revision, *, enabled):
    host = _host(root, identity, module)
    snapshot = _snapshot(host, module, {"module.lifecycle", "effect.write"})
    # Use only the administrative availability contract. A disabled module has
    # no readable active revision. The owner supplies it and Core checks it.
    with host._operation(module, mode="write") as ((publication, _), authority):
        state = publication.availability(module, authority=authority)
        parent = publication.checkpoint.transition_digest
    if state["enabled"] == enabled:
        raise ProfileError("Unexpected module state.", "module_availability_conflict")
    request = ModuleAvailabilityConfirmation(identity, module, revision, not enabled, enabled, parent)
    action = "Enable access under existing rights to" if enabled else "Disable access to"
    approval = _confirm(host, root, request, snapshot,
                        f"{action} {module} revision {revision}. Records, links and grants remain.")
    if approval is None:
        return None
    return host.set_availability(module, revision=revision, expected_enabled=not enabled, enabled=enabled,
                                 approval=approval)


ACTIONS = {
    "prepare-recovery": _prepare_recovery,
    "rights.list": _list_rights, "rights.show": _rights, "rights.replace": _rights,
    "rights.revoke": lambda *args: _rights(*args, revoke=True),
    "draft": _draft, "edit": _edit, "validate": _validate,
    "diff": lambda *args: _proposal(*args, activate=False),
    "activate": lambda *args: _proposal(*args, activate=True),
    "history": _history, "export": _export, "disable": _availability, "enable": _availability,
}
