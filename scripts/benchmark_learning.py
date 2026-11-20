"""Measure Learning on disposable workspaces with python -m scripts.benchmark_learning."""

import argparse
from datetime import datetime, timedelta, timezone
from functools import wraps
import json
import math
import os
from pathlib import Path
import platform
from random import Random
import sqlite3
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch
from uuid import UUID

from cerebro.core.modules import install_new_workspace_module
from cerebro.module_sdk import Graph
from cerebro.modules.graph_adapters import sync_workspace
from cerebro.modules.learning import concepts, evidence, progress, queries, sessions
from cerebro.modules.learning.storage import transaction


PROJECT = Path(__file__).resolve().parents[1]
GNU_TIME = Path("/usr/bin/time")
DATE = datetime(2026, 1, 1, tzinfo=timezone.utc)
STAMP = DATE.isoformat()
TOPICS = ("MQTT", "TCP", "HTTP", "SQLite", "Linux", "Python", "DNS", "TLS")


def seed(root, size):
    """Use the actual schemas, constraints and outbox triggers for bulk test data."""
    random = Random(6128)

    def uid():
        return UUID(int=random.getrandbits(128), version=4)

    ids = [str(uid()) for _ in range(size)]
    areas = [str(uid()) for _ in range(48)]
    session_ids = [str(uid()) for _ in range(size * 2)]
    evidence_ids = [str(uid()) for _ in range(size * 2)]
    dates = [(DATE + timedelta(minutes=i)).isoformat() for i in range(size * 2)]
    tombstone = dates[-1]

    def deleted(index, every):
        return tombstone if index and index % every == 0 else None

    def concept_rows():
        for i, ident in enumerate(ids):
            topic = TOPICS[i % len(TOPICS)]
            name = topic if i == 0 else f"{topic} topic {i}"
            description = ("Configure a broker and verify publish/subscribe behavior. " if i % 7 == 0
                           else "Review configuration, diagnose errors and document the observed result. ")
            yield (ident, uid().hex, name, name.lower(), f"topic-{i % 12}", description * 3,
                   STAMP, deleted(i, 31) or STAMP, deleted(i, 31), 1, "user")

    def progress_rows():
        for i, ident in enumerate(ids):
            if i % 3 == 2:
                continue
            statuses = ("not_started", "planned", "learning") if i % 2 == 0 else (
                "not_started", "planned", "learning", "practicing")
            events = [(str(uid()), ident, sequence, old, new, dates[sequence])
                      for sequence, (old, new) in enumerate(zip(statuses, statuses[1:]), start=1)]
            yield from events
            projections.append((ident, events[-1][4], events[-1][0], events[-1][5]))

    def memberships(records):
        for i, record in enumerate(records):
            yield record, ids[i % size], STAMP, deleted(i, 43)
            yield record, ids[0 if i % 25 == 0 and i % size else (i + 1) % size], STAMP, deleted(i, 47)

    projections = []
    with transaction(root, write=True) as (db, _):
        db.executemany(
            "INSERT INTO knowledge_areas VALUES (?, ?, ?, ?, '', ?, ?, NULL, 1)",
            ((ident, None if i < 8 else areas[i % 8], f"Area {i}", f"area {i}", STAMP, STAMP)
             for i, ident in enumerate(areas)),
        )
        db.executemany(
            "INSERT INTO concepts (id, entity_uid, name, name_key, namespace, description, created_at, updated_at, "
            "deleted_at, version, source_kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", concept_rows(),
        )
        db.executemany("INSERT INTO concept_areas VALUES (?, ?, ?, ?)", (
            (ident, areas[(i + 7 * membership) % len(areas)], STAMP, deleted(i + membership, 37))
            for i, ident in enumerate(ids) for membership in range(1 + i % 3)
        ))
        db.executemany(
            "INSERT INTO progress_events (id, concept_id, sequence, from_status, to_status, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?)", progress_rows(),
        )
        db.executemany("INSERT INTO concept_progress VALUES (?, ?, ?, ?)", projections)
        db.executemany(
            "INSERT INTO learning_sessions (id, title, activity_at, duration_minutes, created_at, updated_at, "
            "deleted_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ((ident, f"Practice session {i}", dates[i], 15 + i % 45, dates[i], deleted(i, 53) or dates[i],
              deleted(i, 53)) for i, ident in enumerate(session_ids)),
        )
        db.executemany("INSERT INTO session_concepts VALUES (?, ?, ?, ?)", memberships(session_ids))
        db.executemany(
            "INSERT INTO learning_evidence (id, title, evidence_type, result, occurred_at, session_id, created_at, "
            "updated_at, deleted_at) VALUES (?, ?, 'practical_task', 'Observed expected behavior', ?, ?, ?, ?, ?)",
            ((ident, f"Task result {i}", dates[i], session_ids[i] if i % 3 != 1 else None, dates[i],
              deleted(i, 59) or dates[i], deleted(i, 59)) for i, ident in enumerate(evidence_ids)),
        )
        db.executemany("INSERT INTO evidence_concepts VALUES (?, ?, ?, ?)", memberships(evidence_ids))
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("Benchmark data has orphan records")
    return ids[0], areas[0]


