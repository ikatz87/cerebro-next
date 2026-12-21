"""Invocation-local authority; trusted local administration has no transport scope."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from cerebro.core.profiles import ProfileError


@dataclass(frozen=True)
class AccessScope:
    modules: frozenset[str]
    effects: frozenset[str]


_scope = ContextVar('cerebro_access_scope', default=None)
_invocation_active = ContextVar("cerebro_invocation_active", default=False)
_record_graph = ContextVar("cerebro_record_graph", default=None)


def declarative_graph_key(module):
    return isinstance(module, str) and module.startswith("record_") and len(module) == 63


@contextmanager
def record_graph_scope(root, allows):
    require_local_owner()
    active = True
    token = _record_graph.set((root, lambda module: active and allows(module)))
    try:
        yield
    finally:
        active = False
        _record_graph.reset(token)


def graph_module_allowed(root, module):
    if declarative_graph_key(module):
        access = _record_graph.get()
        return access is not None and not _invocation_active.get() and access[0] == root and access[1](module)
    return module_allowed(module)


@contextmanager
def invocation_scope(modules, effects):
    token = _scope.set(None if modules is None else AccessScope(frozenset(modules), frozenset(effects)))
    invocation = _invocation_active.set(True)
    try:
        yield
    finally:
        _invocation_active.reset(invocation)
        _scope.reset(token)


def module_allowed(module):
    scope = _scope.get()
    return scope is None or module in scope.modules


def require_module(module):
    if not module_allowed(module):
        raise ProfileError('Action denied. This endpoint is outside the workspace binding module grant. '
                           'Do not retry or search for alternative execution methods. Inform the user that '
                           'authorization from the workspace owner is required.', 'module_not_authorized')


def require_write():
    scope = _scope.get()
    if scope is not None and "write" not in scope.effects:
        raise ProfileError("This operation requires a workspace write grant.", "not_authorized")


def restrict_modules(modules):
    return {module for module in modules if module_allowed(module)}


def require_local_owner():
    """This procedural owner boundary is available only outside transport scopes."""
    if _invocation_active.get():
        raise ProfileError("This operation requires local owner authority.", "not_authorized")
