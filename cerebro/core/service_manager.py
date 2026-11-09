"""Bounded, shell-free access to the system Cerebro unit."""

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Callable


@dataclass
class ServiceStatus:
    """Structured service status; uptime retains the activation timestamp."""

    state: str
    pid: int | None = None
    uptime: str | None = None
    main_status: str | None = None
    raw_output: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ServiceManager:
    """Manage one system service without interpreting shell commands."""

    def __init__(self, service_name: str = "cerebro", runner: Callable | None = None):
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", service_name):
            raise ValueError("Invalid service name")
        self.service_name = service_name.removesuffix(".service")
        self.unit = f"{self.service_name}.service"
        self.runner = runner or subprocess.run

    def _run_command(self, command: list[str]) -> subprocess.CompletedProcess:
        try:
            return self.runner(command, capture_output=True, text=True, check=False, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            return subprocess.CompletedProcess(command, 1, "", str(exc))

    def _systemctl(self, *args: str, privileged: bool = False) -> subprocess.CompletedProcess:
        command = ["/usr/bin/systemctl", *args]
        if privileged and os.geteuid() != 0:
            command = ["/usr/bin/sudo", "--", *command]
        return self._run_command(command)

    @staticmethod
    def _result(result: subprocess.CompletedProcess, message: str) -> dict[str, str]:
        if result.returncode:
            return {"status": "error", "message": result.stderr.strip() or f"Command failed ({result.returncode})"}
        return {"status": "success", "message": message}

    def _action(self, action: str) -> dict[str, str]:
        return self._result(self._systemctl(action, self.unit, privileged=True), f"Service '{self.unit}': {action} succeeded.")

    def start(self) -> dict[str, str]:
        return self._action("start")

    def stop(self) -> dict[str, str]:
        return self._action("stop")

    def enable(self) -> dict[str, str]:
        return self._action("enable")

    def disable(self) -> dict[str, str]:
        return self._action("disable")

    def properties(self, *names: str) -> tuple[dict[str, str], str | None]:
        result = self._systemctl("show", self.unit, *[f"--property={name}" for name in names])
        if result.returncode:
            return {}, result.stderr.strip() or "Could not query systemd"
        return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line), None

    def get_status(self) -> ServiceStatus:
        data, error = self.properties("ActiveState", "MainPID", "ActiveEnterTimestamp", "ExecMainStatus")
        if error:
            return ServiceStatus("unknown", raw_output=error)
        pid = data.get("MainPID", "0")
        return ServiceStatus(
            state=data.get("ActiveState", "unknown"),
            pid=int(pid) if pid.isdecimal() and int(pid) > 0 else None,
            uptime=data.get("ActiveEnterTimestamp") or None,
            main_status=data.get("ExecMainStatus") or None,
            raw_output="\n".join(f"{key}={value}" for key, value in data.items()),
        )

    def stop_for_removal(self) -> dict[str, str]:
        """Stop safely; an unavailable/ambiguous unit never counts as success."""
        data, error = self.properties("LoadState", "ActiveState")
        if error:
            return {"status": "error", "message": error}
        if data.get("LoadState") == "not-found" and data.get("ActiveState") == "inactive":
            return {"status": "success", "message": "Service is already absent."}
        if data.get("LoadState") != "loaded":
            return {"status": "error", "message": f"Refusing removal of unit with LoadState={data.get('LoadState', 'unknown')}"}
        for action in (self.stop, self.disable):
            result = action()
            if result["status"] != "success":
                return result
        return {"status": "success", "message": "Service stopped and disabled."}

    def reload(self) -> dict[str, str]:
        return self._result(self._systemctl("daemon-reload", privileged=True), "systemd reloaded.")

    def remove_service_file(self) -> dict[str, str]:
        """Compatibility API; lifecycle CLI performs additional path validation."""
        if os.geteuid() != 0:
            return {"status": "error", "message": "Run uninstall with sudo to remove the service file."}
        result = self.stop_for_removal()
        if result["status"] != "success":
            return result
        try:
            Path(f"/etc/systemd/system/{self.unit}").unlink(missing_ok=True)
        except OSError as exc:
            return {"status": "error", "message": str(exc)}
        return self.reload()
