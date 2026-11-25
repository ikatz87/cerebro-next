"""Reviewed, explicit module composition; never load Python from a workspace."""

from functools import partial
from pathlib import Path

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


def get_module_registrations() -> dict[str, ModuleRegistration]:
    """Compose bundled modules once and include explicitly enabled test modules."""
    global _BUILTINS_READY
    if not _BUILTINS_READY:
        from cerebro.modules.bills.sdk import BillsRegistrationHooks
        from cerebro.modules.bills.storage import install_storage as install_bills, preflight_install as preflight_bills, seed_skill as bills_skill
        from cerebro.modules.calendar import MODULE_VERSION as CALENDAR_VERSION
        from cerebro.modules.calendar.graph_adapter import CalendarAdapter
        from cerebro.modules.calendar.storage import (
            install_calendar, preflight_install as preflight_calendar, seed_skill as calendar_skill,
        )
        from cerebro.modules.assets.graph_adapter import AssetsAdapter
        from cerebro.modules.assets.storage import install_assets, preflight_install as preflight_assets
        from cerebro.modules.companies.graph_adapter import CompaniesAdapter
        from cerebro.modules.companies.storage import (
            install_companies, preflight_install as preflight_companies, seed_skill as companies_skill,
        )
        from cerebro.modules.graph_adapters import ContactsAdapter
        from cerebro.modules.learning.graph_adapter import LearningAdapter
        from cerebro.modules.links.graph_adapter import LinksAdapter
        from cerebro.modules.links.storage import install_links, preflight_install as preflight_links, seed_skill as links_skill

        from cerebro.modules.notes import MODULE_VERSION as NOTES_VERSION
        from cerebro.modules.notes.graph_adapter import NotesAdapter
        from cerebro.modules.notes.storage import (
            install_notes, preflight_install as preflight_notes, seed_skill as notes_skill,
        )
        from cerebro.modules.projects import MODULE_VERSION as PROJECTS_VERSION
        from cerebro.modules.projects.sdk import ProjectsAdapter
        from cerebro.modules.projects.storage import (
            install_projects, preflight_install as preflight_projects, seed_skill as projects_skill,
        )
        from cerebro.modules.shopping import MODULE_VERSION as SHOPPING_VERSION
        from cerebro.modules.shopping.graph_adapter import ShoppingAdapter
        from cerebro.modules.shopping.storage import (
            install_shopping, preflight_install as preflight_shopping, seed_skill as shopping_skill,
        )
        from cerebro.modules.tasks import MODULE_VERSION as TASKS_VERSION
        from cerebro.modules.tasks.graph_adapter import TasksAdapter
        from cerebro.modules.tasks.storage import (
            install_tasks, preflight_install as preflight_tasks, seed_skill as tasks_skill,
        )

        from cerebro.modules.assets import service as asset_records
        from cerebro.modules.bills import providers, recurring, service as bill_records
        from cerebro.modules.calendar.service import get_event
        from cerebro.modules.companies.service import get_company
        from cerebro.modules.contacts import get_contact
        from cerebro.modules.learning import areas, concepts, evidence, sessions
        from cerebro.modules.links.observations import get_observation
        from cerebro.modules.links.service import get_link
        from cerebro.modules.notes.queries import get_note
        from cerebro.modules.projects import records, revisions, service as project_records
        from cerebro.modules.shopping.queries import get_item, get_list
        from cerebro.modules.tasks.service import get_task

        package = Path(__file__).resolve().parent
        registrations = (
            ModuleRegistration(
                ModuleDeclaration("assets", "1.2.1", GRAPH_PROTOCOL_VERSION,
                                  ("asset",), REQUIRED_CAPABILITIES),
                package / "assets/service.py", package / "catalog/assets",
                install_assets, _assets_skill, AssetsAdapter(), preflight_install=preflight_assets,
                readers={"asset": asset_records.get_asset, "asset_type": asset_records.get_type},
            ),
            ModuleRegistration(
                ModuleDeclaration("bills", "1.6.0", None, (), ()),
                package / "bills/service.py", package / "catalog/bills",
                install_bills, bills_skill, BillsRegistrationHooks(), preflight_install=preflight_bills,
                readers={"bill": bill_records.get_bill, "provider": providers.get_provider,
                         "recurring_template": recurring.get_template},
            ),
            ModuleRegistration(
                ModuleDeclaration("calendar", CALENDAR_VERSION, GRAPH_PROTOCOL_VERSION, ("event",), REQUIRED_CAPABILITIES),
                package / "calendar/service.py", package / "catalog/calendar",
                install_calendar, calendar_skill, CalendarAdapter(), preflight_install=preflight_calendar,
                readers={"event": get_event},
            ),
            ModuleRegistration(
                ModuleDeclaration("companies", "1.0.0", GRAPH_PROTOCOL_VERSION,
                                  ("company",), REQUIRED_CAPABILITIES),
                package / "companies/service.py", package / "catalog/companies",
                install_companies, companies_skill, CompaniesAdapter(), preflight_install=preflight_companies,
                readers={"company": get_company},
            ),
            ModuleRegistration(
                ModuleDeclaration("contacts", "1.0.0", GRAPH_PROTOCOL_VERSION,
                                  ("contact",), REQUIRED_CAPABILITIES),
                package / "contacts.py", package / "catalog/contacts",
                _install_contacts, _contacts_skill, ContactsAdapter(),
                readers={"contact": partial(get_contact, readonly=True)},
            ),
            ModuleRegistration(
                ModuleDeclaration("learning", "1.0.0", GRAPH_PROTOCOL_VERSION,
                                  ("concept",), REQUIRED_CAPABILITIES),
                package / "learning/service.py", package / "catalog/learning",
                _install_learning, _learning_skill, LearningAdapter(),
                preflight_install=_preflight_learning_install,
                readers={"concept": concepts.show_concept, "area": areas.show_area,
                         "session": sessions.show_session, "evidence": evidence.show_evidence},
            ),
            ModuleRegistration(
                ModuleDeclaration("links", "1.2.0", GRAPH_PROTOCOL_VERSION, ("link",), REQUIRED_CAPABILITIES),
                package / "links/service.py", package / "catalog/links",
                install_links, links_skill, LinksAdapter(), preflight_install=preflight_links,
                readers={"link": get_link, "observation": get_observation},
            ),
            ModuleRegistration(
                ModuleDeclaration("notes", NOTES_VERSION, GRAPH_PROTOCOL_VERSION, ("note",), REQUIRED_CAPABILITIES),
                package / "notes/service.py", package / "catalog/notes",
                install_notes, notes_skill, NotesAdapter(), preflight_install=preflight_notes,
                readers={"note": get_note},
            ),
            ModuleRegistration(
                ModuleDeclaration("projects", PROJECTS_VERSION, GRAPH_PROTOCOL_VERSION,
                                  ("project",), REQUIRED_CAPABILITIES),
                package / "projects/service.py", package / "catalog/projects",
                install_projects, projects_skill, ProjectsAdapter(), preflight_install=preflight_projects,
                readers={"project": project_records.get_project, "project_record": records.get_record,
                         "revision": revisions.get_revision},
            ),
            ModuleRegistration(
                ModuleDeclaration("shopping", SHOPPING_VERSION, GRAPH_PROTOCOL_VERSION,
                                  ("list", "item"), REQUIRED_CAPABILITIES),
                package / "shopping/service.py", package / "catalog/shopping",
                install_shopping, shopping_skill, ShoppingAdapter(), preflight_install=preflight_shopping,
                readers={"list": get_list, "item": get_item},
            ),
            ModuleRegistration(
                ModuleDeclaration("tasks", TASKS_VERSION, GRAPH_PROTOCOL_VERSION, ("task",), REQUIRED_CAPABILITIES),
                package / "tasks/service.py", package / "catalog/tasks",
                install_tasks, tasks_skill, TasksAdapter(), preflight_install=preflight_tasks,
                readers={"task": get_task},
            ),
        )
        for registration in registrations:
            register_module(registration)
        _BUILTINS_READY = True
    return registered_modules()
