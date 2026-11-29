# Offline real Hermes integration lab

Status: **MAINTENANCE ONLY** following owner-confirmed independent VM acceptance
of NG6.2.1 candidate `825c296`. No feature expansion is planned. Maintain the lab
only as needed to verify confirmed defects, security fixes and necessary
compatibility maintenance of the frozen Tool Installation Manager and Hermes
adapter. See [the acceptance record](NG621_REAL_TEST.txt). The procedures below
are retained for maintenance; this documentation update runs no lab operations.

This is test infrastructure, separate from Cerebro runtime dependencies. Stage it
in `/home/ilija/codex/integration-lab/hermes/`; do not install Hermes on the host.
No inference, credentials or model downloads are used. `cerebro-review:9b` is only
a preservation fixture. Interactive model acceptance remains an owner-run VM task.

From the canonical Cerebro checkout:

```sh
python3 integrations/hermes/lab/stage.py
```

Review the staged `lab.py`, `build/Containerfile` and `fixtures/*.py`. Approve each
complete operation individually when sandbox execution requires escalation; do
not grant persistent command rules. Related runs may be placed in a short,
reviewed shell script and approved together.

```sh
lab=/home/ilija/codex/integration-lab/hermes
python3 "$lab/lab.py" build
python3 "$lab/lab.py" run --candidate /absolute/path/ng-FULL_COMMIT --mode probe
python3 "$lab/lab.py" run --candidate /absolute/path/ng-b0d7ce7f5ae2a74dbd48d7f328a0f8b2c0305b0c --mode reproduce
python3 "$lab/lab.py" run --candidate /absolute/path/ng-FIXED_COMMIT --mode lifecycle
```

Build is the only operation with network access: base image, pinned Hermes Git
source and its locked dependencies. The image uses Python 3.14.7 and Hermes
0.22.2 at `d923a5eb487a17c0a68801bba9ef0f56c81040a8`. No Hermes code is patched.
The image build keeps all capabilities dropped and no-new-privileges enabled.
The full Python base includes build tools, avoiding apt's privilege requirements.
Build also prepares Hermes' own pinned Python/uv and core dependency environment.
Named `hermes pm install python uv` avoids optional tool defaults; the same PM
`sync_venv(explicit=True)` publisher used by plugin admission warms only the core
graph. No `[all]` extras or model artifacts are requested. The resulting home and
user-owned Git installation are image seeds for fresh `/lab` tmpfs state. This
lets the unmodified PM publish its own launchers just as in a user Git install;
it does not require writable host files or a writable image root filesystem.
Podman 4.9 copyup is supported; explicit seed copying is a fallback when absent.

Each test verifies the selected offline release bundle using the trusted staged
Cerebro verifier before transfer. Only that explicit bundle and the listed test
fixtures are copied into the container using `podman cp`. There are **no host
mounts**, sockets, inherited secrets, host namespaces or privileged containers.
The runner sanitizes the Podman process environment. Rootless execution is checked
before every operation. Tests run as ordinary container UID/GID 1000, matching
Cerebro's required non-root profile identity; rootless UID 0 is not a substitute.
The container-local `/lab` tmpfs is a sticky temporary directory; its home,
installation and workspace children are private to that user. This works with
Podman 4.9, whose `--tmpfs` rejects UID/GID mount options. Network is `none`, PID/IPC are private, root filesystem
is read-only, all capabilities are dropped, and no-new-privileges is required.
Writable state is container-local tmpfs with PID, memory and CPU limits.

`probe` inspects official CLI interfaces. `reproduce` expects the historical
candidate's absent-plugin uninstall failure, verifies compensation, demonstrates
the rejected whole-section write and accepted leaf list writes. `lifecycle`
tests corrected cleanup/preservation, install, activation, Plugin Doctor,
ordinary CLI selection, the exact registry-derived tool inventory, native read
dispatch, update, uninstall and reinstall. Required modules are initialized with explicit
`--yes` in disposable workspace data; tool effects remain read-only.

Configuration is written exclusively through `hermes config set/unset` and
`plugins enable`. Unrelated model/plugin/toolset preservation fixtures are used
only in the cleanup scenario. Before normal tests, the fixture removes them and
uses an explicit Cerebro selection plus suppression of built-in tool categories.
Tool Search is off. The inventory harness imports Hermes' actual platform
resolver, plugin loader, schema inventory and dispatcher without creating an LLM
or passing a session `--toolsets` override. It asserts equality with the installed
Cerebro Engine's complete tool inventory (currently 84 tools in seven groups).
A fresh process after reinstall verifies startup again. No terminal, file, browser, memory, messaging, scheduler or MCP tool is
selected. No MCP server is configured. Even an accidentally enabled tool would
remain confined by the container boundary and lack external network access.
`--mode session` runs the installation/session lifecycle without repeating the
separate stale-cleanup fixture, for focused development. Transparent CLI tracing
is confined to these synthetic, credential-free profiles; it forwards the actual
CLI streams and exit codes and never substitutes results.

The lifecycle/session fixture enables normal Python bytecode generation for
inventory imports, checks that uninstall preserves the resulting plugin cache,
and reinstalls using exactly `cerebro-next tools install` in a PTY. It selects
Hermes, the profile destination and cerebro_lab, accepts all registry groups,
and declines write grants. This covers the argument-free public menu path and
a retained directory without binding.json; the image itself is unchanged.

Each run writes a private `evidence/cerebro-hermes-lab-TIMESTAMP/` containing the
container inspection, pinned relevant upstream source, complete command/exit
trace and candidate/result metadata. Test containers are removed in `finally`;
tmpfs state disappears. PASS means process success plus assertions. Nonzero exits
are FAIL; infrastructure inability is BLOCKED. Inference is always NOT TESTED.

```sh
# Remove stopped containers carrying only this lab's exact label; never prune.
python3 "$lab/lab.py" reset
# Also remove only the lab's named image; never force shared image deletion.
python3 "$lab/lab.py" remove
```

These are separate, explicitly invoked cleanup operations. Running containers
are refused, evidence and prepared candidates are preserved. Repeating `run`
always starts with fresh tmpfs state, so no reset is required between tests.
No VM transfer or production operation is part of this workflow.
