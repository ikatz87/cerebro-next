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


def _preflight_contacts_install(root):
    from cerebro.core.profiles import ProfileError, contacts_database
    from cerebro.workspace_recovery import _check_contacts

    try:
        with contacts_database(root, readonly=True) as (db, canonical, _):
            _check_contacts(db, canonical)
    except ProfileError as exc:
        if exc.code != "module_not_installed":
            raise
    return True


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
        from cerebro.modules.places import service as place_records, storage as place_storage
        from cerebro.modules.places.graph_adapter import PlacesAdapter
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
        from cerebro.modules.timeline.graph_adapter import TimelineAdapter
        from cerebro.modules.timeline.storage import install_timeline, preflight_install as preflight_timeline, seed_skill as timeline_skill
        from cerebro.modules.timeline import service as timeline_records, queries as timeline_queries

        from cerebro.modules.assets import service as asset_records
        from cerebro.modules.assets.groups import get_group_by_id
        from cerebro.modules.bills import providers, recurring, service as bill_records
        from cerebro.modules.calendar.service import get_event, list_events
        from cerebro.modules.companies.service import get_company, list_companies
        from cerebro.modules.contacts import find_contacts, get_contact
        from cerebro.modules.learning import areas, concepts, evidence, queries as learning_queries, sessions
        from cerebro.modules.links.observations import get_observation
        from cerebro.modules.links.service import get_link, list_links
        from cerebro.modules.notes.queries import get_note, list_notes
        from cerebro.modules.projects import records, revisions, service as project_records
        from cerebro.modules.shopping import queries as shopping_queries
        from cerebro.modules.tasks.service import get_task, list_tasks

        from cerebro.modules.search import SEARCH_PREVIEW_LENGTH, name_search, search_provider

        package = Path(__file__).resolve().parent
        registrations = (
            ModuleRegistration(
                ModuleDeclaration("places", "1.0.0", GRAPH_PROTOCOL_VERSION, ("place",), REQUIRED_CAPABILITIES),
                package / "places/service.py", package / "catalog/places",
                place_storage.install_places, place_storage.seed_skill, PlacesAdapter(),
                preflight_install=place_storage.preflight_install, readers={"place": place_records.get_place},
                searchers={"place": search_provider(place_records.list_places, title="name", preview=("address", "city"))},
            ),
            ModuleRegistration(
                ModuleDeclaration("timeline", "0.1.0", GRAPH_PROTOCOL_VERSION,
                                  ("timeline", "branch", "event"), REQUIRED_CAPABILITIES),
                package / "timeline/service.py", package / "catalog/timeline",
                install_timeline, timeline_skill, TimelineAdapter(), preflight_install=preflight_timeline,
                readers={kind: partial(timeline_records.get_entity, kind=kind)
                         for kind in ("timeline", "branch", "event")},
                searchers={kind: (lambda root, query, limit, kind=kind: [
                                 {**item, "preview": item["path"]} for item in
                                 timeline_queries.list_entities(root, kind=kind, query=query, limit=limit)["items"]])
                           for kind in ("timeline", "branch", "event")},
            ),
            ModuleRegistration(
                ModuleDeclaration("assets", "1.3.0", GRAPH_PROTOCOL_VERSION,
                                  ("asset", "group"), REQUIRED_CAPABILITIES),
                package / "assets/service.py", package / "catalog/assets",
                install_assets, _assets_skill, AssetsAdapter(), preflight_install=preflight_assets,
                readers={"asset": asset_records.get_asset, "group": get_group_by_id, "asset_type": asset_records.get_type},
                searchers={"asset": search_provider(asset_records.list_assets, title="name",
                                                    preview=("description", "model", "type_name"), view="full")},
            ),
            ModuleRegistration(
                ModuleDeclaration("bills", "1.6.0", None, (), ()),
                package / "bills/service.py", package / "catalog/bills",
                install_bills, bills_skill, BillsRegistrationHooks(), preflight_install=preflight_bills,
                readers={"bill": bill_records.get_bill, "provider": providers.get_provider,
                         "recurring_template": recurring.get_template},
                searchers={"bill": name_search(bill_records.list_bills, preview=("notes", "due_date"))},
            ),
            ModuleRegistration(
                ModuleDeclaration("calendar", CALENDAR_VERSION, GRAPH_PROTOCOL_VERSION, ("event",), REQUIRED_CAPABILITIES),
                package / "calendar/service.py", package / "catalog/calendar",
                install_calendar, calendar_skill, CalendarAdapter(), preflight_install=preflight_calendar,
                readers={"event": get_event},
                searchers={"event": search_provider(list_events, preview=("description_preview", "location"), kind="find")},
            ),
            ModuleRegistration(
                ModuleDeclaration("companies", "1.0.0", GRAPH_PROTOCOL_VERSION,
                                  ("company",), REQUIRED_CAPABILITIES),
                package / "companies/service.py", package / "catalog/companies",
                install_companies, companies_skill, CompaniesAdapter(), preflight_install=preflight_companies,
                readers={"company": get_company},
                searchers={"company": name_search(list_companies, preview=("organization_type", "website"))},
            ),
            ModuleRegistration(
                ModuleDeclaration("contacts", "1.0.0", GRAPH_PROTOCOL_VERSION,
                                  ("contact",), REQUIRED_CAPABILITIES),
                package / "contacts.py", package / "catalog/contacts",
                _install_contacts, _contacts_skill, ContactsAdapter(), preflight_install=_preflight_contacts_install,
                readers={"contact": partial(get_contact, readonly=True)},
                searchers={"contact": search_provider(find_contacts, title=("name", "surname"), preview=("company", "city"),
                                                     readonly=True)},
            ),
            ModuleRegistration(
                ModuleDeclaration("learning", "1.0.0", GRAPH_PROTOCOL_VERSION,
                                  ("concept",), REQUIRED_CAPABILITIES),
                package / "learning/service.py", package / "catalog/learning",
                _install_learning, _learning_skill, LearningAdapter(),
                preflight_install=_preflight_learning_install,
                readers={"concept": concepts.show_concept, "area": areas.show_area,
                         "session": sessions.show_session, "evidence": evidence.show_evidence},
                searchers={"concept": search_provider(learning_queries.search_concepts, title="name",
                                                     preview="description_preview")},
            ),
            ModuleRegistration(
                ModuleDeclaration("links", "1.2.0", GRAPH_PROTOCOL_VERSION, ("link",), REQUIRED_CAPABILITIES),
                package / "links/service.py", package / "catalog/links",
                install_links, links_skill, LinksAdapter(), preflight_install=preflight_links,
                readers={"link": get_link, "observation": get_observation},
                searchers={"link": search_provider(list_links, preview=("description", "url"), query_parameter="title")},
            ),
            ModuleRegistration(
                ModuleDeclaration("notes", NOTES_VERSION, GRAPH_PROTOCOL_VERSION, ("note",), REQUIRED_CAPABILITIES),
                package / "notes/service.py", package / "catalog/notes",
                install_notes, notes_skill, NotesAdapter(), preflight_install=preflight_notes,
                readers={"note": get_note},
                searchers={"note": search_provider(list_notes, preview="content_preview", view="standard",
                                                   preview_length=SEARCH_PREVIEW_LENGTH)},
            ),
            ModuleRegistration(
                ModuleDeclaration("projects", PROJECTS_VERSION, GRAPH_PROTOCOL_VERSION,
                                  ("project",), REQUIRED_CAPABILITIES),
                package / "projects/service.py", package / "catalog/projects",
                install_projects, projects_skill, ProjectsAdapter(), preflight_install=preflight_projects,
                readers={"project": project_records.get_project, "project_record": records.get_record,
                         "revision": revisions.get_revision},
                searchers={"project": name_search(project_records.list_projects, preview=("description", "goal")),
                           "project_record": search_provider(records.search_records, preview="content_preview")},
            ),
            ModuleRegistration(
                ModuleDeclaration("shopping", SHOPPING_VERSION, GRAPH_PROTOCOL_VERSION,
                                  ("list", "item"), REQUIRED_CAPABILITIES),
                package / "shopping/service.py", package / "catalog/shopping",
                install_shopping, shopping_skill, ShoppingAdapter(), preflight_install=preflight_shopping,
                readers={"list": shopping_queries.get_list, "item": shopping_queries.get_item},
                searchers={"item": search_provider(shopping_queries.items, title="name", preview=("note", "brand"),
                                                  mode="find", status="all", view="standard"),
                           "list": search_provider(shopping_queries.lists, title="name", preview="category",
                                                  view="standard")},
            ),
            ModuleRegistration(
                ModuleDeclaration("tasks", TASKS_VERSION, GRAPH_PROTOCOL_VERSION, ("task",), REQUIRED_CAPABILITIES),
                package / "tasks/service.py", package / "catalog/tasks",
                install_tasks, tasks_skill, TasksAdapter(), preflight_install=preflight_tasks,
                readers={"task": get_task},
                searchers={"task": search_provider(list_tasks, preview="description_preview", status="all")},
            ),
        )
        from cerebro.modules.forge import service as forge_service, storage as execution_storage
        from cerebro.modules.workflows import service as workflow_service
        for module, readers, searchers in (
            ("forge", {"tool": forge_service.read_tool}, {"tool": forge_service.search_tools}),
            ("workflows", {"workflow": workflow_service.read_workflow, "trigger": workflow_service.read_trigger},
             {kind: partial(workflow_service.search_records, kind=kind) for kind in ("workflow", "trigger")}),
        ):
            register_module(ModuleRegistration(
                ModuleDeclaration(module, "1.0.0", None, (), ()),
                package / module / "service.py", package / "catalog" / module,
                partial(execution_storage.install, module=module),
                partial(execution_storage.seed_skill, module=module),
                execution_storage.RecoveryHooks(module),
                preflight_install=partial(execution_storage.preflight, module=module),
                readers=readers, searchers=searchers,
            ))
        for registration in registrations:
            register_module(registration)
        _BUILTINS_READY = True
    return registered_modules()
