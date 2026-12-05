"""Measure REC-3 acknowledgment cost using disposable synthetic workspaces.

Run with ``python -m scripts.measure_mutation_protection --output REPORT``.
The comparator runs the same service implementation inside recovery_internal(),
matching REC-2's absence of automatic recovery hooks; it is not a second checkout.
No personal data, selected candidate, network or installation is accessed.
"""

import argparse
import asyncio
from contextlib import redirect_stderr, redirect_stdout
import io
import faulthandler
import json
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

from cerebro.core import modules, profiles
from cerebro.mutation import recovery_internal
from cerebro.modules.contacts_transfer import import_contacts
from cerebro.modules.notes import service as notes
from cerebro.recovery_storage import RecoveryStorage
from scripts.measure_recovery_snapshots import environment, populate, sizes


def _measure(action):
    started = time.perf_counter()
    value = action()
    return time.perf_counter() - started, value


def _summary(samples):
    return {"samples_seconds": samples, "median_seconds": statistics.median(samples),
            "maximum_seconds": max(samples)}


def _fixture(root, rows, content_bytes):
    with recovery_internal():
        populate(root, rows, content_bytes)
        modules.set_module_enabled(root, "notes", True)


def _catalog(root):
    identity = profiles.require_registration(root)["profile_id"]
    return RecoveryStorage().root / identity


def _published(root):
    directory = _catalog(root) / "generations"
    if not directory.exists():
        return {"generation_count": 0, "logical_bytes": 0, "allocated_bytes": 0}
    return {"generation_count": len(list(directory.iterdir())), **sizes(directory)}


def _create(root, title):
    return notes.create_note(root, title=title, content="Synthetic REC-3 measurement")


def measure_notes(base, rows, repetitions, sequential, content_bytes):
    root = base / "workspace"
    _fixture(root, rows, content_bytes)
    source_before = sizes(root)
    comparator = []
    for index in range(repetitions):
        with recovery_internal():
            seconds, _ = _measure(lambda: _create(root, f"Comparator {index}"))
        comparator.append(seconds)
    assert _published(root)["generation_count"] == 0
    cold_seconds, _ = _measure(lambda: _create(root, "First protected mutation"))
    cold_generations = _published(root)["generation_count"]
    assert cold_generations == 2, cold_generations  # Existing baseline + new state.
    protected = [_measure(lambda: _create(root, f"Protected {index}"))[0]
                 for index in range(repetitions)]
    before_sequence = _published(root)
    sequential_samples = [_measure(lambda: _create(root, f"Sequential {index}"))[0]
                          for index in range(sequential)]
    after = _published(root)
    assert after["generation_count"] == 2 + repetitions + sequential
    storage = RecoveryStorage()
    with storage.workspace(profiles.require_registration(root)["profile_id"]) as catalog:
        assert catalog.pending() is None
    return {"notes_rows": rows, "source_before": source_before, "source_after": sizes(root),
            "rec2_equivalent_create": _summary(comparator),
            "first_existing_workspace_mutation_seconds": cold_seconds,
            "first_mutation_generations": cold_generations,
            "protected_create": _summary(protected),
            "median_latency_multiplier": statistics.median(protected) / statistics.median(comparator),
            "sequential": {**_summary(sequential_samples), "operation_count": sequential,
                           "total_seconds": sum(sequential_samples),
                           "generation_delta": after["generation_count"] - before_sequence["generation_count"],
                           "generation_logical_bytes_delta": after["logical_bytes"] - before_sequence["logical_bytes"]},
            "published_after": after,
            "bytes_per_generation_mean": after["logical_bytes"] / after["generation_count"]}


