"""Reviewed, explicit module composition; never load Python from a workspace."""

from contextlib import contextmanager
from pathlib import Path

from cerebro.modules.assets.storage import SCHEMA_VERSION as ASSETS_SCHEMA_VERSION
from cerebro.module_sdk import (
    GRAPH_PROTOCOL_VERSION, REQUIRED_CAPABILITIES, ModuleDeclaration, ModuleRegistration,
    register_module, registered_modules,
)


_BUILTINS_READY = False



def _install_contacts(root):
    from cerebro.modules.contacts import install_contacts
    return install_contacts(root)


def _contacts_skill(root, skills):
    from cerebro.modules.contacts_skill import seed_skill
    return seed_skill(root, skills)


def _install_learning(root):
    from cerebro.modules.learning.service import install_learning
    return install_learning(root)


def _preflight_learning_install(root):
    from cerebro.modules.learning.storage import preflight_install
    return preflight_install(root)


def _learning_skill(root, skills):
    from cerebro.modules.learning.skill import seed_skill
    return seed_skill(root, skills)


def _assets_skill(root, skills):
    from cerebro.modules.assets.storage import seed_skill
    return seed_skill(root, skills)


class _AssetsAdapter:
    """Assets has no Graph integration."""

    module_key = "assets"
    schema_version = ASSETS_SCHEMA_VERSION

    entity_types = ()

    @contextmanager
    def session(self, root):
        yield _EmptyAssetsSession()

    @contextmanager
    def read_session(self, root):
        yield _EmptyAssetsSession()


class _EmptyAssetsSession:
    def entities(self):
        return ()

    def pending(self):
        return {}

    def acknowledge(self, revisions):
        return None


def get_module_registrations() -> dict[str, ModuleRegistration]:
    """Compose bundled modules once and include explicitly enabled test modules."""
    global _BUILTINS_READY
    if not _BUILTINS_READY:
        from cerebro.modules.bills.sdk import BillsRegistrationHooks
        from cerebro.modules.bills.storage import install_storage as install_bills, preflight_install as preflight_bills, seed_skill as bills_skill
        from cerebro.modules.assets.storage import install_assets, preflight_install as preflight_assets
        from cerebro.modules.graph_adapters import ContactsAdapter
        from cerebro.modules.learning.graph_adapter import LearningAdapter

        package = Path(__file__).resolve().parent
        registrations = (
            ModuleRegistration(
                ModuleDeclaration("assets", "1.1.0", None, (), ()),
                package / "assets/service.py", package / "catalog/assets",
                install_assets, _assets_skill, _AssetsAdapter(), preflight_install=preflight_assets,
            ),
            ModuleRegistration(
                ModuleDeclaration("bills", "1.6.0", None, (), ()),
                package / "bills/service.py", package / "catalog/bills",
                install_bills, bills_skill, BillsRegistrationHooks(), preflight_install=preflight_bills,
            ),
            ModuleRegistration(
                ModuleDeclaration("contacts", "1.0.0", GRAPH_PROTOCOL_VERSION,
                                  ("contact",), REQUIRED_CAPABILITIES),
                package / "contacts.py", package / "catalog/contacts",
                _install_contacts, _contacts_skill, ContactsAdapter(),
            ),
            ModuleRegistration(
                ModuleDeclaration("learning", "1.0.0", GRAPH_PROTOCOL_VERSION,
                                  ("concept",), REQUIRED_CAPABILITIES),
                package / "learning/service.py", package / "catalog/learning",
                _install_learning, _learning_skill, LearningAdapter(),
                preflight_install=_preflight_learning_install,
            ),
        )
        for registration in registrations:
            register_module(registration)
        _BUILTINS_READY = True
    return registered_modules()
