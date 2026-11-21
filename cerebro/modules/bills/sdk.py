"""Required SDK session hooks for a module declaring no Graph entities."""

from contextlib import contextmanager

from cerebro.module_sdk import ModuleError

from .migrations import SCHEMA_VERSION
from .storage import transaction


class BillsRegistrationHooks:
    module_key = "bills"
    schema_version = SCHEMA_VERSION
    entity_types = ()

    @contextmanager
    def read_session(self, root):
        with transaction(root):
            yield self

    session = read_session

    def entities(self):
        return ()

    def pending(self):
        return {}

    def acknowledge(self, revisions):
        if revisions:
            raise ModuleError("Bills has no Graph delivery revisions.", "invalid_graph_entity")
