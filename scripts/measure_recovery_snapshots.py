"""Measure explicit full generations using disposable, isolated workspaces.

Run with the project interpreter: python -m scripts.measure_recovery_snapshots.
No personal workspace, installation or candidate selector is accessed.
"""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from cerebro.core import modules, profiles
from cerebro.module_sdk import Graph
from cerebro.recovery_snapshots import snapshot
from cerebro.recovery_storage import RecoveryStorage


def sizes(path):
    logical = allocated = 0
    for file in path.rglob("*"):
        if file.is_file():
            info = file.stat()
            logical += info.st_size
            allocated += info.st_blocks * 512
    return {"logical_bytes": logical, "allocated_bytes": allocated}


@contextmanager
def environment(state):
    before = dict(os.environ)
    os.environ["XDG_STATE_HOME"] = str(state)
    os.environ.pop("HERMES_SKILLS_DIR", None)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(before)


def populate(root, count, content_bytes):
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    for name in modules._registrations():
        modules.install_module(root, name)
    content = "x" * content_bytes
    with sqlite3.connect(root / ".cerebro/notes/notes.sqlite3") as db:
        db.executemany(
            "INSERT INTO notes(id,title,content,tags,pinned,created_at,updated_at) VALUES(?,?,?,'[]',0,?,?)",
            ((str(uuid4()), f"Synthetic note {index}", content, "2026-12-04T00:00:00Z", "2026-12-04T00:00:00Z")
             for index in range(count)),
        )
    Graph(root).sync("notes")
    # Exercise retained disabled data in each measured workspace.
    modules.set_module_enabled(root, "notes", False)


def lock_measurements(root, storage, identity):
    empty_workspace = []
    empty_uuid = []
    for _ in range(100):
        start = time.perf_counter()
        with profiles._workspace_directory(root):
            pass
        empty_workspace.append(time.perf_counter() - start)
        start = time.perf_counter()
        with storage.workspace(identity):
            pass
        empty_uuid.append(time.perf_counter() - start)
    # Observe the existing timeout rather than modifying the policy for REC-2.
    child = """
import sys, time
from pathlib import Path
from cerebro.core.profiles import _workspace_directory, ProfileError
start = time.monotonic()
try:
    with _workspace_directory(Path(sys.argv[1])):
        raise RuntimeError('Unexpected lock acquisition')
except ProfileError as error:
    print(error.code, time.monotonic()-start)
"""
    with profiles._workspace_directory(root):
        result = subprocess.run([sys.executable, "-c", child, str(root)], text=True,
                                capture_output=True, check=True, timeout=15)
    code, seconds = result.stdout.strip().split()
    assert code == "workspace_busy", result
    return {"workspace_acquire_release_median_seconds": statistics.median(empty_workspace),
            "uuid_acquire_release_median_seconds": statistics.median(empty_uuid),
            "contended_workspace_timeout_seconds": float(seconds)}


def measure(rows, repetitions, content_bytes, destination):
    report = {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
              "platform": platform.platform(), "repetitions": repetitions,
              "fixture": "All 12 modules installed; synchronized Notes+Graph records; Notes disabled with retained data",
              "note_content_bytes": content_bytes, "cases": []}
    with tempfile.TemporaryDirectory(prefix="cerebro-rec2-benchmark-", dir=destination) as directory:
        base = Path(directory)
        with environment(base / "state"):
            for count in rows:
                root = base / f"workspace-{count}"
                populate(root, count, content_bytes)
                source = sizes(root)
                storage = RecoveryStorage()
                identity = storage.register(root)
                before = sizes(storage.root / identity)
                samples = [snapshot(root, storage=storage) for _ in range(repetitions)]
                generation_sizes = [sizes(Path(sample["path"])) for sample in samples]
                case = {"note_rows": count, "source": source, "catalog_before": before,
                        "samples": samples, "generations": generation_sizes,
                        "median_duration_seconds": statistics.median(s["duration_seconds"] for s in samples),
                        "median_workspace_lock_seconds": statistics.median(s["lock_seconds"] for s in samples),
                        "median_generation_bytes": statistics.median(s["logical_bytes"] for s in generation_sizes),
                        "generation_to_source_ratio": statistics.median(s["logical_bytes"] for s in generation_sizes) / source["logical_bytes"]}
                if count == rows[0]:
                    report["locks"] = lock_measurements(root, storage, identity)
                report["cases"].append(case)
                print(json.dumps({"note_rows": count, "duration": case["median_duration_seconds"],
                                  "bytes": case["median_generation_bytes"]}), file=sys.stderr, flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, nargs="+", default=[100, 10000, 100000])
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--content-bytes", type=int, default=1024)
    parser.add_argument("--temp-parent", type=Path, default=Path(tempfile.gettempdir()))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.rows) < 1 or not 1 <= args.repetitions <= 20 or args.content_bytes < 1:
        parser.error("Use positive rows/content bytes and 1–20 repetitions.")
    result = measure(args.rows, args.repetitions, args.content_bytes, args.temp_parent)
    args.output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