def measure_import(base, count, repetitions):
    root = base / "workspace"
    _fixture(root, 100, 1024)
    source = base / "contacts.json"
    comparator = []
    protected = []
    deltas = []
    # A real first mutation supplies a baseline before timed bulk operations.
    _create(root, "Initialize protection")
    before = _published(root)
    for mode, samples in (("comparator", comparator), ("protected", protected)):
        for index in range(repetitions):
            source.write_text(json.dumps({"format_version": 1, "contacts": [
                {"name": f"Synthetic {mode} {index} {record}"} for record in range(count)
            ]}), encoding="utf-8")
            generations_before = _published(root)["generation_count"]
            if mode == "comparator":
                with recovery_internal():
                    seconds, result = _measure(lambda: import_contacts(root, source))
            else:
                seconds, result = _measure(lambda: import_contacts(root, source))
            samples.append(seconds)
            assert result["imported"] == count
            delta = _published(root)["generation_count"] - generations_before
            assert delta == (1 if mode == "protected" else 0), delta
            if mode == "protected":
                deltas.append(delta)
    after = _published(root)
    return {"records_per_import": count, "repetitions": repetitions,
            "rec2_equivalent_import": _summary(comparator), "protected_import": _summary(protected),
            "protected_generation_deltas": deltas,
            "generation_logical_bytes_delta": after["logical_bytes"] - before["logical_bytes"],
            "published_after": after,
            "comparator_caveat": "Both modes append unique records; protected imports run after comparator imports."}


def _client(role, root, barrier, label):
    """Independent process; import/initialize before the shared start barrier."""
    if role == "cli":
        from cerebro.next_cli import main

        def invoke():
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                try:
                    main(root, ["notes", "create", "--title", label, "--content", "Synthetic", "--json"])
                except SystemExit as exc:
                    code = exc.code
                else:
                    code = 0
            output = stdout.getvalue() if code == 0 else stderr.getvalue()
            return json.loads(output.strip().splitlines()[-1])
    elif role == "service":
        def invoke():
            try:
                _create(root, label)
                return {"status": "ok"}
            except (OSError, ValueError, profiles.ProfileError) as exc:
                return {"status": "error", "error": {"code": getattr(exc, "code", type(exc).__name__)}}
    else:
        from cerebro.integrations.mcp_server import create_server
        from mcp.types import CallToolRequestParams

        server = create_server(root, modules=("notes",), allow_write=True)

        async def call():
            response = await server.get_request_handler("tools/call").handler(
                None, CallToolRequestParams(name="cerebro_notes_create",
                                           arguments={"title": label, "content": "Synthetic"}))
            return response.structured_content

        def invoke():
            return asyncio.run(call())

    (barrier / (role + ".ready")).touch()
    deadline = time.monotonic() + 30
    while not (barrier / "go").exists():
        if time.monotonic() >= deadline:
            raise TimeoutError("Concurrent client barrier timed out.")
        time.sleep(0.005)
    faulthandler.dump_traceback_later(15, repeat=False)
    try:
        seconds, result = _measure(invoke)
    finally:
        faulthandler.cancel_dump_traceback_later()
    print(json.dumps({"role": role, "seconds": seconds, "status": result["status"],
                      "error_code": result.get("error", {}).get("code")}))


def measure_concurrent(base, repetitions, mode="cli-service"):
    root = base / "workspace"
    _fixture(root, 100, 1024)
    _create(root, "Initialize protection")
    samples = []
    roles = ("cli", "mcp" if mode == "cli-mcp" else "service")
    for index in range(repetitions):
        barrier = base / f"barrier-{index}"
        barrier.mkdir()
        before = _published(root)
        with sqlite3.connect(root / ".cerebro/notes/notes.sqlite3") as db:
            rows_before = db.execute("SELECT count(*) FROM notes").fetchone()[0]
        children = [subprocess.Popen(
            [sys.executable, "-m", "scripts.measure_mutation_protection", "--client", role,
             "--workspace", str(root), "--barrier", str(barrier), "--label", f"Concurrent {index} {role}"],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) for role in roles]
        try:
            deadline = time.monotonic() + 30
            while not all((barrier / (role + ".ready")).exists() for role in roles):
                if time.monotonic() >= deadline or any(child.poll() is not None for child in children):
                    raise RuntimeError("Concurrent clients did not reach the start barrier.")
                time.sleep(0.01)
            started = time.perf_counter()
            (barrier / "go").touch()
            results = []
            for child in children:
                try:
                    stdout, stderr = child.communicate(timeout=30)
                except subprocess.TimeoutExpired as exc:
                    child.kill()
                    stdout, stderr = child.communicate()
                    raise RuntimeError(f"Concurrent client timed out: {stderr}") from exc
                if child.returncode:
                    raise RuntimeError(f"Concurrent client failed: {stderr}")
                results.append(json.loads(stdout))
            wall = time.perf_counter() - started
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.communicate()
        successful = sum(result["status"] in ("success", "ok") for result in results)
        after = _published(root)
        with sqlite3.connect(root / ".cerebro/notes/notes.sqlite3") as db:
            added = db.execute("SELECT count(*) FROM notes").fetchone()[0] - rows_before
        assert successful == added == after["generation_count"] - before["generation_count"], results
        assert successful >= 1, results
        samples.append({"clients": results, "wall_seconds": wall, "successful_mutations": successful,
                        "generation_delta": after["generation_count"] - before["generation_count"]})
    return {"transport": ("Independent CLI dispatch and MCP tools/call handler processes; no stdio wire/startup timing"
                          if mode == "cli-mcp" else "Independent CLI dispatch and direct-service processes; no process startup timing"),
            "policy": "Simultaneous attempts; no automatic retry after fail-fast UUID contention", "samples": samples,
            "published_after": _published(root)}