def measure_sql(method):
    @wraps(method)
    def timed(obj, *args, **kwargs):
        start = perf_counter_ns()
        try:
            return method(obj, *args, **kwargs)
        finally:
            obj.record(perf_counter_ns() - start)

    return timed


class TimedCursor(sqlite3.Cursor):
    execute = measure_sql(sqlite3.Cursor.execute)
    executemany = measure_sql(sqlite3.Cursor.executemany)
    fetchone = measure_sql(sqlite3.Cursor.fetchone)
    fetchall = measure_sql(sqlite3.Cursor.fetchall)
    __next__ = measure_sql(sqlite3.Cursor.__next__)

    @property
    def record(self):
        return self.connection.record


class TimedConnection(sqlite3.Connection):
    commit = measure_sql(sqlite3.Connection.commit)
    rollback = measure_sql(sqlite3.Connection.rollback)
    __exit__ = measure_sql(sqlite3.Connection.__exit__)

    def execute(self, statement, parameters=()):
        return self.cursor(TimedCursor).execute(statement, parameters)

    def executemany(self, statement, parameters):
        return self.cursor(TimedCursor).executemany(statement, parameters)


def elapsed(action, argument):
    start = perf_counter_ns()
    action(argument)
    return perf_counter_ns() - start


def sqlite_elapsed(action, argument):
    """Estimate time inside driver execute, fetch, row iteration and commit calls."""
    connect = sqlite3.connect
    total = 0

    def record(duration):
        nonlocal total
        total += duration

    def timed_connect(*args, **kwargs):
        connection = connect(*args, **kwargs, factory=TimedConnection)
        connection.record = record
        return connection

    with patch.object(sqlite3, "connect", timed_connect):
        action(argument)
    return total


def run_cli(prefix, cwd, args, memory_file=None):
    measure = [] if memory_file is None else [str(GNU_TIME), "-f", "%M", "-o", str(memory_file)]
    start = perf_counter_ns()
    result = subprocess.run(
        [*measure, *prefix, *args], cwd=cwd, capture_output=True, text=True, input="", timeout=120,
    )
    duration = perf_counter_ns() - start
    if result.returncode != 0:
        raise RuntimeError(f"Benchmark CLI failed for {args}: {result.stderr}")
    peak_rss = None if memory_file is None else int(memory_file.read_text().strip())
    return duration, peak_rss


def distribution(samples, divisor=1_000_000):
    ordered = sorted(samples)
    p95 = ordered[math.ceil(len(ordered) * 0.95) - 1]
    return {"median": round(median(ordered) / divisor, 3), "p95": round(p95 / divisor, 3)}


