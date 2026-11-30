# Automated independent DIST-1 Raspberry Pi acceptance

Run this single command on the development computer, from any working directory:

```sh
/home/ilija/codex/projects/cerebro-next/.venv/bin/python -I -B \
  /home/ilija/codex/projects/cerebro-next/scripts/dist1_pi_acceptance.py \
  --host micasa@100.87.152.94
```

The procedure reuses PORT-4's SSH/SCP transport, private snapshot copying,
per-run evidence collection, process-group timeout handling, ownership markers,
active-run locks and idempotent cleanup. It executes the existing sealed
`dist_acceptance.py` using `/usr/bin/python3` on the Pi. System Python 3.11+ is
needed only for acceptance/bootstrap; DIST-1 manages the bundled private runtime.
No previously extracted PORT-3 interpreter is required.

## Exact sealed inputs

Only these two ARM64 bundle directories are copied from
`.artifacts/dist1/candidates/`:

| Candidate | Architecture | SHA-256 of SHA256SUMS |
| --- | --- | --- |
| `ng-05e627f376350615760bc86e52069b3508c05dac` | `linux-aarch64` | `16aed4d16310c9f5efae2f54d0782f7343119c28d60cc8c4b093f53e00951c39` |
| `ng-9f3cb27d30ef35417123eff97b4dc4375d06e97b` | `linux-aarch64` | `fdd58492c94134b98ab632995c446c2881163506c5c6c3794f82c308d5b5c962` |

The wrapper verifies every local file, candidate/source identity, architecture,
format 4, dependency/runtime hashes and the shared application wheel. It makes
private copies and verifies those again before building a transport envelope.
This creates no release candidate and edits no sealed files. Runtime archives
already inside the bundles are retained byte-for-byte; x86_64 bundles and a
separate PORT-3 archive are not transferred.

## Transfer, execution and cleanup

SSH uses the existing credentials/trust, batch mode, strict host-key checking,
no automatic host-key updates and bounded timeouts. There are no interactive
prompts or new SSH configuration changes.

A unique private remote directory uses the existing PORT-4 namespace:
`/tmp/cerebro-port4-<unique-run-id>-<random-suffix>/`. Reusing the namespace does
not reuse an old directory: each run has a new identity, matching marker and
exclusive active-run lock. The receiver verifies the transfer archive hash,
rejects unsafe paths/links, confirms an ordinary user on a 64-bit Pi 5, then runs:

```text
/usr/bin/python3 -I -B <final-ARM64-bundle>/dist_acceptance.py
  --bundle <baseline-ARM64-bundle> --sha256 <pinned-baseline-digest>
  --upgrade-bundle <final-ARM64-bundle> --upgrade-sha256 <pinned-final-digest>
```

HOME, TMPDIR and XDG cache/config/data directories are all inside the private
remote root. The existing acceptance script creates its disposable installation
there, tests installation, upgrade, rollback, integrity, recovery, cleanup,
uninstall, workspace preservation and offline reinstall, and removes its test
installation. The receiver then removes its own transferred copies and private
work directories. A separate SSH cleanup retry also handles failed transfers,
interruptions and missing create responses. Cleanup refuses an active run, foreign
marker, unsafe owner/mode or symlink root and never broadens its path scope.

Transfer timeout is 600 seconds; acceptance has 1800 seconds, with a 2100-second
SSH deadline allowing remote result reporting and cleanup. Timeout/interruption
terminates only the newly created disposable child process group. If connectivity
prevents confirming cleanup, the command fails and reports its unique path and
error for inspection. Existing installations, workspaces, accepted artifacts,
selectors, system Python, packages and services remain untouched.

## Evidence and success criteria

The command prints `EVIDENCE` and `STATUS` paths under:

```text
.artifacts/dist1/pi-acceptance/<unique-run-id>/
  create.stdout.log / create.stderr.log
  transfer.stdout.log / transfer.stderr.log
  acceptance.stdout.log / acceptance.stderr.log
  cleanup.stdout.log / cleanup.stderr.log
  status.json
```

`status.json` records scope `DIST-1`, local integrity, transfer digest, SCP/SSH exit
codes, the raw `remote_result.acceptance_exit`, remote cleanup, cleanup retry and
overall `exit_status`. The existing acceptance output is in `acceptance.stdout.log`,
followed by `DIST1_RESULT` metadata. Its separate `runtime_exit` is null because
DIST-1 verifies its own bundled runtime within the acceptance script; no PORT-3
pre-extraction probe runs. Failed startup/timeout may leave acceptance exit null
with an explicit error. stdout/stderr and raw available status are retained even
on failure. Local transport snapshots are removed; evidence logs are retained.

Success requires overall process exit 0, `OVERALL PASS`, acceptance exit 0 and
confirmed remote cleanup. Expected deliberately rejected lifecycle operations
may print structured errors in stderr while the acceptance overall still passes.

## Preparation verification (historical)

- 35 focused tests passed: 13 DIST-1 transport/profile tests and 22 existing
  PORT-4 transport safety/compatibility tests. These cover exact input selection,
  ARM64-only copying, snapshot revalidation, system-Python execution, private
  environment, raw status/stderr capture, transfer/acceptance/cleanup failures,
  wrong result protocol and integrity rejection before any SSH.
- Focused Ruff and diff checks passed. No full regression or subagents were used.
- Real `--check` passed, verifying both actual sealed inputs and their private
  transport snapshot. Evidence:
  `.artifacts/dist1/pi-acceptance/3f3ef4e9bc83496bab9b9eeca168068b/status.json`.
- Read-only SSH preflight returned exit 255 with
  `ssh: connect to host 100.87.152.94 port 22: No route to host`.
  Evidence:
  `.artifacts/dist1/pi-acceptance/transport-preflight-54a5bbcbbbdb4b8f84a39752d270648e/`.
  A later read-only retry returned the same exit 255/error; its evidence is
  `.artifacts/dist1/pi-acceptance/transport-preflight-retry-7417156b40f54f2b804a47861628287b/`.
  At preparation time, network availability blocked remote verification; local
  payload preparation passed. This limitation is superseded by the successful
  independent run below. No routing, VPN, firewall or service settings were changed.

Independent acceptance was not executed during preparation. The owner has now
reported OVERALL PASS, with acceptance, SSH, SCP and cleanup exits 0, in
`.artifacts/dist1/pi-acceptance/16da64185dcb4cc5b4127f49c8953654/`.
DIST-1 is ACCEPTED / VERIFIED; see the
[reviewed acceptance checkpoint](DIST1_ACCEPTANCE_CHECKPOINT.md).
The task branch was consolidated into `develop` by fast-forward. Sealed
candidates/selectors remain unchanged; no rebuild or subsequent phase was started.
