# A2 local implementation evidence

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Task branch: `feature/a2-module-lifecycle`, based on develop `c85049f` after
owner-authorized fast-forward integration of A1 `d3d370b` and its status record.
The owner authorized integration of A2 `ee09ab5` into develop on 2026-12-01. Independent VM/model and Hermes
acceptance is deferred until consolidated pre-Alpha acceptance. No subagents,
full regression suite or independent reviewer were used; no Hermes review is claimed.

## Scope and implementation

Acceptance criteria: all 11 defaults plus shared Graph; immediate standalone CLI
usability; data/skill/history/identity preservation through disable/enable and
retry; isolation; existing workspace and CLI compatibility; no implicit migrations
or integration grants; no A3–A6 implementation. See [the lifecycle contract](../WORKSPACES_A2.md)
and [the frozen baseline](../ARCH1_BASELINE.md).

- `core/initialization.py`: fixed approved set, root/UUID-bound atomic initialization
  state, workspace locking, retained completed modules and explicit retry. Timeline
  and test modules are excluded. Only complete installations plus valid Graph can
  publish ready. Existing workspaces with no state report not_requested.
- Workspace CLI: create initializes defaults after registration consent; explicit
  initialize supports retry or opt-in for existing registered workspaces. Register,
  selection and activation retain their independent A1 meanings.
- Shared module lifecycle: additive enable/disable; separate private inactive marker,
  initialization/availability fields and read-only migration guards. Existing
  install/uninstall and registration authorization contracts remain supported.
- Bills/Learning enforce explicit disable in their storage entry points. Learning
  retains its existing storage diagnostics for interrupted installs; ordinary
  service access still requires a complete installation. Native error mapping
  exposes module_disabled as a sanitized rejection rather than an internal error.
- Graph sync projects explicit disable through availability and retains stored
  entity state. No Graph Core schema or Protocol 1.0.0 changes.
- Next installer: new-prefix pending/complete initialization intent; execute the
  installed application before candidate activation. Retry resumes its workspace;
  old prefixes without an intent and completed intents never initialize missing
  modules on upgrades/reinstalls. No installer consolidation or new distribution
  bootstrap is included.
- README/product/roadmap, lifecycle documentation and bundled tester context now
  describe A1 integration, A2 behavior and deferred independent acceptance.

## Local verification

Focused lifecycle selection: workspace initialization/registry, module lifecycle,
inventory, CLI and Next installer. Compatibility selection: Next CLI/help/candidate,
MCP, Native Tools/Learning/Hermes bridge, Graph relationships and Protocol v1,
Learning and Bills storage. Logs are retained outside Git in `.artifacts/`.
Results: **217 passed** in `.artifacts/a2-lifecycle-tests.log`. The initial
compatibility selection had **292 passed, 1 failed** (the interrupted Learning
storage diagnostic described below). After correction, the affected A2, Learning,
Bills and Native Tools selection had **163 passed** in
`.artifacts/a2-final-targeted.log`, including all **24 A2 tests**. The earlier
compatibility log is `.artifacts/a2-integration-tests.log`; its single failure is
resolved by the final selection. The selections overlap; their counts must not
be summed as unique tests. Final readiness hardening repeats all **24 A2 tests**
in `.artifacts/a2/initialization-readiness-final.log`, including a valid receipt
with older storage: status and retry both reject readiness without migrating.

The existing inventory assertions were extended for the additive status fields;
the A1 create assertion now requires complete default initialization. Synthetic
installer release tests still isolate release activation from application setup;
separate intent tests and a real installed-candidate check cover initialization.
Initial checks exposed two issues: Learning's interrupted-install diagnostic must
remain available, and the Native Tools layer needed an explicit module_disabled
error mapping. Both were corrected and their affected selections were repeated.

Ruff checks every changed Python file. Content checks validate local links in
changed Markdown files, tester-context consistency and `git diff --check`.
No tests are weakened, deleted or skipped to obtain a pass. The existing AnyIO
PytestRemovedIn10Warning is unrelated to the change.

## Candidate and limits

The clean committed task branch is built offline using the existing wheelhouse
and `next_candidate.py build --source-branch feature/a2-module-lifecycle`.
The build/selection/expected-digest verification and installed evidence are retained
in `.artifacts/a2/`; the final task response records exact commit, candidate,
SHA-256, branch and foreground push result. The candidate contains committed
REAL_TEST.txt, TESTER_README.md, README.md, PRODUCT.md, ROADMAP.md, WORKFLOW.md
and docs/. Sealed candidates are never edited.

Installed verification runs outside the checkout in disposable prefixes and
HOME/XDG roots. It checks default initialization on fresh install, all module
read commands, two separate workspaces, every module toggle without file/data
changes, Graph identities/relationships, sync while disabled, interrupted storage
commit and retry, customized skill retention, explicit migration, authorization
boundaries, installed import isolation, backup, installation retry and uninstall
preservation. It uses the installed wheel, not source imports. No personal profile,
VM installation paths or live services are accessed.

These are local implementation checks, not independent acceptance. Same-UID
processes are not isolated adversaries; initialization is resumable rather than a
cross-database atomic transaction. Invalid state, corrupt storage, unsafe paths,
unknown schema and retained hot journals fail closed and can require explicit
recovery. Full power-loss testing, independent VM/model/Hermes acceptance, production deployment and release publication remain outside this task.
