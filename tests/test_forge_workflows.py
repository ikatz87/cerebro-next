"""Source CLI acceptance with isolated fixtures and independent processes."""

import errno
import json
import os
from pathlib import Path
import pty
import sqlite3
import subprocess
import sys

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from cerebro.core import initialization, modules, profiles
from cerebro.integrations.mcp_bindings import _grants
from cerebro.recovery_snapshots import generations
from cerebro.recovery_validation import validate_snapshot


ANTHARAS = """def run(inputs):
    if "text" not in inputs:
        return {"meme": inputs["image"]}
    image = decode_image(inputs["image"]).convert("RGB")
    draw_text(image, (16, 16), inputs["text"])
    return {"meme": encode_image(image)}
"""
CLEAN = """def run(inputs):
    return {"text": " ".join(inputs["text"].split())}
"""
COUNT = """def run(inputs):
    return {"words": len(inputs["text"].split())}
"""


def port(kind, required=False):
    return {"type": kind, "required": required}


class CLI:
    """Invoke the application from its source checkout without an install."""

    def __init__(self, parent, *, initialize=True):
        parent.mkdir(mode=0o700, exist_ok=True)
        self.root = parent / "workspace"
        self.root.mkdir(mode=0o700)
        home = parent / "home"
        home.mkdir(mode=0o700)
        source = str(Path(__file__).resolve().parents[1])
        self.env = {**os.environ, "HOME": str(home), "PYTHONPATH": source,
                    "XDG_STATE_HOME": str(home / "state"), "XDG_DATA_HOME": str(home / "data")}
        self.env.pop("HERMES_SKILLS_DIR", None)
        self.argv = [sys.executable, "-m", "cerebro.core.main_router"]
        if initialize:
            assert self.call("init", "--yes")["workspace"]["initialization"]["ready"]

    def call(self, *args, request=None, error=None, tty=False):
        command = [*self.argv, *args]
        if request is not None:
            command.extend(("--request", json.dumps(request, ensure_ascii=False)))
        if tty:
            master, slave = pty.openpty()
            try:
                with subprocess.Popen(command, cwd=self.root, env=self.env, stdin=slave,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                    os.write(master, b"yes\n")
                    output, diagnostics = process.communicate(timeout=20)
                    status = process.returncode
            finally:
                os.close(master)
                os.close(slave)
        else:
            result = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, timeout=30)
            status, output, diagnostics = result.returncode, result.stdout, result.stderr
        if error:
            assert status == 1, (output, diagnostics)
            records = [json.loads(line) for line in (output or diagnostics).splitlines() if line.startswith(b"{")]
            code = records[-1].get("code") or records[-1]["data"]["error"]["code"]
            assert code == error, records
            return records[-1].get("data")
        assert status == 0, (output, diagnostics)
        record = json.loads(output)
        return record.get("data", record)

    def tool(self, name, source, inputs, outputs, **kwargs):
        return self.call("forge", "create", request={"name": name, "description": name, "source": source,
                                                     "inputs": inputs, "outputs": outputs, **kwargs})

    def approve(self, tool):
        request = {"target": tool["id"], "version": tool["version"], "fingerprint": tool["fingerprint"]}
        self.call("forge", "approve", request=request, error="confirmation_required")
        return self.call("forge", "approve", request=request, tty=True)

    def export(self, module, run, name, destination):
        stored = self.call(module, "execution", request={"run_id": run["id"]})
        reference = stored["result"][name]
        return self.call(module, "download", request={"reference": reference, "destination": str(destination)})


