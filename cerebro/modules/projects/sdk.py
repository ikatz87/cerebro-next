"""Lifecycle hooks for Projects, which currently declares no Graph entities."""

from contextlib import contextmanager

from cerebro.module_sdk import ModuleError

from .storage import SCHEMA_VERSION, transaction


class ProjectsRegistrationHooks:
    module_key = "projects"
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
            raise ModuleError("Projects has no Graph delivery revisions.", "invalid_graph_entity")
