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


@contextmanager
def invocation_scope(modules, effects):
    token = _scope.set(None if modules is None else AccessScope(frozenset(modules), frozenset(effects)))
    try:
        yield
    finally:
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
