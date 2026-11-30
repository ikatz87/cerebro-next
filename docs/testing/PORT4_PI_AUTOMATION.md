# Automated independent PORT-4 Raspberry Pi acceptance

The PORT-3 interpreter was intentionally removed by successful disposable cleanup.
This procedure restores the exact same verified runtime only for this acceptance
run, then removes it with the transferred test copies and temporary installations.
It is a test transport helper, not runtime lifecycle management or online bootstrap.

Run this one command on the development workstation, from any working directory:

```sh
/home/ilija/codex/projects/cerebro-next/.venv/bin/python -I -B \
  /home/ilija/codex/projects/cerebro-next/scripts/port4_pi_acceptance.py \
  --host micasa@100.87.152.94
```

The SSH/SCP approach matches PORT-3: existing authentication, batch mode and
strict host-key checking. It never prompts for a password or accepts a new host
key automatically. No remote interpreter path or other interactive input is
needed. The Pi's `/usr/bin/python3` is used only as the standard-library transport
receiver; it is not modified and does not receive Cerebro packages.

## Pinned inputs

- PORT-3 archive:
  `.artifacts/arm64-runtime-verification/20261124-cpython-3.12.16/cpython-3.12.16+20261124-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz`.
  SHA-256: `518e24b37e356775d82d5609cd9d48e27e211381a39ae416381ba696bf76c25c`.
- Existing PORT-4 release:
  `.artifacts/port4/releases/ng-67a5f80c53fe35bf972bf4ed7beebc7b6b67a209/`.
  Both architecture bundle directories are included.
- aarch64 SHA256SUMS digest:
  `d5034528015020be9316af23727b059164fd63bb7c09776a397e3b00b935047f`.
- x86_64 SHA256SUMS digest:
  `285ddcaae4e916126bf7d8d5ddf781b6c294fb626d67696a09d895e102dbb8e4`.

The helper verifies the runtime and both sealed bundles locally, checks their
source identities and common application-wheel hash, then copies their exact
bytes into a private local snapshot and revalidates it. It creates a temporary
transport archive; it never rebuilds a release or changes a sealed artifact,
selector, application source or installation.

## Execution and cleanup

1. Create a private Pi directory under
   `/tmp/cerebro-port4-<unique-run-id>-<random-suffix>/`, with a matching ownership
   marker and a lock preventing concurrent cleanup of an active run.
2. SCP the transport archive, then verify its SHA-256 on the Pi. Reject unsafe
   archive paths and confirm an ordinary user on a 64-bit Raspberry Pi 5.
3. Extract the hash-pinned PORT-3 runtime into the private work directory. Permit
   only contained runtime links. Set `PORT4_PYTHON` to the extracted
   `work/python/bin/python3.12` executable automatically.
4. Confirm CPython 3.12.16, SQLite 3.54.1 and OpenSSL 3.5.9. Execute the existing,
   unchanged sealed `linux-aarch64/port4_acceptance.py` with both independently
   pinned bundle digests. Its checks cover transferred integrity, the shared
   wheel, wrong-architecture rejection, offline installation, native functions,
   pip check, CLI, uninstallation and workspace-preserving disposable cleanup.
5. Keep HOME, XDG cache/config/data and temporary installation paths inside this
   run's private directory. Existing user installations, profiles, system Python,
   shell configuration and services are untouched.
6. Stop the disposable child process group on interruption or timeout and remove
   only the validated, owned directory with this run's marker. Retry cleanup over
   SSH even after transfer or execution failure. The local transport snapshot is
   also removed. Evidence logs are retained locally.

The test runs offline after transfer. It does not download dependencies on the
Pi, invoke sudo, manage services, install a permanent runtime or change selectors.
No later portability phase is started.

## Results

The command prints an `EVIDENCE` directory and a final `STATUS` path:

```text
.artifacts/port4/pi-acceptance/<unique-run-id>/
  create.stdout.log / create.stderr.log
  transfer.stdout.log / transfer.stderr.log
  acceptance.stdout.log / acceptance.stderr.log
  cleanup.stdout.log / cleanup.stderr.log
  status.json
```

`acceptance.stdout.log` contains the existing acceptance output and a final
`PORT4_RESULT` record. `status.json` records the raw acceptance exit code,
runtime probe exit code, SCP/SSH exit codes, cleanup outcome and overall command
exit status. Failures before acceptance use a null acceptance exit code.
Success requires `OVERALL PASS`, process exit 0, acceptance exit 0 and confirmed
remote cleanup. Logs distinguish acceptance failure from transport failure.
If connectivity prevents confirming cleanup, the command fails and records the
unique remote directory and error; it never broadens cleanup to other paths.

## Preparation verification

- 22 focused transport tests passed: unsafe paths/links, corrupted transfer,
  foreign ownership markers, active-run cleanup refusal, symlink roots, local
  preflight failure without SSH, result/log capture, cleanup failure and SSH
  option injection, timeout process-group termination and private-runtime execution.
- Ruff and `git diff --check` passed.
- Real local runtime/bundle preflight and transport snapshot packaging passed
  using `--check`; the exact ARM64 runtime extracted safely into a disposable
  local path, with the executable contained and cleanup confirmed.
- Read-only SSH preflight to `micasa@100.87.152.94` passed: Raspberry Pi 5 Model B
  Rev 1.0, aarch64, uid 1000, system CPython 3.11.2, glibc 2.36.
- No independent PORT-4 acceptance was executed during preparation. Run the
  command above to produce that independent evidence. No full regression suite,
  subagents or artifact rebuilds were used.

The manual procedure in [the verification receipt](PORT4_VERIFICATION.md) remains
available when a runtime is already present. The automated procedure above
handles the actual post-cleanup state without requiring that assumption.
