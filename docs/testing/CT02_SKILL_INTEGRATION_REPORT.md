# CT-02 Cerebro Agent Skill integration

**IMPLEMENTED — focused local checks passed; actual Hermes/VM/model acceptance
is pending.** No production profile or VM was accessed or changed. No merge,
application candidate build, installation or release publication was performed.
Branch: `feature/ct-02-agent-skill-integration`, based on CT-01 `996a065`.
The final delivery response supplies this task's commit and foreground push result.

## Delivered mechanism

[Standalone installer and owner commands](../../integrations/agent_skill/README.md)
provide preview, explicit `--yes` application, verify, uninstall, immutable
version upgrades, retained-version rollback and interrupted-transaction recovery.
The installer uses the standard library; the bridge uses the owner's existing
Hermes interpreter and dependencies. No Cerebro Engine imports or runtime changes
are part of the installer. Config probes/API execution run in private snapshots;
only checked skill/state files and the `skills.auto_load` config leaf are published.

[Release manifest](../../integrations/agent_skill/release.json) pins 22 unchanged
CT-01 files at `996a065272396604915f9fe3375f23b7f5991cad`, release `ct01-996a065`.
Main SKILL.md, references and examples are installed; maintainer scripts are excluded.
The same payload supports personal write-enabled/Timeline and business read-only
bindings. Profile names never determine permissions. Live Cerebro capabilities
and application-side authorization remain authoritative. No bindings, MCP entries,
Graph Protocol, module/workspace data or candidate selectors are changed.

The prepared [acceptance suite](../../integrations/agent_skill/evaluation/SCENARIOS.md)
contains ten requested scenarios, creation/ambiguity variants, expected calls/facts,
forbidden behavior and acceptance criteria. Its executable setup fixtures are
schema-checked and run through actual MCP handlers locally. The blank CSV defines
manual counts/context/time/correctness measurements; it implements no recorder,
Training Lab or training framework.

## Hermes evidence and policy delivery

The source audit uses the existing lab's pinned Hermes source
`d923a5eb487a17c0a68801bba9ef0f56c81040a8` (documented as 0.22.2).
Twelve relevant file hashes are in
[hermes-contract.json](../../integrations/agent_skill/hermes-contract.json).
Relevant pinned primary-source links and exact profile/installation paths are in
the owner guide. A mismatching installed source blocks the installer until reviewed;
actual VM Hermes source compatibility is not assumed or numerically generalized.

Confirmed from source and unmodified selected-function execution:

- `skills_list`/prompt discovery gives metadata, not full operating rules.
  **Discovery alone does not guarantee authorization guidance before writes.**
- Profile `skills.auto_load` renders the main skill into the stable prefix for an
  ordinary session. Main content contains permission fail-fast rules; supporting
  references are exposed as paths and explicitly read as needed.
- Nested `references/modules/*.md` are not auto-indexed as separate skills.
  Initial linked-file listing is shallow, but explicit nested `file_path` works.
- Auto-load is cached per agent lifecycle. Ignored rules, missing skill tools,
  disabled skills, `skip_context_files` children, load errors and project-name
  shadowing can suppress the intended policy. A fresh neutral ordinary CLI session
  and owner-visible prompt evidence are required; alternate surfaces need testing.
- `load_config_readonly` can write Hermes skeleton/backup files. Therefore every
  probe/API call runs against a temporary profile snapshot, never the real home.
- Verification renders only our package. Other skills' inline-shell preprocessing
  is not executed. A temporary home is not an OS sandbox for untrusted Hermes code.

`verify` is a no-model snapshot loader check, not a live MCP permissions check or a
full chat session. Owner commands explicitly include capability checks in both
new profile sessions and synthetic model evaluation before independent acceptance.

## Focused verification executed

