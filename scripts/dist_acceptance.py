"""Independent disposable DIST-1 lifecycle acceptance using two sealed offline releases."""

import argparse
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dist_install as dist  # noqa: E402


def invoke(arguments, *, expect=0, environment=None):
    result = subprocess.run([str(value) for value in arguments], env=environment,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    print(result.stdout, end="", flush=True)
    print(result.stderr, end="", file=sys.stderr, flush=True)
    if result.returncode != expect:
        raise RuntimeError(f"Unexpected command exit {result.returncode}: {arguments[0]}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bundle", "upgrade-bundle"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("sha256", "upgrade-sha256"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    one = dist.base.verify_bundle(args.bundle.resolve(), args.sha256)
    two = dist.base.verify_bundle(args.upgrade_bundle.resolve(), args.upgrade_sha256)
    if one["format"] != 4 or two["format"] != 4 or one["candidate"] == two["candidate"]:
        raise RuntimeError("Use two distinct format-4 source candidates for lifecycle acceptance.")
    with tempfile.TemporaryDirectory(prefix="cerebro-dist1-acceptance-") as temporary:
        root = Path(temporary)
        prefix = root / "installation"
        # Initial bootstrap may be Debian's Python 3.11. All later commands use private Python.
        dist.install(args.bundle.resolve(), args.sha256, prefix)
        manager = prefix / "bin/cerebro-next-manage"
        launcher = prefix / "bin/cerebro-next"
        environment = dist.runtimes.environment()
        environment["PATH"] = "/nonexistent"  # Prove installed launch/management never resolves system Python.
        sentinel = prefix / "workspace/acceptance-user-data"
        sentinel.write_text("preserve: čćž — DIST-1\n")
        invoke([launcher, "--version"], environment=environment)
        invoke([manager, "verify-runtimes"], environment=environment)
        status = json.loads(invoke([manager, "status"], environment=environment).stdout)["result"]
        if status["active"] != one["candidate"]:
            raise RuntimeError("Initial candidate was not activated.")
        python = prefix / "releases" / one["candidate"] / "venv/bin/python"
        probe = ("import sys,ssl,sqlite3,_cffi_backend,cryptography,pydantic_core,rpds,mcp; "
                 "from pathlib import Path; "
                 "assert sys.version_info[:2]==(3,12); "
                 "assert Path(sys.base_prefix).is_relative_to(Path(sys.argv[1])/'runtimes'); "
                 "assert sqlite3.connect(':memory:').execute('select 42').fetchone()==(42,); "
                 "assert ssl.create_default_context().verify_mode==ssl.CERT_REQUIRED; "
                 "print('PASS private runtime and native dependencies')")
        invoke([python, "-I", "-B", "-c", probe, prefix], environment=environment)
        # Incorrect hashes must fail without replacing the active release.
        invoke([manager, "install", "--bundle", args.upgrade_bundle.resolve(), "--sha256", "0" * 64],
               expect=1, environment=environment)
        if dist.status(prefix)["active"] != one["candidate"]:
            raise RuntimeError("Rejected upgrade changed activation.")
        invoke([manager, "install", "--bundle", args.upgrade_bundle.resolve(), "--sha256", args.upgrade_sha256],
               environment=environment)
        if dist.status(prefix)["active"] != two["candidate"]:
            raise RuntimeError("Upgrade was not activated.")
        invoke([launcher, "--version"], environment=environment)
        invoke([manager, "rollback", "--candidate", one["candidate"]], environment=environment)
        if dist.status(prefix)["active"] != one["candidate"]:
            raise RuntimeError("Rollback did not restore the original selection.")
        for release in (prefix / "releases").iterdir():
            runtime, data = dist.reference(prefix, release)
            dist.runtimes.verify(runtime, data, dist.base)
        # A fully journaled interrupted release can be recovered without changing active data.
        active_release = prefix / "releases" / one["candidate"]
        runtime, data = dist.reference(prefix, active_release)
        interrupted = prefix / "releases" / ("ng-" + "f" * 40)
        interrupted.mkdir(mode=0o700)
        dist.write(interrupted / dist.REFERENCE, data)
        dist.write(interrupted / dist.TRANSACTION, {"format": 1, "candidate": interrupted.name,
                                                   "runtime": runtime.name})
        (interrupted / "partial").write_text("disposable interrupted install")
        invoke([manager, "recover"], environment=environment)
        if interrupted.exists() or dist.status(prefix)["active"] != one["candidate"]:
            raise RuntimeError("Interrupted install recovery failed.")
        invoke([manager, "gc", "--apply"], environment=environment)
        if len(dist.status(prefix)["installed"]) != 2:
            raise RuntimeError("Garbage collection removed a rollback release.")
        invoke([manager, "remove-release", "--candidate", two["candidate"]], environment=environment)
        invoke([manager, "gc", "--apply"], environment=environment)
        invoke([manager, "uninstall"], environment=environment)
        after = json.loads(invoke([manager, "status"], environment=environment).stdout)["result"]
        if after["active"] is not None or after["installed"] or sentinel.read_text() != "preserve: čćž — DIST-1\n":
            raise RuntimeError("Uninstallation did not preserve workspace data or remove app releases.")
        invoke([launcher, "--version"], expect=1, environment=environment)
        # The retained controller can reinstall offline without any system Python.
        invoke([manager, "install", "--bundle", args.bundle.resolve(), "--sha256", args.sha256], environment=environment)
        invoke([launcher, "--version"], environment=environment)
        invoke([manager, "uninstall"], environment=environment)
        if sentinel.read_text() != "preserve: čćž — DIST-1\n":
            raise RuntimeError("Reinstallation changed user workspace data.")
    if os.path.lexists(root):
        raise RuntimeError("Disposable acceptance directory remains.")
    print(json.dumps({"status": "OVERALL PASS", "scope": "DIST-1", "architecture": platform.machine(),
                      "bootstrap_python": sys.version.split()[0], "system_python_removed_from_path": True,
                      "workspace_preserved": True, "cleanup": "PASS"}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