def measure(args):
    report = {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
              "platform": platform.platform(), "repetitions": args.repetitions,
              "fixture": "All 12 modules initialized; Notes and Graph populated; 1024-byte note content by default",
              "comparator": "Same service code under recovery_internal(); REC-2-equivalent without automatic protection, not a separate historical checkout",
              "limitations": ["Local warm-cache observations; no VM, Pi, cache flush, power-loss or slow-disk measurements",
                              "Other tests may run concurrently; timings are observations, not an SLA",
                              "Workspace sizes grow Notes+Graph; other modules are initialized but empty except bulk Contacts",
                              "Storage counts logical/allocated bytes after operations, not instrumented peak staging"],
              "note_content_bytes": args.content_bytes, "notes": [], "imports": []}
    # Separate disposable case trees bound accumulation below roughly 4 GB with
    # defaults. Only this benchmark's own temporary trees are cleaned up.
    for rows in args.rows:
        with tempfile.TemporaryDirectory(prefix="cerebro-rec3-notes-", dir=args.temp_parent) as directory:
            base = Path(directory)
            with environment(base / "state"):
                case = measure_notes(base, rows, args.repetitions, args.sequential, args.content_bytes)
            report["notes"].append(case)
            print(json.dumps({"notes_rows": rows, "protected_median_seconds": case["protected_create"]["median_seconds"]}),
                  file=sys.stderr, flush=True)
    for count in args.import_rows:
        with tempfile.TemporaryDirectory(prefix="cerebro-rec3-import-", dir=args.temp_parent) as directory:
            base = Path(directory)
            with environment(base / "state"):
                case = measure_import(base, count, args.repetitions)
            report["imports"].append(case)
            print(json.dumps({"import_rows": count, "protected_median_seconds": case["protected_import"]["median_seconds"]}),
                  file=sys.stderr, flush=True)
    with tempfile.TemporaryDirectory(prefix="cerebro-rec3-concurrent-", dir=args.temp_parent) as directory:
        base = Path(directory)
        with environment(base / "state"):
            report["concurrent"] = measure_concurrent(base, args.repetitions, args.concurrent_mode)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, nargs="+", default=[100, 10000, 100000])
    parser.add_argument("--import-rows", type=int, nargs="+", default=[100, 1000])
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--sequential", type=int, default=10)
    parser.add_argument("--content-bytes", type=int, default=1024)
    parser.add_argument("--temp-parent", type=Path, default=Path(tempfile.gettempdir()))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--concurrent-mode", choices=("cli-service", "cli-mcp"), default="cli-service")
    parser.add_argument("--concurrency-only", action="store_true", help="Measure only independent concurrent clients.")
    parser.add_argument("--client", choices=("cli", "mcp", "service"), help=argparse.SUPPRESS)
    parser.add_argument("--workspace", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--barrier", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--label", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.client:
        _client(args.client, args.workspace, args.barrier, args.label)
        return
    if args.output is None or min([*args.rows, *args.import_rows, args.content_bytes, args.sequential]) < 1 or not 1 <= args.repetitions <= 5:
        parser.error("Supply --output, positive sizes/sequential count, and 1..5 repetitions.")
    if args.concurrency_only:
        with tempfile.TemporaryDirectory(prefix="cerebro-rec3-concurrent-", dir=args.temp_parent) as directory:
            base = Path(directory)
            with environment(base / "state"):
                report = {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                          "concurrent": measure_concurrent(base, args.repetitions, args.concurrent_mode)}
    else:
        report = measure(args)
    args.output.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
