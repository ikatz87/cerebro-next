# Forge and Workflows v1

Forge stores user-authored Script drafts and immutable versions. Workflows
stores versions of reusable manual Cerebro Trigger configurations and linear
plans. The owner initializes both modules with `cerebro init` and can disable
either module without discarding its data. This release's executor requires
offline Linux x86_64 with CPython 3.12 and the pinned Pillow wheel. Execution
is local and works independently of an LLM.

## CLI requests

Use `--request '<JSON object>'` or `--request @request.json` with the commands
listed by `cerebro forge --help` and `cerebro workflows --help`.
`create` takes `name`, `description`, `source`, `inputs`, and `outputs`.
Pass `revise` with the original name or ID to create a new version.
Use `show`, `tool-help`, `versions`, or `list` with an optional `query`.
Use IDs if a name is ambiguous. Use `validate` to check compatibility and
compile the draft under isolation. Use `probe` with `target`, `inputs`,
and `expected` for an isolated evaluation with an exact expected result.
A probe records a distinct execution. Dimensions and pixels can be verified
by downloading the resulting artifact. The owner reads the source and
approves its exact version and fingerprint using a local terminal. Local
processes running as the same operating-system user share that user’s authority.

Ports are objects indexed by name, with `type`, optional `label`, and optional
`required`. Supported types are Text, Number, Boolean, File, Image and JSON.
Trigger ports are always optional. Use `workflows trigger-run` to emit a
configuration’s present values without a Forge step. Omit a key to leave its port unbound. A
present key containing an empty string, zero, false, or JSON null carries a value.
A File or Image input selects a regular local file explicitly by path. Within a
script, these values are base64 strings. An Image accepts PNG, JPEG or WebP,
with a single frame and at most four million pixels.

The executor's Python API is `run(inputs) -> dict`. Helpers
`decode_image(value)`, `encode_image(image)` and
`draw_text(image, (x, y), text, size=24, fill="white")` operate on supplied content.
`encode_image` emits PNG. File output uses a base64 string. Existing values can
be forwarded without re-encoding. Pillow uses the FreeType project to render
the packaged DejaVu Sans font.

## Example using a user script

Save this file as `antharas.py` in a synthetic work area:

```python
def run(inputs):
    if "text" not in inputs:
        return {"meme": inputs["image"]}
    image = decode_image(inputs["image"]).convert("RGB")
    draw_text(image, (16, 16), inputs["text"])
    return {"meme": encode_image(image)}
```

Prepare the workspace using `cerebro init --yes` from that workspace. Generate
one synthetic PNG and a draft request from the script:

```sh
python3 - <<'PY'
import json
from pathlib import Path
import struct
import zlib

def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

row = b"\0" + b"\x20\x20\x20" * 220
header = struct.pack(">IIBBBBB", 220, 80, 8, 2, 0, 0, 0)
Path("input.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
    + chunk(b"IDAT", zlib.compress(row * 80)) + chunk(b"IEND", b""))
Path("draft.json").write_text(json.dumps({
    "name": "Antharas", "description": "Caption a supplied picture",
    "source": Path("antharas.py").read_text(),
    "inputs": {"image": {"type": "Image", "required": True}, "text": {"type": "Text"}},
    "outputs": {"meme": {"type": "Image", "required": True}},
}))
PY
cerebro forge create --request @draft.json
cerebro forge probe --request '{"target":"Antharas","inputs":{"image":"input.png"},"expected":{"meme":"input.png"}}'
cerebro forge show --request '{"target":"Antharas"}'
```

Replace `FINGERPRINT` with the displayed value and confirm at the owner's terminal:

```sh
cerebro forge approve --request '{"target":"Antharas","version":1,"fingerprint":"FINGERPRINT"}'
cerebro workflows trigger-create --request '{"name":"Meme Input","fields":{"image":{"type":"Image","label":"Image"},"text":{"type":"Text","label":"Caption"}}}'
cerebro workflows save --request '{"name":"Meme Flow","trigger_target":"Meme Input","steps":[{"target":"Antharas","version":1,"links":{"image":"image","text":"text"}}]}'
cerebro forge run --request '{"target":"Antharas","inputs":{"image":"input.png","text":"Ćao, svete!"}}'
cerebro workflows run --request '{"target":"Meme Flow","request_key":"meme-1","inputs":{"image":"input.png","text":"Ćao, svete!"}}'
cerebro workflows run --request '{"target":"Meme Flow","inputs":{"image":"input.png"}}'
cerebro workflows run --request '{"target":"Meme Flow","inputs":{}}'
```

Check that the caption fits the upper left, that omitting text preserves the
pixels and dimensions, and that missing `image` is rejected before the node
runs. Repeat with a different caption and new request key. Retrieve a result
using `cerebro workflows execution --request '{"run_id":"RUN_ID"}'`. Copy the
typed artifact reference from `result.meme` into a `download` request under
`reference`, with a new output path under `destination`. Use the corresponding
`forge execution` and `forge download` commands for standalone results.

## Boundaries, retention and Recovery

The executor starts a separate worker with an empty environment and closed
inherited descriptors. It loads the trusted runtime before installing an
x86_64 seccomp syscall allowlist. User source is compiled after isolation.
The worker can use its memory and its result descriptor. Filesystem opens,
process creation, program execution and sockets are denied by the filter.
The host enforces a wall-clock timeout and kills the process group. The worker
also has CPU, address space and output-file limits. Probe and run use the
same isolation. The Linux kernel must support unprivileged seccomp filters.
The runtime checks packaged dependency files and binds approvals to the
definition, executor, font and worker fingerprints.

File content is capped at four MiB per item. The worker has a twelve MiB wire
limit, a two-second CPU limit, a four-second host deadline and a 256 MiB
address-space limit. Each module has a 64 MiB retained artifact quota. Private
worker scratch and pipe backing files are removed when the host unwinds.
A run keeps input digests, plan and status metadata, and typed results. It
stores no raw input separately. Outputs can intentionally reproduce inputs.
The artifact reference identifies its workspace, execution and artifact.
Artifacts remain available while their execution data exists. v1 has no
artifact expiry or automatic eviction. Maintain storage through normal
workspace Recovery and retention procedures. Access is limited to the
selected registered workspace and applicable module and effect grants.

Recovery protects both stores. Interrupted runs remain inspectable and a
repeated request key never initiates another execution. Reuse a request key
only with identical content and pinned definition. An intentional new run
uses a fresh key or omits the key. A host crash can leave a pending Recovery
intent that requires the established workspace Recovery procedure.
