"""Run the bundled Protocol v1 example with Cerebro's installed Python."""

import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.module_sdk import Graph, register_module


def main():
    fixture_path = Path(__file__).with_name("example_inventory.py")
    spec = importlib.util.spec_from_file_location("example_inventory", fixture_path)
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)
    with TemporaryDirectory(prefix="cerebro-protocol-vm-") as temporary:
        base = Path(temporary)
        root = base / "workspace"
        root.mkdir(mode=0o700)
        runner = CliRunner()
        args = ["modules", "install", example.KEY, "-d", str(root)]
        before = runner.invoke(app, [*args, "--yes"])
        assert before.exit_code == 1 and "unknown_module" in before.output, before.output
        register_module(example.registration(base / "catalog"))
        denied = runner.invoke(app, args, input="")
        assert denied.exit_code == 1 and "confirmation_required" in denied.output, denied.output
        assert not list(root.iterdir())
        installed = runner.invoke(app, [*args, "--yes"])
        assert installed.exit_code == 0, installed.output

        graph = Graph(root)
        local_id = "opaque/key:α"
        reference = f"{example.KEY}:item:{quote(local_id, safe='')}"
        other = f"{example.KEY}:item:peer"
        entity_uid = example.create(root, local_id)
        example.create(root, "peer")
        node_uid = graph.resolve(reference)["node_uid"]
        edge = graph.relate(reference, other, "RELATED_TO")
        assert len(graph.context(reference)["nodes"]) == 2
        example.update(root, local_id, deleted=True)
        assert graph.resolve(reference)["status"] == "soft_deleted"
        example.update(root, local_id, deleted=False)
        restored = graph.resolve(reference)
        assert (restored["node_uid"], restored["entity_uid"]) == (node_uid, entity_uid)
        assert graph.relations(node=reference)[0]["relationship_uid"] == edge["relationship_uid"]

        example.create(root, "pending", sync=False)
        before_repair = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        assert graph.repair()["actions"]
        assert before_repair == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        applied = graph.repair(apply=True)
        assert applied["applied"] and applied["backups"]
        assert graph.reconcile()["integrity"] == "ok"
        assert not graph.repair(apply=True)["applied"]
    print("PASS: example_inventory registration, install, graph lifecycle and repair")


if __name__ == "__main__":
    main()
