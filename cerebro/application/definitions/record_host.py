"""Private local-owner host for protected declarative record operations."""

from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
import re
import stat
from uuid import uuid4

from cerebro.application.definitions import record_recovery
from cerebro.application.definitions.record_pilot import (
    Confirmation, ModuleAvailabilityConfirmation, PilotAuthority, _OPERATIONS, _READ,
)
from cerebro.application.definitions.record_storage import reject
from cerebro.application.definitions.types import QUALIFIED_ID
from cerebro.application.operations import ContractAccess
from cerebro.core import modules, profiles
from cerebro.core.access import require_local_owner
from cerebro.recovery_storage import RecoveryStorage, _RECORD_CHECKPOINT, _json
from cerebro.workspace_recovery import _check_locked_path


_POLICY = "record-policy.json"
_CONTACTS = "builtin.contacts"
_CONTACTS_RIGHTS = frozenset({"definition.read", "effect.read", "record.list", "record.history"})
_RIGHTS = frozenset(_OPERATIONS) | {
    "definition.read", "definition.use", "definition.edit", "definition.activate", "definition.history",
    "record.history", "module.lifecycle", "effect.read", "effect.write",
    "graph.sync", "graph.link",
}


@dataclass(frozen=True)
class _Approval:
    issuer: object
    checkpoint: str
    grant_token: str
    request: Confirmation | ModuleAvailabilityConfirmation


def _module_id(value):
    return (type(value) is str and QUALIFIED_ID.fullmatch(value) is not None
            and value.split(".", 1)[0] in {"user", "demo"})


def _supported_rights(module):
    """The Contacts exception applies only to policy evidence and its management."""
    if type(module) is str and module == _CONTACTS:
        return _CONTACTS_RIGHTS
    return _RIGHTS if _module_id(module) else frozenset()


def _identity(host):
    catalog, initial, _, _, _, registration, _ = host
    return {
        "format": 1,
        "uid": os.getuid(),
        "profile": initial.inventory.profile_id,
        "workspace": str(initial.inventory.workspace),
        "registration_digest": sha256(_json(registration)).hexdigest(),
        "catalog": list(record_recovery._identity(catalog._fd)),
    }


def _validate_grants(grants):
    if type(grants) is not dict:
        reject("invalid_declarative_policy")
    for module, grant in grants.items():
        supported = _supported_rights(module)
        if (not supported or type(grant) is not dict or set(grant) != {"revision", "token", "rights"}
                or type(grant["revision"]) is not int or grant["revision"] < 1
                or type(grant["token"]) is not str or re.fullmatch("[0-9a-f]{32}", grant["token"]) is None
                or type(grant["rights"]) is not list
                or any(type(right) is not str or right not in supported for right in grant["rights"])
                or grant["rights"] != sorted(set(grant["rights"]))):
            reject("invalid_declarative_policy")


def _load(host):
    catalog, _, path, *_ = host
    _check_locked_path(path, catalog._fd)
    try:
        result = modules._read_file(catalog._fd, _POLICY, missing=True)
    except (OSError, profiles.ProfileError):
        reject("invalid_declarative_policy")
    if result is None:
        return None, {}
    raw, (device, inode, digest) = result
    try:
        info = os.stat(_POLICY, dir_fd=catalog._fd, follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.getuid() or info.st_nlink != 1
                or (info.st_dev, info.st_ino) != (device, inode)):
            reject("invalid_declarative_policy")
        value = json.loads(raw)
        expected = {**_identity(host), "file": [device, inode]}
        if (type(value) is not dict or set(value) != {*expected, "grants"}
                or _json(value) != raw or _json({key: value[key] for key in expected}) != _json(expected)):
            reject("invalid_declarative_policy")
        _validate_grants(value["grants"])
    except (OSError, ValueError, RecursionError):
        reject("invalid_declarative_policy")
    return digest, value["grants"]