def test_meme_saved_flow_and_artifacts(tmp_path):
    cli = CLI(tmp_path)
    image = tmp_path / "source.png"
    Image.new("RGB", (220, 80), (32, 32, 32)).save(image)
    fields = {"image": port("Image"), "text": port("Text")}
    trigger = cli.call("workflows", "trigger-create", request={"name": "Meme Input", "fields": fields})
    tool = cli.tool("Antharas", ANTHARAS, {**fields, "image": port("Image", True)}, {"meme": port("Image", True)})
    cli.call("forge", "probe", request={"target": "Antharas", "inputs": {"image": str(image)},
                                         "expected": {"meme": str(image)}})
    expected = tmp_path / "expected.png"
    font_file = Path(__file__).resolve().parents[1] / "cerebro/modules/forge/DejaVuSans.ttf"
    with Image.open(image) as original:
        canvas = original.copy()
    ImageDraw.Draw(canvas).text((16, 16), "Ćao, svete!", font=ImageFont.truetype(font_file, 24), fill="white")
    canvas.save(expected)
    cli.call("forge", "probe", request={"target": "Antharas", "inputs": {"image": str(image), "text": "Ćao, svete!"},
                                         "expected": {"meme": str(expected)}})
    cli.call("forge", "run", request={"target": "Antharas", "inputs": {"image": str(image)}},
             error="approval_required")
    cli.approve(tool)
    options = {"name": "Meme", "trigger_target": trigger["id"],
               "steps": [{"target": "Antharas", "links": {"image": "image", "text": "text"}}]}
    first = cli.call("workflows", "save", request=options)
    cli.call("workflows", "save", request={**options, "name": "Reusable"})
    cli.call("workflows", "run", request={"target": first["id"], "inputs": {}}, error="missing_required_input")
    for index, text in enumerate(("Ćao, svete!", None, "Novi primer")):
        inputs = {"image": str(image)}
        if text is not None:
            inputs["text"] = text
        standalone = cli.call("forge", "run", request={"target": "Antharas", "inputs": inputs})
        module = "workflows"
        request = {"target": "Reusable" if index == 2 else "Meme", "inputs": inputs,
                   "request_key": f"meme-{index}"}
        workflow = cli.call(module, "run", request=request)
        assert cli.call(module, "run", request=request)["id"] == workflow["id"]
        cli.call(module, "run", request={**request, "inputs": {**inputs, "text": "Changed"}},
                 error="request_conflict")
        direct = tmp_path / f"standalone-{index}.png"
        linked = tmp_path / f"linked-{index}.png"
        cli.export("forge", standalone, "meme", direct)
        cli.export(module, workflow, "meme", linked)
        assert direct.read_bytes() == linked.read_bytes()
        with Image.open(linked) as result, Image.open(image) as original:
            assert result.size == original.size
            box = ImageChops.difference(result, original).getbbox()
            if text is None:
                assert box is None
            else:
                assert 16 <= box[0] < box[2] <= 200
                assert 16 <= box[1] < box[3] <= 55
        cli.call(module, "download", request={"reference": workflow["result"]["meme"],
                                                "destination": str(linked)}, error="invalid_destination")
    changed = cli.tool("Antharas", ANTHARAS + "\n# revised", tool["operations"][0]["inputs"],
                       tool["operations"][0]["outputs"], revise="Antharas")
    assert changed["version"] == 2
    cli.call("forge", "run", request={"target": "Antharas", "inputs": {"image": str(image)}},
             error="approval_required")
    old_flow = cli.call("workflows", "run", request={"target": "Meme", "inputs": {"image": str(image)}})
    assert old_flow["steps"][0]["tool"]["version"] == 1
    invalid_image = tmp_path / "not-an-image.png"
    invalid_image.write_bytes(b"no")
    cli.call("workflows", "run", request={"target": "Meme", "inputs": {"image": str(invalid_image)}},
             error="invalid_image")
    other = CLI(tmp_path / "other")
    other.call("workflows", "download", request={"reference": old_flow["result"]["meme"],
                                                  "destination": str(tmp_path / "forbidden.png")},
               error="invalid_artifact")
    cli.call("modules", "disable", "forge")
    cli.call("workflows", "run", request={"target": "Meme", "inputs": {"image": str(image)}},
             error="module_disabled")
    cli.call("modules", "enable", "forge")


def test_text_and_six_port_values(tmp_path):
    cli = CLI(tmp_path)
    cli.approve(cli.tool("Clean Text", CLEAN, {"text": port("Text", True)}, {"text": port("Text", True)}))
    cli.approve(cli.tool("Count Words", COUNT, {"text": port("Text", True)}, {"words": port("Number", True)}))
    cli.call("workflows", "trigger-create", request={"name": "Text Input", "fields": {"text": port("Text")}})
    plan = {"name": "Word Count", "trigger_target": "Text Input", "steps": [
        {"target": "Clean Text", "links": {"text": "text"}},
        {"target": "Count Words", "links": {"text": "text"}},
    ]}
    cli.call("workflows", "save", request=plan)
    for text, count in (("  Dobar   dan,   svete!  ", 3), ("Novi primer", 2)):
        run = cli.call("workflows", "run", request={"target": "Word Count", "inputs": {"text": text}})
        assert run["result"] == {"words": {"type": "Number", "value": count}}
        assert [step["status"] for step in run["steps"]] == ["success", "success"]
    cli.call("workflows", "save", request={**plan, "steps": [{**plan["steps"][0], "links": {"bad": "text"}}]},
             error="invalid_link")
    cli.call("workflows", "save", request={**plan, "steps": [*plan["steps"], plan["steps"][0]]}, error="invalid_link")
    file = tmp_path / "content.bin"
    file.write_bytes(b"\0example\xff")
    image = tmp_path / "input.png"
    Image.new("RGB", (8, 8)).save(image)
    fields = {kind.lower(): port(kind) for kind in ("Text", "Number", "Boolean", "File", "Image", "JSON")}
    fields["other_text"] = port("Text")
    cli.call("workflows", "trigger-create", request={"name": "All ports", "fields": fields})
    standalone = cli.call("workflows", "trigger-run", request={"target": "All ports", "inputs": {}})
    assert standalone["result"] == {}
    echo = cli.tool("Echo", "def run(inputs):\n    return inputs\n", fields, fields)
    cli.approve(echo)
    cli.call("workflows", "save", request={"name": "All types", "trigger_target": "All ports",
                                          "steps": [{"target": "Echo", "links": {name: name for name in fields}}]})
    request = {"target": "All types", "inputs": {"text": "", "number": 0, "boolean": False, "json": None,
                                                  "file": str(file), "image": str(image)}}
    run = cli.call("workflows", "run", request=request)
    for name in ("text", "number", "boolean", "json"):
        assert run["result"][name]["value"] == request["inputs"][name]
    assert "other_text" not in run["result"]
    exported = tmp_path / "content-download.bin"
    cli.export("workflows", run, "file", exported)
    assert exported.read_bytes() == file.read_bytes()
    assert cli.call("workflows", "run", request={"target": "All types", "inputs": {}})["result"] == {}
    cli.call("workflows", "run", request={"target": "All types", "inputs": {"number": False}},
             error="invalid_port_value")


