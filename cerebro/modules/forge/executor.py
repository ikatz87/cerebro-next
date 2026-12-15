"""Host side of the Forge executor contract."""

from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, distribution
import json
import os
from pathlib import Path
import platform
import selectors
import signal
import subprocess
import sys
import tempfile
from time import monotonic
from typing import Protocol

from cerebro.module_sdk import ModuleError


MAX_MESSAGE = 12 * 1024 * 1024
MAX_SOURCE = 64 * 1024
PILLOW_VERSION = "13.0.0"
PILLOW_WHEEL = "42d63be3af4f9b951b199b0a9d23365d37ab14687e6d77b74940432c8515c4ca"


def packaged_hash(name):
    return sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()



class Executor(Protocol):
    """Expected behavior of a Forge script backend."""

    def definition(self) -> dict: ...
    def check(self, declaration: dict) -> None: ...
    def validate(self, declaration: dict, source: str) -> None: ...
    def probe(self, declaration: dict, source: str, values: dict) -> dict: ...
    def execute(self, declaration: dict, source: str, values: dict) -> dict: ...
    def inspect_image(self, encoded: str) -> dict: ...
    def interrupt(self, process: subprocess.Popen) -> None: ...


@dataclass(frozen=True)
class PythonExecutor:
    """Run CPython scripts in a separate, fail-closed Linux worker."""

    name: str = "python"
    version: str = "1"

    def definition(self):
        return {"name": self.name, "version": self.version,
                "dependencies": {"Pillow": {"version": PILLOW_VERSION, "wheel_sha256": PILLOW_WHEEL,
                                             "files_sha256": packaged_hash("pillow-files.json")}},
                "worker_sha256": packaged_hash("worker.py"), "host_sha256": packaged_hash("executor.py"),
                "font_sha256": packaged_hash("DejaVuSans.ttf"),
                "permissions": []}

    def check(self, declaration):
        if declaration != self.definition():
            raise ModuleError("The requested executor definition is unsupported.", "incompatible_executor")
        try:
            pillow = distribution("Pillow")
        except PackageNotFoundError:
            pillow = None
        libc, libc_version = platform.libc_ver()
        if (sys.platform != "linux" or platform.machine() != "x86_64"
                or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12)
                or libc != "glibc" or tuple(map(int, libc_version.split("."))) < (2, 34)
                or pillow is None or pillow.version != PILLOW_VERSION):
            raise ModuleError("Forge requires Linux x86_64, CPython 3.12 and Pillow 13.0.0.", "executor_unavailable")

        try:
            manifest = json.loads(Path(__file__).with_name("pillow-files.json").read_text())
            if any(sha256(pillow.locate_file(name).read_bytes()).hexdigest() != expected
                   for name, expected in manifest.items()):
                raise ValueError
        except (OSError, ValueError):
            raise ModuleError("The installed Pillow files differ from the verified wheel.", "executor_unavailable") from None

    def inspect_image(self, encoded):
        try:
            return self._invoke(self.definition(), "pass", "inspect-image", {"image": encoded})
        except ModuleError as exc:
            if exc.code == "script_failed":
                raise ModuleError("Invalid or unsupported image.", "invalid_image") from None
            raise

    def validate(self, declaration, source):
        self._invoke(declaration, source, "validate", {})

    def probe(self, declaration, source, values):
        return self._invoke(declaration, source, "probe", values)

    def execute(self, declaration, source, values):
        return self._invoke(declaration, source, "run", values)

    @staticmethod
    def interrupt(process):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def _collect(self, process):
        deadline = monotonic() + 4
        output = bytearray()
        try:
            with selectors.DefaultSelector() as ready:
                ready.register(process.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - monotonic()
                    if remaining <= 0 or not ready.select(remaining):
                        raise subprocess.TimeoutExpired(process.args, 4)
                    chunk = os.read(process.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    output.extend(chunk)
                    if len(output) >= MAX_MESSAGE:
                        raise ModuleError("Execution exceeded the output limit.", "execution_limit")
            status = process.wait(timeout=max(0, deadline - monotonic()))
            return status, output
        except BaseException as exc:
            self.interrupt(process)
            if isinstance(exc, subprocess.TimeoutExpired):
                raise ModuleError("Execution exceeded the time limit.", "execution_limit") from None
            raise

    def _invoke(self, declaration, source, mode, values):
        self.check(declaration)
        if not isinstance(source, str) or not 0 < len(source.encode("utf-8", errors="surrogatepass")) <= MAX_SOURCE:
            raise ModuleError("Script text exceeds the allowed size or is empty.", "invalid_script")
        request = json.dumps({"mode": mode, "source": source, "inputs": values},
                             allow_nan=False, ensure_ascii=True).encode()
        if len(request) > MAX_MESSAGE:
            raise ModuleError("Execution input exceeds the size limit.", "execution_limit")
        worker = Path(__file__).with_name("worker.py")
        with tempfile.TemporaryDirectory(prefix="cerebro-forge-") as directory:
            with tempfile.TemporaryFile(dir=directory) as stdin:
                stdin.write(request)
                stdin.seek(0)
                try:
                    with subprocess.Popen(
                        [sys.executable, "-I", "-B", str(worker)], stdin=stdin, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, cwd=directory, env={}, close_fds=True,
                        start_new_session=True,
                    ) as process:
                        status, output = self._collect(process)
                except OSError:
                    raise ModuleError("Forge could not communicate with its isolated worker.", "executor_unavailable") from None
        if status == 70:
            raise ModuleError("Forge could not initialize its isolation policy.", "executor_unavailable")
        if status < 0 or status == 71:
            raise ModuleError("The worker was stopped or exceeded its limits.", "execution_limit")
        if status:
            raise ModuleError("The script failed during isolated execution.", "script_failed")
        try:
            result = json.loads(output, parse_constant=lambda value: int(value))
            if not isinstance(result, dict):
                raise ValueError
        except (ValueError, RecursionError):
            raise ModuleError("The worker returned an invalid result.", "invalid_script_result") from None
        return result


_DEFAULT: Executor = PythonExecutor()
_EXECUTORS = {"python": _DEFAULT}


def default_executor() -> Executor:
    return _DEFAULT


def executor_for(declaration) -> Executor:
    name = declaration.get("name") if isinstance(declaration, dict) else None
    executor = _EXECUTORS.get(name) if isinstance(name, str) else None
    if executor is None:
        raise ModuleError("The requested executor is unavailable.", "executor_unavailable")
    executor.check(declaration)
    return executor
