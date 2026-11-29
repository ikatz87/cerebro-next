"""Real Hermes CLI lifecycle checks. Runs only inside the offline lab container."""

import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess
import time


def command(*args, check=True):
    print("$ " + " ".join(args), flush=True)
    result = subprocess.run(args, text=True, input="", capture_output=True, timeout=240)
    print(result.stdout, end="", flush=True)
    if result.stderr:
        print(result.stderr, end="", flush=True)
    print(f"exit={result.returncode}", flush=True)
    if check:
        result.check_returncode()
    return result


def interactive_install(cli):
    """Exercise the exact public reinstall command through its real terminal menus."""
    print(f"$ {cli} tools install", flush=True)
    prompts = iter((
        (b"Select AI integration", b"\r"),
        (b"Select destination type", b"\r"),
        # cerebro_lab sorts before the default profile in this disposable home.
        (b"Select Hermes profile", b"\r"),
        (b"Select tool groups", b"\r"),
        (b"Allow Cerebro write operations?", b"n\n"),
    ))
    expected = next(prompts, None)
    pid, terminal = pty.fork()
    if pid == 0:
        os.execv(cli, [cli, "tools", "install"])
    output = bytearray()
    pending = bytearray()
    finished = False
    try:
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            if not select.select([terminal], [], [], 1)[0]:
                continue
            try:
                chunk = os.read(terminal, 65536)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
                break
            if not chunk:
                break
            output.extend(chunk)
            pending.extend(chunk)
            if expected and expected[0] in pending:
                os.write(terminal, expected[1])
                pending.clear()
                expected = next(prompts, None)
        else:
            raise TimeoutError("Interactive reinstall did not finish within 240 seconds.")
        _, status = os.waitpid(pid, 0)
        finished = True
        assert os.waitstatus_to_exitcode(status) == 0, "Interactive reinstall failed."
        assert expected is None, "Interactive reinstall skipped a required menu/prompt."
        assert b"Installation: installed" in output
    finally:
        print(output.decode(errors="replace"), flush=True)
        os.close(terminal)
        if not finished:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("probe", "reproduce", "lifecycle", "session"))
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    seed = Path("/opt/lab-seed/home")
    if seed.is_dir():
        # Podman 4.9 tmpfs copyup may already have populated these image seeds.
        if not Path("/lab/hermes").exists():
            shutil.copytree("/opt/lab-seed/hermes", "/lab/hermes", symlinks=True)
        if not Path.home().exists():
            shutil.copytree(seed, Path.home(), symlinks=True)
    Path.home().mkdir(mode=0o700, parents=True, exist_ok=True)
    assert os.getuid() == os.geteuid() == 1000, "Use an ordinary container user."
    status = Path("/proc/self/status").read_text()
    assert "CapEff:\t0000000000000000" in status and "NoNewPrivs:\t1" in status
    uid_map = Path("/proc/self/uid_map").read_text().strip()
    assert uid_map.splitlines()[0].split()[1] != "0", uid_map
    print("Rootless UID mapping: " + uid_map, flush=True)
    assert set(os.listdir("/sys/class/net")) == {"lo"}
    for path in ("/home/ilija", "/root/.ssh", "/run/podman/podman.sock", "/var/run/docker.sock"):
        assert not Path(path).exists(), path
    for key in os.environ:
        assert not any(part in key.upper() for part in ("API_KEY", "TOKEN", "SECRET", "PASSWORD", "SSH_AUTH")), key
    print("PASS: offline isolation, capabilities, no-new-privileges, host credential absence", flush=True)
    print("Hermes commit: " + Path("/opt/lab-seed/hermes-commit").read_text(), flush=True)
    command("python", "--version")
    command("hermes", "--version")
    if args.mode == "probe":
        command("hermes", "profile", "--help")
        command("hermes", "config", "--help")
        command("hermes", "config", "set", "--help")
        command("hermes", "config", "get", "--help")
        command("hermes", "plugins", "--help")
        command("hermes", "pm", "--help")
        return
    # Transparent subprocess tracing in this credential-free fixture only.
    # The actual CLI, arguments, environment, streams and exit status are retained.
    Path("/lab/bin").mkdir(mode=0o700)
    shim = Path("/lab/bin/hermes")
    shim.write_text('''#!/lab/hermes/.venv/bin/python
import subprocess
import sys
from pathlib import Path
result = subprocess.run(["/lab/hermes/.venv/bin/hermes", *sys.argv[1:]], text=True, capture_output=True)
with Path("/lab/hermes-cli-trace.log").open("a") as stream:
    stream.write(repr(sys.argv[1:]) + "\\n" + result.stdout + result.stderr + f"\\nexit={result.returncode}\\n")
sys.stdout.write(result.stdout)
sys.stderr.write(result.stderr)
sys.exit(result.returncode)
''')
    shim.chmod(0o700)
    os.environ["PATH"] = "/lab/bin:" + os.environ["PATH"]
    command("python", str(args.bundle / "next_install.py"), "install", "--bundle", str(args.bundle),
            "--sha256", args.sha256, "--prefix", "/lab/install")
    command("hermes", "profile", "create", "cerebro_lab")
    cli = "/lab/install/bin/cerebro-next"

    def hermes(*parts, check=True):
        return command("hermes", "-p", "cerebro_lab", *parts, check=check)

    def set_value(key, value):
        hermes("config", "set", key, value if isinstance(value, str) else json.dumps(value))

    def get_value(key):
        return json.loads(hermes("config", "get", key, "--json").stdout)

    sentinel = Path("/lab/install/workspace/lab-preservation.txt")
    sentinel.write_text("Disposable workspace data: preserve Unicode čćžšđ.\n")
    set_value("model.default", "cerebro-review:9b")
    target = Path.home() / ".hermes/profiles/cerebro_lab/plugins/cerebro-notes"
    if args.mode != "session":
        set_value("platform_toolsets.cli", ["file", "cerebro-notes", "terminal", "cerebro-companies", "cerebro-unrelated"])
        set_value("platform_toolsets.telegram", ["web", "cerebro-tasks"])
        set_value("known_plugin_toolsets.cli", ["a2a", "cerebro-tasks"])
        set_value("known_plugin_toolsets.telegram", ["web", "cerebro-calendar"])
        set_value("toolsets", ["cerebro-calendar", "cerebro-unrelated"])
        set_value("plugins.enabled", ["unrelated-plugin"])
        set_value("plugins.disabled", ["cerebro-notes", "cerebro-unrelated"])
        set_value("agent.disabled_toolsets", ["cerebro-calendar"])
        hermes("config", "get", "platform_toolsets.cli")
        hermes("config", "get", "plugins.disabled")
        keys = ["platform_toolsets", "known_plugin_toolsets", "toolsets", "plugins.enabled", "plugins.disabled",
                "agent.disabled_toolsets", "model.default"]
        before = {key: get_value(key) for key in keys}
        result = command(cli, "tools", "uninstall", "--profile", "cerebro_lab", "--json", check=False)
        if args.mode == "reproduce":
            assert result.returncode != 0 and "hermes_runtime_configuration" in result.stdout + result.stderr
            assert "could not update platform_toolsets" in result.stdout + result.stderr
            assert before == {key: get_value(key) for key in keys}
            assert not (Path.home() / ".hermes/profiles/cerebro_lab/plugins/cerebro-notes").exists()
            rejected = hermes("config", "set", "platform_toolsets", '{"cli":["file","terminal"]}', check=False)
            assert rejected.returncode != 0
            set_value("platform_toolsets.cli", ["file", "terminal", "cerebro-unrelated"])
            set_value("plugins.disabled", ["cerebro-unrelated"])
            assert get_value("model.default") == "cerebro-review:9b"
            assert get_value("platform_toolsets.cli") == ["file", "terminal", "cerebro-unrelated"]
            print("PASS: original absent-plugin defect reproduced; whole-section write rejected; leaf list writes accepted", flush=True)
            return
        result.check_returncode()
        cleanup = json.loads(result.stdout)
        assert cleanup["installation"] == "absent" and cleanup["configuration_cleanup"] == "verified"
        assert cleanup["configuration_changed"] is True
        expected = {
            "platform_toolsets": {"cli": ["file", "terminal", "cerebro-unrelated"], "telegram": ["web"]},
            "known_plugin_toolsets": {"cli": ["a2a"], "telegram": ["web"]},
            "toolsets": ["cerebro-unrelated"], "plugins.enabled": ["unrelated-plugin"],
            "plugins.disabled": ["cerebro-unrelated"], "agent.disabled_toolsets": [],
            "model.default": "cerebro-review:9b",
        }
        assert {key: get_value(key) for key in keys} == expected
        assert sentinel.read_text() == "Disposable workspace data: preserve Unicode čćžšđ.\n"
        assert not target.exists()
        repeated = command(cli, "tools", "uninstall", "--profile", "cerebro_lab", "--json")
        assert json.loads(repeated.stdout)["configuration_changed"] is False
        print("PASS: absent-plugin cleanup, exact ownership, all six config surfaces, preservation, repeat", flush=True)

    # Preservation fixtures are deliberately removed via official CLI before
    # normal testing. Explicitly disable every built-in configurable category.
    for key in ("platform_toolsets.cli", "platform_toolsets.telegram", "known_plugin_toolsets.cli",
                "known_plugin_toolsets.telegram", "toolsets", "plugins.enabled", "plugins.disabled"):
        set_value(key, [])
    minimal = command("python", "/fixtures/inventory.py", "--minimal-keys")
    builtin_keys = json.loads(minimal.stdout.splitlines()[-1])
    set_value("agent.disabled_toolsets", builtin_keys)
    set_value("known_builtin_toolsets.cli", builtin_keys)
    set_value("tools.tool_search.enabled", "off")
    assert get_value("model.default") == "cerebro-review:9b"
    set_value("platform_toolsets.telegram", ["cerebro-unrelated"])
    set_value("plugins.disabled", ["unrelated-plugin"])
    preserved = {key: get_value(key) for key in ("model.default", "platform_toolsets.telegram", "plugins.disabled", "known_plugin_toolsets")}

    def tools(action, *extra):
        result = command(cli, "tools", action, "--profile", "cerebro_lab", *extra, "--json", check=False)
        if result.returncode:
            print(Path("/lab/hermes-cli-trace.log").read_text(), flush=True)
        result.check_returncode()
        return json.loads(result.stdout)

    installed = tools("install", "--groups", "all", "--read-only", "--yes")
    assert installed["runtime_ready"] is True
    catalog = json.loads(command(cli, "tools", "list", "--json").stdout)
    expected_groups = {group["name"] for group in catalog["integrations"][0]["groups"]}
    assert set(installed["binding"]["groups"]) == expected_groups
    assert installed["binding"]["allowed_effects"] == ["read"]
    assert target.is_dir()
    doctor = tools("doctor")
    assert doctor["runtime_ready"] is True
    print(f"PASS: clean install, automatic activation, {len(expected_groups)} registry groups and Plugin Doctor", flush=True)
    # The image suppresses bytecode globally. Normal VM imports leave cache
    # files behind; exercise that lifecycle without changing the lab image.
    os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
    command("python", "/fixtures/inventory.py")
    cache = target / "__pycache__"
    assert cache.is_dir() and any(cache.iterdir()), "Real plugin import must leave bytecode."
    retained = {path: path.read_bytes() for path in cache.iterdir() if path.is_file()}
    updated = tools("update")
    assert updated["installation"] == "unchanged"
    assert updated["runtime_ready"] is True and updated["binding"]["allowed_effects"] == ["read"]
    assert get_value("known_plugin_toolsets.cli") == []
    print("PASS: normal CLI resolution, registry-derived Cerebro-only tools and update", flush=True)

    def workspace_state():
        return {str(path.relative_to(sentinel.parent)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sentinel.parent.rglob("*") if path.is_file()}

    data_before = workspace_state()
    uninstalled = tools("uninstall")
    assert uninstalled["configuration_cleanup"] == "verified"
    assert target.is_dir() and not (target / "binding.json").exists()
    assert all(path.read_bytes() == data for path, data in retained.items())
    assert workspace_state() == data_before
    command("python", "/fixtures/inventory.py", "--empty")
    interactive_install(cli)
    reinstalled = tools("doctor")
    assert reinstalled["runtime_ready"] is True
    assert set(reinstalled["binding"]["groups"]) == expected_groups
    assert reinstalled["binding"]["allowed_effects"] == ["read"]
    command("python", "/fixtures/inventory.py")
    assert workspace_state() == data_before
    assert get_value("model.default") == "cerebro-review:9b"
    # Hermes activation adds its primary Cerebro toolset to configured platform
    # lists. Compare the original complete lists after removing the integration,
    # rather than expecting an installed plugin to have no related selections.
    assert tools("uninstall")["configuration_cleanup"] == "verified"
    assert workspace_state() == data_before
    assert {key: get_value(key) for key in preserved} == preserved
    print("PASS: complete uninstall, clean reinstall, final cleanup and exact configuration/workspace preservation", flush=True)
    print("NOT TESTED: conversational LLM/VM acceptance; no inference is authorized", flush=True)


if __name__ == "__main__":
    main()
