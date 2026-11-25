"""Public AI-G contracts in disposable workspaces."""

from uuid import uuid4

from test_projects import cli as cli
from test_project_records import create


def get(cli, reference, record, *flags):
    module, kind, _ = reference.split(":")
    assert cli("entity", "get", reference, *flags)["data"] == {
        "module": module, "entity_type": kind, "reference": reference, "record": record,
    }


def test_owner_reads_and_canonical_references(cli, tmp_path):
    for module in ("contacts", "bills", "projects", "learning"):
        cli("modules", "install", module, "-y")
    contact = cli("contacts", "create", "--name", "Test Owner")["contact"]
    bill = cli("bills", "create", "--name", "Test bill")["data"]
    project = cli("projects", "create", "--name", "Test project")["data"]
    record = create(lambda *args: cli("projects", "records", *args), project["id"])
    area = cli("learning", "areas", "create", "Test area")["data"]
    for kind, owner in (
        ("contacts:contact", cli("contacts", "get", contact["id"])["contact"]),
        ("bills:bill", cli("bills", "get", bill["id"])["data"]),
        ("projects:project", project),
        ("projects:project_record", cli("projects", "records", "get", record["id"])["data"]),
        ("learning:area", cli("learning", "areas", "show", area["id"])["data"]),
    ):
        get(cli, f"{kind}:{owner['id']}", owner)

    canonical = f"projects:project:{project['id']}"
    alternate = canonical.replace("-", "")
    assert cli("entity", "get", alternate)["data"]["reference"] == canonical

    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    cli("-d", other, "modules", "install", "projects", "-y")
    cli("-d", other, "entity", "get", canonical, error="project_not_found")


def test_errors_and_lifecycle_without_graph(cli, tmp_path):
    for reference in ("contacts:contact:%FF", "contacts:contact:%00", "graph-node-uid"):
        cli("entity", "get", reference, error="invalid_entity_reference")
    cli("entity", "get", "unknown:thing:123", error="unknown_module")
    cli("entity", "get", "projects:unknown:123", error="entity_type_unsupported")
    cli("entity", "get", f"projects:project:{uuid4()}", error="workspace_not_registered")
    assert not list(tmp_path.iterdir())

    cli("modules", "install", "projects", "-y")
    project = cli("projects", "create", "--name", "Project")["data"]
    ref = f"projects:project:{project['id']}"
    record = create(lambda *args: cli("projects", "records", *args), project["id"])
    record_ref = f"projects:project_record:{record['id']}"

    cli("projects", "delete", project["id"], "-y")
    cli("entity", "get", ref, error="project_deleted")
    assert cli("entity", "get", ref, "--include-deleted")["data"]["record"]["deleted_at"]
    cli("entity", "get", record_ref, "--include-deleted", error="project_deleted")
    cli("projects", "restore", project["id"])

    graph = tmp_path / ".cerebro/graph.sqlite3"
    assert graph.is_file()
    hidden = graph.with_suffix(".hidden")
    graph.rename(hidden)
    assert cli("entity", "get", ref)["data"]["record"]["id"] == project["id"]
    assert not graph.exists()
    hidden.rename(graph)
    cli("modules", "uninstall", "projects", input="DELETE\n")
    cli("entity", "get", ref, error="module_not_installed")