def test_step_failure_tamper_and_ambiguous_names(tmp_path):
    cli = CLI(tmp_path)
    first = cli.tool("Failing Tool", "def run(inputs):\n    raise ValueError()\n", {}, {})
    last = cli.tool("Last Tool", "def run(inputs):\n    return {}\n", {}, {})
    cli.approve(first)
    cli.approve(last)
    cli.call("workflows", "trigger-create", request={"name": "Empty", "fields": {}})
    cli.call("workflows", "save", request={"name": "Fail early", "trigger_target": "Empty", "steps": [
        {"target": "Failing Tool", "links": {}}, {"target": "Last Tool", "links": {}},
    ]})
    failure = cli.call("workflows", "run", request={"target": "Fail early", "inputs": {}}, error="script_failed")
    assert failure["error"]["step"] == 1
    assert [step["status"] for step in failure["steps"]] == ["failed", "skipped"]
    cli.tool("failing tool", "def run(inputs):\n    return {}\n", {}, {})
    cli.call("forge", "show", request={"target": "Failing Tool"}, error="ambiguous_name")
    with sqlite3.connect(cli.root / ".cerebro/forge/forge.sqlite3") as db:
        body, = db.execute("SELECT body FROM definitions WHERE id=?", (first["id"],)).fetchone()
        changed = json.loads(body)
        changed["source"] = "def run(inputs): return {}"
        db.execute("UPDATE definitions SET body=? WHERE id=?", (json.dumps(changed), first["id"]))
    cli.call("workflows", "run", request={"target": "Fail early", "inputs": {}}, error="definition_changed")


@pytest.mark.parametrize(("body", "code"), [
    ('open("/dev/null").read()', "script_failed"),
    ('__import__("socket").socket()', "script_failed"),
    ('__import__("os").fork()', "script_failed"),
    ('__import__("os").execve("/bin/true", ["true"], {})', "script_failed"),
    ('bytearray(512 * 1024 * 1024)', "execution_limit"),
    ('while True: pass', "execution_limit"),
    ('__import__("os").write(1, b"x" * (13 * 1024 * 1024))', "execution_limit"),
])
def test_denied_effects_and_limits(tmp_path, body, code):
    cli = CLI(tmp_path)
    tool = cli.tool("Denied effect", f"def run(inputs):\n    {body}\n    return {{}}\n", {}, {})
    request = {"target": tool["id"], "inputs": {}}
    cli.call("forge", "probe", request={**request, "expected": {}}, error=code)
    cli.approve(tool)
    cli.call("forge", "run", request=request, error=code)


def test_upgrade_v3_with_interruption_and_recovery(tmp_path, monkeypatch):
    cli = CLI(tmp_path, initialize=False)
    for key in ("HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(key, cli.env[key])
    with monkeypatch.context() as historical:
        historical.setattr(initialization, "DEFAULT_MODULES", initialization.DIRECTORY_MODULES)
        historical.setattr(initialization, "CURRENT_VERSION", 3)
        initialization.initialize_directory(cli.root)
    old_id = profiles.require_registration(cli.root)["profile_id"]
    prior = generations(old_id)["valid"][0]["manifest"]["generation_id"]
    grants = _grants(cli.root, ["all"])
    modules.set_module_enabled(cli.root, "notes", False)
    assert initialization.initialization_status(cli.root)["state"] == "upgrade_required"
    original_install = initialization.install_module

    def interrupted(root, name, **options):
        if name == "workflows":
            raise OSError(errno.EINTR, "Simulated interruption")
        return original_install(root, name, **options)

    with monkeypatch.context() as patch:
        patch.setattr(initialization, "install_module", interrupted)
        with pytest.raises((profiles.ProfileError, OSError)):
            initialization.initialize_workspace(cli.root)
    assert not initialization.initialization_status(cli.root)["ready"]
    assert cli.call("init", "--yes")["workspace"]["initialization"]["ready"]
    assert cli.call("init", "--yes")["workspace"]["initialization"]["ready"]
    assert profiles.require_registration(cli.root)["profile_id"] == old_id
    assert _grants(cli.root, ["all"]) == [name for name in grants if name != "notes"]
    assert not validate_snapshot(cli.root, cli.root)["issues"]
    assert prior in {item["manifest"]["generation_id"] for item in generations(old_id)["valid"]}
