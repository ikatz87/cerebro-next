# Cerebro Engine Development Roadmap

## Active Plan

The current product agreement is documented in [PRODUCT.md](PRODUCT.md).
It supersedes the former reminder-first proposal and the requirement to finish
a background service before delivering the CLI.

1. [x] Deliver and verify an installable Linux Cerebro CLI that works from any directory.
2. [ ] Bind optional bundled modules to the selected local profile; define ownership and verify prevention of cross-profile data access.
3. [ ] Expand Contacts with its own code, logic, schema, Skill definition, and local SQLite database per profile.
4. [ ] Add the agent Skill, automatic Skill installation, and explicit approval workflow.

Work sequentially, with one explicit test slice: milestone 2 includes a minimal
Contacts module with `create` and SQLite persistence to verify real installation
and profile binding. Broader Contacts and Skill implementation follow the
preceding milestones. The following phases record previous work
and its verification limits; they are not the active delivery order.

Development resumed on 2026-11-09, starting with milestone 1.
The CLI accepts commands globally, while data operations must respect profile
ownership and Linux permissions. A working-directory check alone is not an
access-control boundary. The Skill definition belongs to each module; its
agent integration and automatic installation remain milestone 4.

## Next test slice: Hermes → Contacts → SQLite

Recorded user intent on 2026-11-09; first slice implemented. Details and command
examples are in [PRODUCT.md](PRODUCT.md#first-hermes-test-and-command-ideas--2026-11-09).

- [x] Keep Cerebro globally installed; activate modules separately per workspace.
- [x] Use `cerebro register` to create the current workspace profile explicitly;
  `cerebro install contacts` requires registration and never creates a profile.
- [x] Add minimal `cerebro contacts create --name ... --surname ...` with `-n` and
  `-s` aliases, phone input, and persistent SQLite storage per profile.
- [x] Verify with disposable workspaces that profiles have separate databases,
  uninstalled workspaces cannot use Contacts, and commands never fall back to
  another profile's data. Define subdirectory resolution before supporting it.
- [x] Verify persistence, validation failures, and predictable agent-facing results.
- [ ] Let Hermes test saving a supplied contact through the CLI instead of a
  Markdown file after the local checks and applicable reviews pass.
- [ ] Later, add contact deletion and decide its syntax and record selection.
- [ ] Consider `--install`, `i`, and a `mini` installation option; no syntax or
  semantics are committed beyond the working `install contacts` proposal.
- [ ] Revisit passwords, credentials/hashes, encryption, and OS isolation during
  profile security design and before sensitive real data is stored. A path or
  hash alone cannot prevent direct file access by agents sharing a Linux user.
  This is a recorded design reminder, not a scheduled notification.

## Pull helper SSH port and diagnostics fix — 2026-11-10

- Actual user VM attempt failed with SSH exit 255. A direct diagnostic showed
  `Connection refused` on source port 22; the user clarified the correct source
  SSH port is **2222**. This does not establish that the source SSH server is
  stopped. No system service or networking changes were made.
- Set source port default to 2222 and added `--port` override. Validate integer
  range 1–65535 before network access; SSH discovery uses `-p`, and SCP uses
  `-P` with the same port. The bootstrap destination VM port remains independent.
- Captured SSH failures now report source, port, exit status, and bounded stderr
  instead of dumping the internal remote Python program. Timeouts identify host
  and port; absent/whitespace-only diagnostics have an explicit fallback.
- Added **13 regression tests**. Full pytest: **238 passed, 9 failed** (the same
  existing installer failures from mapped UID 65534). Independent QA ran **57
  relevant tests**; Security ran **56 helper tests**. Ruff, shell syntax, and diff
  checks passed. Both reviews found no unresolved blocking findings.
- Fresh candidate: `dist/cerebro-pull-port2222-bundle-20261110/`; contents, wheel
  SHA256 and standalone help checked outside the checkout. Its shell installer
  again safely rejected mapped `/tmp` ownership before writes. `REAL_TEST.txt`
  points to the new helper and fresh bundle; older files were preserved.
- Status **IMPLEMENTED** on `feat/pull-test-bundle`; actual SSH/SCP retry with
  port 2222, positive installed CLI verification, and VM acceptance are pending.
  No system service, real installation, or personal data was modified.

## Pull-and-install test delivery — 2026-11-10

User request: pull the ready bundle from the development computer while working
in Hermes's `cerebro_personal` folder, offer installation with y/n, and retain
manual installation when declined. Status: **IMPLEMENTED**, with live reverse
SSH/SCP and installed-bundle/VM acceptance still unverified.

- Standalone `scripts/pull_bundle.py` defaults to the user-supplied development
  source `ilija@100.65.30.51` and verified project directory
  `/home/ilija/codex/projects/codex-cli/dist`. The destination VM remains
  `ilija@192.168.122.86`. These are different roles; no address was inferred
  from the destination. `--source`, `--remote-dir`, and `--download-dir` allow
  explicit overrides. Python invocation without arguments works after bootstrap.
- SSH selects the newest completed bundle by directory modification time; no
  source rebuild or Git checkout is performed remotely. Each candidate must be
  built into a fresh directory first. Incomplete/staging bundles, symbolic links,
  special files, unsafe paths, and invalid metadata are rejected. Normal SSH
  authentication and host-key checks remain enabled.
- SCP downloads into private staging and publishes a new unique bundle with
  0700 permissions under `./cerebro-bundles`. Repeated pulls preserve previous
  downloads. Failed transfer or validation never prompts for installation or
  executes installer code. The trusted development source must keep published
  bundles unchanged; hashes do not authenticate an untrusted publisher.
- The prompt is `Do you want to install? [y/N]`. Declining, Enter, or EOF preserves
  the downloaded bundle and prints the exact manual `bash .../install.sh` command.
  Accepting uses that bundle's actual installer in fresh side-by-side test paths
  under `~/.local/share/cerebro-tests` and `~/.local/bin/cerebro-tests`. Success
  prints the absolute launcher to test. Existing applications, global launcher,
  workspace data, and shell configuration are unchanged. This is not in-place
  update; registration and module installation are separate explicit operations.
- Every freshly built bundle includes the standalone helper. A one-time helper
  copy is required before the VM can initiate pulls; SSH access from VM to source
  must already work. No SSH server, networking, or system package was configured.
- Backend owned helper/tests; the primary agent owned bundle integration,
  packaging checks, and documentation. Independent QA and Security reviewed
  actual changes and reported no unresolved blocking findings. A permissive
  copied-directory mode issue was fixed with explicit 0700 before publication.
  No external Hermes review occurred.
- Full pytest: **225 passed, 9 failed**; before this task, **181 passed, 9 failed**.
  All **44 new tests pass** (43 helper cases plus standalone bundled-helper test).
  The same nine installer tests fail because this sandbox maps system directory
  owners to UID 65534. Tests were not weakened or skipped. Ruff, both shell
  syntax checks, and diff checks passed. Mocked SSH/SCP and modeled root-owned
  ancestors are isolated unit checks, not real network or installation evidence.
- Fresh bundle: `dist/cerebro-pull-bundle-20261110/`. Verified helper contents,
  application wheel SHA256, actual local latest-ready discovery, and bundled
  helper help outside the checkout. Its shell installer was attempted in a
  disposable directory and rejected mapped `/tmp` ownership before creating
  either installation target. Actual installed CLI/module execution, reverse SSH,
  SCP, and VM acceptance remain pending. `REAL_TEST.txt` contains exact bootstrap,
  fallback transfer, pull/prompt, manual-install, and acceptance instructions.
- Task branch `feat/pull-test-bundle` includes the preceding, still-unmerged
  uninstall work. No existing bundle, application, or personal profile was
  modified. Local commits do not imply merge, push, or deployment authorization;
  VM acceptance and approval of the integration scope are still required.
- Helper implementation, bundle integration, and tests are committed locally
  as `6535caf` (`Add interactive SSH bundle pull helper`).

## User CLI uninstaller — 2026-11-10

User request: record, implement, test, and locally commit professional user CLI
removal. Status: **IMPLEMENTED**; positive installed-bundle and VM acceptance
remain incomplete. Task branch: `feat/cli-uninstall`, based on the existing
registration branch; neither branch has been merged into main.

- Added `cerebro uninstall --dry-run`, interactive confirmation (default no),
  and `--yes`. Dry-run always takes precedence over confirmation flags.
- Removal binds the manifest to the running installed virtual environment,
  verifies launcher content, ownership, permissions, canonical paths, and inode
  identities, and revalidates after confirmation. Linux descriptor-based tree
  removal does not follow symlink targets. Source/pip layouts and root execution
  are rejected; `CEREBRO_HOME` cannot redirect removal to another installation.
- External workspace registrations, Contacts databases, command directories,
  PATH, and shell configuration are preserved. Internal `.cerebro` data,
  unreadable subtrees, and nested directories on another device block removal.
  The application directory must not contain user files or mounted data.
  Same-filesystem bind mounts and malicious changes by the same Linux UID are
  outside the isolation guarantee. Failures may leave a partially removed
  application; the launcher is removed only after the application tree.
- Installer now explicitly sets `pyvenv.cfg` and `cerebro-install.json` to 0600,
  so umask 0002 does not create metadata rejected by the uninstaller.
- Backend implemented the deletion module and adversarial tests; the primary
  agent integrated commands, packaging regression, metadata regression, and
  documentation. Independent QA and Security reviewed actual changes. No
  blocking Security findings remain; no external Hermes review occurred.
- Final full pytest: **181 passed, 9 failed**. Baseline before this task was
  **134 passed, 9 failed**; the same nine failures are installer ancestry checks
  encountering mapped UID 65534 on system directories. All **47 new tests pass**.
  Metadata and removal unit tests explicitly model root-owned system ancestors;
  this is not a successful installed-bundle verification. Ruff, both shell
  syntax checks, and diff whitespace checks passed.
- Fresh bundle: `dist/cerebro-uninstall-bundle-20261110/`; application wheel
  presence and its SHA256 requirement verified. Its shell installer was attempted
  in disposable directories and rejected `/tmp` ownership before creating
  either installation target. CLI execution/module operations outside the
  checkout remain unverified for this bundle. `REAL_TEST.txt` supplies exact
  transfer, side-by-side installation, preservation, cancellation, and removal
  acceptance steps for the VM. Existing bundles and applications were preserved.
- Older installed versions do not acquire this command automatically. VM results
  and explicit merge approval are still required; no push or deployment occurred.
- Implementation and regression tests are committed locally as `422971a`
  (`Add safe manifest-backed user CLI uninstall`). QA and Security found no
  unresolved blocking defects in the task changes.

## Explicit registration and installer hardening — 2026-11-10

- `cerebro register` creates a private workspace registration without installing
  modules. `install`, including bare invocation and `--yes`, requires registration
  before prompting or writing. Existing Contacts data survives registration.
- Before installer hardening, the full suite passed **133 tests** and the original
  `dist/cerebro-register-bundle-20261110/` was installed in disposable directories
  outside the checkout, including registration, installation, and Contacts readback.
- Expanded Security review found a HIGH installer issue: a writable ancestor
  allowed replacement of a private destination and substitution of the interpreter.
  The fix checks all ancestors before writing and rechecks each directory component
  while creating it. Owners must be the current user or UID 0, without group/other
  write permission except for UID-0-owned sticky directories such as `/tmp`.
- Final full-suite execution: **134 passed, 9 failed**. All failures arise because
  this sandbox maps `/` and `/tmp` ownership to UID 65534, which the new production
  checks reject before installation or other expected installer errors. Tests were
  not skipped or weakened. The 10 new path tests passed; their positive/race cases
  explicitly simulate UID-0 ownership of system ancestors. Ruff, both installer
  shell syntax checks, and diff whitespace checks passed.
- Backend, independent QA, and Security reviewed the fix; no confirmed HIGH or
  CRITICAL findings remain. No external Hermes review occurred. Status is
  **IMPLEMENTED**, with positive installer integration verification incomplete.
- Fresh candidate bundle: `dist/cerebro-register-bundle-20261110-hardened/`.
  Build succeeded; executing its shell installer in a disposable directory safely
  rejected the mapped-UID ancestry before writes. Successful installation of this
  hardened bundle has not been verified locally or on the VM. `REAL_TEST.txt`
  contains the candidate's side-by-side VM acceptance instructions and limitations.
- Two LOW limitations remain: concurrent commands during the brief registration
  hard-link publication window can receive `invalid_profile`; and workspace
  registration does not validate the complete ancestor ownership chain, so use
  trusted workspace ancestors to prevent path replacement by another owner.
  Strict same-UID isolation remains outside this feature.
- Task branch: `feat/explicit-profile-registration`. The user authorized local
  commits of the accumulated related work. Application and tests are recorded in
  `4635887`; delivery rules are recorded in `cc0a7cf`. Workflow documentation is
  committed separately. No merge or push occurred.
  VM acceptance and explicit merge approval remain pending.

## First module slice verification — 2026-11-09

- Workflow: [WORKFLOW.md](WORKFLOW.md). Implemented `install contacts`,
  `contacts create` (`--name`/`-n`, `--surname`/`-s`, `--phone`), and `contacts list`.
- Contacts owns `.cerebro/contacts.sqlite3`; metadata binds the exact canonical
  workspace root, UID, UUID, module, and schema version. Initialization is
  transactional; reinstall preserves valid data. Unsafe permissions, links,
  incompatible/corrupt schema, and cross-root copies are rejected.
- New operations return JSON. The packaged CLI uses only bundled modules and
  does not execute legacy dynamic Skills from the environment.
- Full suite: **112 passed**. Ruff, `git diff --check`, and `bash -n install.sh`
  passed. Installed-bundle tests exercise create/list in separate processes
  outside the checkout, including a hostile Skill environment.
- Architect, backend, independent QA, and Security agents participated. QA and
  Security reviews have no unresolved blocking findings. Two medium findings
  (Skill loading with a `--` separator and a hidden SQLite trigger name) were
  fixed and have regression tests. No Hermes review or live Hermes trial occurred.
- Transferable bundle: `dist/cerebro-contacts-bundle/`. The earlier CLI-only
  bundle is unchanged; rebuild into a fresh directory for future releases.
- This completes the first test slice, not the full module lifecycle milestone.
  Removal, migration/relocation, recovery tooling, deletion/search, and Skills
  remain deferred. An interrupted first initialization may leave an incomplete
  database which subsequent calls refuse to reset automatically.
- No real personal data or profiles, system services, or global installation were
  changed. Same-UID agent isolation and authentication remain separate design
  work before any claim of strict protection against direct file access.

## Milestone 1 verification — 2026-11-09

- Standard `cerebro-engine` wheel and `python -m cerebro` entry point, with
  `cerebro --version` and preserved service commands.
- Offline bundle includes all pinned runtime wheels and SHA256 requirements.
  A separate user installer creates a new private venv and isolated launcher;
  it needs neither the missing daemon nor a systemd template.
- Verified installation into disposable paths, execution outside the checkout,
  bundle relocation, quoted paths, import/Skill/pip configuration isolation,
  rejection of existing resources and symlink destinations, and rollback after
  a tampered wheel. Legacy service uninstall rejects the new layout.
- Full suite: **75 passed** on Python 3.12.3; Ruff and legacy shell syntax checks
  passed. Independent QA, Security, and DevOps reviews completed without
  unresolved blocking findings.
- Python and venv remain host prerequisites. No installation on a second Linux
  machine, real systemd lifecycle, online dependency vulnerability scan, or
  production deployment was performed. There is no usable Git repository here.
- The distributable is generated at `dist/cerebro-bundle/`; reproduce it with
  the commands in `README.md`. Automatic upgrades and user CLI removal are
  deferred. Module lifecycle, profile isolation, Contacts, and Skills remain
  future milestones.

## Purpose

Provide Hermes and other agents with a local CLI engine for reading and writing
structured data through modules and their databases, instead of storing those
records in Markdown files. Keep module operations predictable and user data local
and under the user's control. Cerebro is the agent's data engine, not an AI
assistant itself.

## Phase A: Core and Service Management

- [x] Reconstruct supplied Typer router and systemctl service-manager design.
- [ ] Independently verify the background engine and production runtime.

The source context reports Phase A complete in commit `5ffaadb`. Neither the
original repository nor that commit is present here; this is historical context,
not an independently verified completion claim.

## Phase B: Installation

- [x] Preserve the supplied shell installer baseline.
- [x] Refuse missing source/template inputs before privileged writes.
- [x] Require a specific Python 3.14 interpreter and isolate the CLI wrapper.
- [ ] Obtain the original service template and actual daemon entry point.
- [ ] Verify Python 3.14 execution, bundled dependencies, service isolation, and upgrades.
- [ ] Exercise installation in a disposable systemd VM.

The supplied context reports Phase B complete; production readiness remains
unverified in this workspace.

## Phase C: Lifecycle Cleanup

- [x] Validate cleanup plans before any mutation.
- [x] Preserve external personal data unless explicit purge is requested.
- [x] Reject unsafe paths and unverifiable user identities.
- [x] Verify idempotency, subprocess failures, and partial cleanup reporting in isolated tests.
- [x] Complete QA and security review of actual changes.
- [ ] Confirm real configuration, memory, and log locations with the owner.
- [ ] Verify the complete install → status → uninstall lifecycle in a VM.

Local verification uses Python 3.12 because Python 3.14 is unavailable here.
The earlier isolated cleanup test suite had 59 passing cases, and CLI uninstall dry-run and
installer shell syntax checks pass. This does not verify the production runtime,
real privilege dropping, or the systemd lifecycle. Recursive cleanup is not
transactional; a partial failure can require restoring CLI files from backup.

## Former Phase D: Superseded Proposal

The former reminder-first proposal is superseded by the installable CLI,
optional modules, Contacts, and Skill milestones above.