def _save(host, grants, previous):
    catalog, _, path, *_ = host
    fd = catalog._fd
    name = f".record-policy-{uuid4()}.tmp"
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            content = _json({
                **_identity(host), "file": list(record_recovery._identity(stream.fileno())), "grants": grants,
            })
            if len(content) > modules.MAX_FILE_SIZE:
                reject("invalid_declarative_policy")
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        _check_locked_path(path, fd)
        if _load(host)[0] != previous:
            reject("declarative_policy_conflict")
        os.replace(name, _POLICY, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            pass


@contextmanager
def _module_access(module_id, rights):
    """Use the same two scopes for discovery and invocation, only while locked."""
    active = True

    def allows(scope, right):
        require_local_owner()
        return active and scope in (module_id, "declarative") and right in rights

    try:
        yield ContractAccess("internal", allows)
    finally:
        active = False


class RecordHost:
    """Resolve authority for each call under the existing Recovery lock order."""

    def __init__(self, workspace_id):
        self._storage = RecoveryStorage()
        self._workspace_id = workspace_id
        self._issuer = object()

    @contextmanager
    def _locked(self, module_id, *, rights_only=False):
        require_local_owner()
        if not _module_id(module_id) and not (rights_only and _supported_rights(module_id)):
            reject("operation_unavailable")
        # Reuse the registered catalog, which is external to all workspace generations.
        with record_recovery._locked_host(self._storage, self._workspace_id) as host:
            yield host

    def set_rights(self, module_id, rights, *, expected_revision, approved=False):
        """Replace one explicit module grant, including revocation with an empty set."""
        if approved is not True:
            reject("confirmation_required")
        if type(expected_revision) is not int or expected_revision < 0 or type(rights) not in (set, frozenset):
            reject("invalid_arguments")
        rights = frozenset(rights)
        supported = _supported_rights(module_id)
        if any(type(right) is not str or right not in supported for right in rights):
            reject("invalid_arguments")
        with self._locked(module_id, rights_only=True) as host:
            previous, grants = _load(host)
            current = grants.get(module_id, {}).get("revision", 0)
            if current != expected_revision:
                reject("declarative_policy_conflict")
            revision = current + 1
            grants[module_id] = {"revision": revision, "token": uuid4().hex, "rights": sorted(rights)}
            _save(host, grants, previous)
            return revision

    def rights(self, module_id):
        """Inspect one module's grant without materializing defaults."""
        with self._locked(module_id, rights_only=True) as host:
            _, grants = _load(host)
            grant = grants.get(module_id)
            if grant is None:
                return 0, frozenset()
            return grant["revision"], frozenset(grant["rights"])

    def discover_modules(self, workspace) -> dict[str, tuple[str, ...]]:
        """Describe current record commands only, without invoking any record operation."""
        require_local_owner()
        with record_recovery._locked_host(self._storage, self._workspace_id) as host:
            if host[1].inventory.workspace != workspace:
                reject("profile_mismatch")
            _, grants = _load(host)
            candidates = {
                name: frozenset(grant["rights"]) for name, grant in grants.items()
                if {"definition.read", "definition.use"} <= set(grant["rights"])
                and _OPERATIONS.intersection(grant["rights"])
            }
            if not candidates:
                return {}
            # Prospective grants may precede enrollment or the first publication.
            # An empty journal has no read view. Never enroll or resume it here.
            with modules._child(host[0]._fd, record_recovery._RECORD_JOURNAL, missing=True) as journal:
                if journal is None:
                    return {}
                try:
                    os.stat(record_recovery._HEAD, dir_fd=journal, follow_symlinks=False)
                except FileNotFoundError:
                    return {}

            result = {}
            with record_recovery._publication_host(
                self._storage, self._workspace_id, mode="read", locked_host=host,
            ) as view:
                # Recovery validates the pinned images and excludes disabled members.
                # Only inspect active definition metadata, never rows or receipts.
                for name in sorted(candidates.keys() & view._modules.keys()):
                    pilot = view._modules[name]
                    with pilot._storage.transaction():
                        revision = pilot._storage.active_revision()
                        document = pilot._document(pilot._storage.definition(revision))
                    with _module_access(name, candidates[name]) as access:
                        permitted = tuple(sorted(
                            contract.id for contract, _ in pilot._bindings(document)
                            if access.can_describe(contract, module_id=name)
                        ))
                    if permitted:
                        result[name] = permitted
            return result

    @staticmethod
    def _checkpoint(host):
        saved = record_recovery._read_bytes(host[0]._fd, _RECORD_CHECKPOINT)
        if saved is None:
            reject("operation_unavailable")
        return sha256(saved).hexdigest()

    def confirm(self, request, *, approved=False):
        """Bind a procedural owner confirmation to the current grant and checkpoint."""
        if approved is not True:
            reject("confirmation_required")
        if (type(request) not in (Confirmation, ModuleAvailabilityConfirmation)
                or request.profile_id != self._workspace_id):
            reject("invalid_arguments")
        with self._locked(request.module_id) as host:
            _, grants = _load(host)
            grant = grants.get(request.module_id)
            if grant is None:
                reject("operation_unavailable")
            return _Approval(self._issuer, self._checkpoint(host), grant["token"], request)

    @contextmanager
    def _operation(self, module_id, *, mode, approval=None):
        with self._locked(module_id) as host:
            _, grants = _load(host)
            grant = grants.get(module_id)
            if grant is None or not grant["rights"]:
                reject("operation_unavailable")
            rights = frozenset(grant["rights"])
            checkpoint = self._checkpoint(host)

            def confirms(request):
                return (active and type(approval) is _Approval and approval.issuer is self._issuer
                        and approval.checkpoint == checkpoint and approval.grant_token == grant["token"]
                        and type(approval.request) is type(request)
                        and _json(asdict(approval.request)) == _json(asdict(request)))

            active = True
            try:
                with _module_access(module_id, rights) as access, record_recovery._publication_host(
                    self._storage, self._workspace_id, mode=mode, locked_host=host,
                ) as resource:
                    yield resource, PilotAuthority(self._workspace_id, access, confirms)
            finally:
                active = False

    @contextmanager
    def _workflow(self, run, *, locked=None):
        """Intersect trusted plan access with both live owner grants under REC-3 locks."""
        source = run.source["module"]["id"]
        target = run.destination["module"]["id"]
        metadata = run.host.plan
        require_local_owner()
        with (self._locked(source) if locked is None else nullcontext(locked)) as host:
            _, initial, _, root, private, registration, _ = host
            workspace = initial.inventory.workspace
            if (metadata.profile_id != self._workspace_id or workspace != run.host.workspace
                    or not _module_id(source) or not _module_id(target) or source == target):
                reject("operation_unavailable")
            policy, grants = _load(host)
            active = True

            def allows(scope, right):
                require_local_owner()
                return (active and metadata.access.allows(scope, right) is True
                        and (scope == "declarative" or scope in (source, target)
                             and right in grants.get(scope, {}).get("rights", ())))

            def check(*, history=False):
                common = {"definition.read", "definition.use", "record.read", "effect.read"}
                if history:
                    common.add("record.history")
                for module, rights in ((source, common), (target, common | {"record.create", "effect.write"})):
                    if not all(allows(module, right) for right in rights):
                        reject("operation_unavailable")
                _check_locked_path(workspace, root)
                _check_locked_path(workspace / ".cerebro", private)
                if (profiles._read_registration(private, workspace, noatime=True) != registration
                        or _load(host)[0] != policy):
                    reject("operation_unavailable")

            try:
                check()
                yield host, PilotAuthority(self._workspace_id, ContractAccess("internal", allows), lambda _: False), check
            finally:
                active = False

    @staticmethod
    def _finish(publication, finish, result):
        if result.checkpoint != publication.checkpoint and finish() != result.checkpoint:
            record_recovery._invalid()

    def activate(self, module_id, payload, *, expected, approval):
        with self._operation(module_id, mode="write", approval=approval) as ((publication, finish), authority):
            result = publication.activate(module_id, payload, expected=expected, authority=authority)
            self._finish(publication, finish, result)
            return result.response

    def call(self, module_id, operation, inputs, *, revision, request_id=None, approval=None):
        from .record_graph import record_references

        if type(operation) is not str or operation not in _OPERATIONS:
            reject("operation_unavailable")
        if operation in _READ:
            with self._operation(module_id, mode="read") as (view, authority):
                return record_references(view.call(module_id, operation, inputs, revision=revision, authority=authority))
        with self._operation(module_id, mode="write", approval=approval) as ((publication, finish), authority):
            result = publication.call(
                module_id, operation, inputs, revision=revision, request_id=request_id, authority=authority,
            )
            self._finish(publication, finish, result)
            if isinstance(result.response, dict) and "record" in result.response:
                publication.authorize_response(result.checkpoint, module_id, operation, revision, authority)
            return record_references(result.response)

    def active_revision(self, module_id):
        with self._operation(module_id, mode="read") as (view, authority):
            return view.active_revision(module_id, authority=authority)

    def export(self, module_id, *, revision=None):
        with self._operation(module_id, mode="read") as (view, authority):
            return view.export(module_id, authority=authority, revision=revision)

    def revisions(self, module_id):
        with self._operation(module_id, mode="read") as (view, authority):
            return view.revisions(module_id, authority=authority)

    def history(self, module_id, reference, *, revision):
        from .record_graph import record_references

        with self._operation(module_id, mode="read") as (view, authority):
            records = view.history(module_id, reference, revision=revision, authority=authority)
            return record_references({"items": records})["items"]

    def availability(self, module_id):
        with self._operation(module_id, mode="write") as ((publication, _), authority):
            return publication.availability(module_id, authority=authority)

    def set_availability(self, module_id, *, revision, expected_enabled, enabled, approval):
        with self._operation(module_id, mode="write", approval=approval) as ((publication, finish), authority):
            result = publication.set_availability(
                module_id, revision=revision, expected_enabled=expected_enabled, enabled=enabled, authority=authority,
            )
            self._finish(publication, finish, result)
            return result.response

    @contextmanager
    def _graph_operation(self, module_id, *, effect=None):
        from .record_graph import RecordGraphView

        with self._locked(module_id) as host:
            _, grants = _load(host)
            required = {"definition.read", "definition.use", "record.read", "effect.read"}
            if effect is not None:
                required.update((effect, "effect.write"))
            if not required <= set(grants.get(module_id, {}).get("rights", ())):
                reject("operation_unavailable")
            if effect is not None:
                # Finish a previously bound operation under the same locks. This
                # does not replay its input or authorize a new Graph effect.
                pending, completed = host[0]._operation_records()
                if pending != completed:
                    with modules._child(host[0]._fd, record_recovery._RECORD_JOURNAL) as journal_fd:
                        transition = record_recovery._pending_graph_transition(journal_fd, pending)
                    if (transition is None or transition.module_id != module_id or transition.graph_effect != effect
                            or any(not required <= set(grants.get(peer, {}).get("rights", ()))
                                   for peer in transition.graph_modules)):
                        reject("declarative_publication_pending")
                    with record_recovery._publication_host(
                        self._storage, self._workspace_id, mode="complete", locked_host=host,
                    ):
                        pass
            with record_recovery._publication_host(
                self._storage, self._workspace_id, mode="write", locked_host=host,
            ) as (publication, finish):
                view = RecordGraphView(publication.checkpoint.inventory, grants)
                if not view.visible_module(module_id):
                    reject("operation_unavailable")
                yield view, publication, finish, host[5]

    def sync_graph(self, module_id):
        from .record_graph import publish_graph

        with self._graph_operation(module_id, effect="graph.sync") as (view, publication, finish, registration):
            result = publish_graph(publication, module_id, registration, visibility=view.allows)
            self._finish(publication, finish, result)
            return result.response

    def resolve_graph(self, module_id, reference):
        with self._graph_operation(module_id) as (view, *_):
            return view.resolve(reference)

    def search_graph(self, module_id, *, entity_type=None):
        with self._graph_operation(module_id) as (view, *_):
            return view.entities(entity_type=entity_type)

    def traverse_graph(self, module_id, node_uid, *, depth=1):
        with self._graph_operation(module_id) as (view, *_):
            return view.traverse(node_uid, depth=depth)

    def link_graph(self, module_id, source, target, relation_type):
        from .record_graph import publish_graph

        with self._graph_operation(module_id, effect="graph.link") as (view, publication, finish, registration):
            link, endpoints = view.link(module_id, source, target, relation_type)
            result = publish_graph(publication, module_id, registration, link=link, linked_modules=endpoints,
                                   visibility=view.allows)
            self._finish(publication, finish, result)
            return result.response