def run_dataset(root, size, samples, cli, cli_cwd):
    root.mkdir(mode=0o700)
    install_new_workspace_module(root, "learning")
    concept, area = seed(root, size)
    with transaction(root) as (db, _):
        counts = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in (
            "concepts", "knowledge_areas", "concept_areas", "progress_events", "concept_progress",
            "learning_sessions", "session_concepts", "learning_evidence", "evidence_concepts",
        )}
    initial_sync_ms = round(elapsed(lambda _: Graph(root).sync("learning"), None) / 1_000_000, 3)
    memory = (root / "cli-rss") if os.access(GNU_TIME, os.X_OK) else None
    learning = ("learning", "-d", str(root))
    graph = ("graph", "-d", str(root))
    operations = {
        "concept lookup": (lambda _: concepts.show_concept(root, concept), (*learning, "concepts", "show", concept)),
        "search": (lambda _: queries.search_concepts(root, "broker"), (*learning, "search", "broker")),
        "filtered search": (lambda _: queries.search_concepts(root, "broker", area=area, status="learning"),
                            (*learning, "search", "broker", "--area", area, "--status", "learning")),
        "unified context (high fanout)": (lambda _: queries.concept_context(root, concept), (*learning, "context", concept)),
        "progress lookup": (lambda _: progress.show_progress(root, concept), (*learning, "progress", "show", concept)),
        "progress history": (lambda _: progress.progress_history(root, concept), (*learning, "progress", "history", concept)),
        "session list": (lambda _: sessions.list_sessions(root), (*learning, "sessions", "list")),
        "evidence list": (lambda _: evidence.list_evidence(root), (*learning, "evidence", "list")),
        "graph sync (clean)": (lambda _: sync_workspace(root), (*graph, "sync")),
        "graph reconcile": (lambda _: Graph(root).reconcile(), (*graph, "reconcile")),
        "concept create": (lambda name: concepts.create_concept(root, name), (*learning, "concepts", "create")),
    }
    results = {}
    for name, (action, arguments) in operations.items():
        def arg(run):
            return f"Benchmark creation {run}" if name == "concept create" else None

        def cli_args(run):
            extra = (arg(run),) if name == "concept create" else ()
            return (*arguments, *extra)

        action(arg("domain warmup"))
        run_cli(cli, cli_cwd or root, cli_args("cli warmup"))
        domain = [elapsed(action, arg(f"domain {i}")) for i in range(samples)]
        sql = [sqlite_elapsed(action, arg(f"sql {i}")) for i in range(samples)]
        cli_results = [run_cli(cli, cli_cwd or root, cli_args(f"cli {i}"), memory) for i in range(samples)]
        results[name] = {"domain_ms": distribution(domain), "sqlite_driver_ms": distribution(sql),
                         "cli_ms": distribution([duration for duration, _ in cli_results])}
        if memory is not None:
            results[name]["cli_peak_rss_mib"] = distribution([rss for _, rss in cli_results], divisor=1024)
    return {"row_counts_before_measurement": counts, "initial_graph_sync_ms": initial_sync_ms, "operations": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1_000, 10_000, 50_000])
    parser.add_argument("--samples", type=int, default=11)
    parser.add_argument("--cli", type=Path, help="Absolute launcher for the same build. Defaults to the checkout CLI.")
    args = parser.parse_args()
    if min(args.sizes) < 2 or args.samples < 1:
        parser.error("Each size must be at least 2 and samples must be positive.")
    if args.cli is not None and (not args.cli.is_absolute() or not os.access(args.cli, os.X_OK)):
        parser.error("Pass an absolute executable CLI path.")
    cli = [str(args.cli)] if args.cli else [sys.executable, "-m", "cerebro"]
    cli_cwd = None if args.cli else PROJECT
    cpu_info = Path("/proc/cpuinfo").read_text().splitlines()
    cpu = next((line.split(":", 1)[1].strip() for line in cpu_info if line.startswith("model name")), platform.machine())
    with TemporaryDirectory(prefix="cerebro-learning-benchmark-") as temporary:
        root = Path(temporary)
        filesystem = subprocess.check_output(["df", "--output=fstype", str(root)], text=True).splitlines()[-1].strip()
        environment = {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                       "platform": platform.platform(), "cpu": cpu, "available_cpus": len(os.sched_getaffinity(0)),
                       "filesystem": filesystem, "samples": args.samples, "launcher": str(args.cli or "source checkout"),
                       "gnu_time": os.access(GNU_TIME, os.X_OK)}
        print(json.dumps({"environment": environment}), flush=True)
        baseline = [run_cli(cli, cli_cwd or root, ("--version",))[0] for _ in range(args.samples)]
        print(json.dumps({"version_cli_ms": distribution(baseline)}), flush=True)
        for index, size in enumerate(args.sizes):
            print(json.dumps(run_dataset(root / f"dataset-{index}", size, args.samples, cli, cli_cwd)), flush=True)


if __name__ == "__main__":
    main()
