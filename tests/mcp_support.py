"""Disposable native operations for MCP transport tests; never production discovery."""

import json
import os
from uuid import UUID

from cerebro.application.operations import Operation, Parameter
from cerebro.module_sdk import ModuleError
from cerebro.native_tools import Effect, ToolGroup, ToolRegistry


def registry():
    catalog = ToolRegistry()
    catalog.register_group(ToolGroup("probe", "A disposable module."))
    catalog.register_group(ToolGroup("future", "An independently registered module."))

    def read(root):
        path = root / "probe.json"
        return json.loads(path.read_text()) if path.exists() else {"text": ""}

    def write(root, text):
        data = {"text": text}
        (root / "probe.json").write_text(json.dumps(data))
        return data

    def noisy(root):
        print("handler stdout", flush=True)
        os.write(1, b"handler fd stdout\n")
        return {"text": "Živeli 😀"}

    def uncertain(root):
        with (root / "writes.log").open("a") as stream:
            stream.write("committed\n")
        raise RuntimeError("Private exception details must not escape.")

    def pending(root):
        raise ModuleError("Private synchronization details.", "graph_sync_pending", details={
            "committed": True, "id": str(UUID("7418b6c9-83de-4f18-888a-55d4446911e7")),
        })

    catalog.register(Operation("probe_get", "Read disposable data.", "probe", Effect.READ, read))
    catalog.register(Operation("probe_set", "Write disposable data.", "probe", Effect.WRITE, write,
                               {"text": Parameter("string", "Text to retain.", min_length=1)}, ("text",)))
    catalog.register(Operation("probe_noisy", "Return Unicode with diagnostic output.", "probe", Effect.READ, noisy))
    catalog.register(Operation("probe_uncertain", "Model an uncertain write.", "probe", Effect.WRITE, uncertain))
    catalog.register(Operation("future_get", "Read a future module.", "future", Effect.READ, read))
    # Exercise the Engine's existing partial-commit translation without modifying it.
    catalog.register(Operation("probe_pending", "Model a pending Graph delivery.", "projects", Effect.WRITE, pending))
    return catalog