```sh
CT02_HERMES_SOURCE="$PWD/.artifacts/ct02/hermes-source" .venv/bin/python -m pytest -q \
  tests/test_agent_skill_install.py tests/test_agent_skill_hermes_contract.py \
  tests/test_agent_skill_acceptance.py
.venv/bin/python -m ruff check integrations/agent_skill tests/test_agent_skill_*.py
.venv/bin/python integrations/agent_skill/install.py --help
git diff --check
```

Local suite: **39 passed**, no failed/skipped tests, one pre-existing AnyIO
`PytestRemovedIn10Warning` about `CallSpec2`. Focused Ruff and CLI parser checks
passed. Markdown link/content and final staged-diff checks passed.

Coverage includes:

- Exact CT-01 payload hashes and identical installed payloads for both scope fixtures.
- Preview with no profile writes, idempotent install/uninstall, preserved unrelated
  skills/model/MCP settings, owner-added auto-load values and absent/empty/preexisting
  setting ownership, upgrade/rollback with previous versions retained.
- Refusal to adopt a foreign skill, changed/unknown files, symlinks/hardlinks,
  unsafe paths, changed content under the same version, and original root/profile
  managed markers before any snapshot/publication.
- Interruptions before archive publication and after config commit/loader failure,
  recovery to prior state, concurrent auto-load refusal and concurrent config
  publication refusal. Real subprocess tests confine synthetic housekeeping to
  the temporary snapshot.
- Unmodified selected pinned upstream function bodies for metadata-only discovery,
  one-time main loading, progressive module content, ignored-rule/no-tool/child
  gates, disabled/malformed auto-load and managed-skill-only probe rendering.
  Dependency seams are explicit: these are not full installed-Hermes tests.
- Real Cerebro MCP fixture creation, full-name match, Timeline hierarchy/context,
  persistent read-only capabilities/denial, Notes-only module denial, field-specific
  validation and Task completion.
  Forbidden calls belong only to the enforcement test harness.

Application regression/full Protocol suites and a fresh application candidate were
not required/run: Engine/MCP/Graph and application delivery payload are untouched;
CT-02 is a separately transferred integration sidecar. Existing local Next selector
SHA-256 stayed `e73f285de00fd28f8f000b2a6d9052cc44bd97fed932ed788be436ab66484738`.
No performance measurements or real model success rates were fabricated.

## Security review and limitations

A focused Security specialist reviewed the installer and tests read-only.
Confirmed findings were fixed and regression-tested: absent-key idempotent recovery,
Hermes housekeeping in the real profile, unrelated skill preprocessing during
verification, and hidden original `.managed` markers after snapshotting. Final
review found no remaining confirmed blocking issues in the reviewed scope and
independently ran the then-current 38 focused tests successfully. A subsequent
local regression also checks nested symlink discovery paths fail closed. No other agents were used.
This review is not independent Hermes/Gemma acceptance or owner acceptance.

Remaining boundaries:

- No complete installed-Hermes process/model run was available locally. Pinned
  source-function tests, synthetic bridge/lifecycle tests and real MCP fixtures
  are reported separately from that unavailable verification.
- Hermes source drift, profile-specific overrides and actual names/grants must be
  checked on the VM by the owner before activation. No profile-name-to-grant inference.
- Hermes may normalize config formatting/comments; private exact-byte backups are
  retained, and unrelated parsed settings are checked before publication.
- Stop sessions/editors during changes. The lock coordinates these installers,
  not arbitrary same-UID editors; observed concurrent edits fail closed. No OS
  isolation, multi-file atomicity or power-loss durability guarantee is claimed.
- Main-skill loading makes guidance available but cannot guarantee model obedience.
  The application continues to enforce authorization regardless of skill behavior.

Owner approval is required for VM installation/activation, future merge/integration
and independent acceptance. The guide gives exact install/verify/uninstall/recover/
rollback commands for `cerebro_next` and `cerebro_mcp`, subject to confirming the
existing profile IDs. No approval was used to modify any actual VM/profile here.
