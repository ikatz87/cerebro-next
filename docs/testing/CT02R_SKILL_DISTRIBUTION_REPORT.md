# CT-02R simple skill distribution

**IMPLEMENTED — documentation-only distribution; focused local checks completed
with the validator environment limitation described below.** No application
change, VM transfer, profile activation or independent model acceptance is claimed.
No additional agents or external reviewers were used.

## Checkpoints

Repository inspection confirmed:

- A6-R2 source: `921d1e1e46af3760f4782cd8e2d2d2db1b7042d1`.
- Selected candidate: `ng-545390c68d24a1c33a0a91dfed9cc215f7a64e52`.
- Application version in `pyproject.toml`: `0.4.28`.
- CT-01 base: `996a065272396604915f9fe3375f23b7f5991cad`.
- Archived CT-02: `f8065759317a5c9d59f2e062dc990da6a6fb0d22`.
- Local archive: `1b505cd705a53a5bae2ebd628f76118bed90aafd`, retained at
  `feature/ct-02-agent-skill-integration`; the remote tracking ref remains at
  `f806575`. The unpublished archive was neither discarded nor rewritten.

Branch: `feature/ct-02r-simple-skill-distribution`, created directly from
CT-01. The previously prepared six-file patch was preserved and applied unchanged.
Its SHA-256 is `12325555325fc39db51928be36eae9b79e7f6bc02f64d5b30693aeac0855455f`.
The original patch/report remain under the ignored local
`.artifacts/ct02r-preparation/` directory. Earlier Git write restrictions were
resolved before creating this branch. The final delivery response records the
actual commit and foreground push outcome; no integration is authorized.

The owner reports successful VM launcher/version/candidate/integrity checks and
both existing workspaces ready, plus manual restoration of a missing public CLI
symlink. CT-02R did not inspect the VM or establish the cause of the missing link;
no attribution to CT-02 is made.

## Delivered changes

[Distribution instructions](../skills/AGENT_SKILL_DISTRIBUTION.md) provide exact
separate SSH/SCP commands, destination, manual transfer checks, explicit instruction
loading and an optional Hermes session example. No script/framework is necessary.

Source: `docs/skills/cerebro-agent/`. Destination:
`/home/ilija/cerebro-agent-skills/ct01-996a065/cerebro-agent/`.
The portable payload is the unchanged main file, references and examples (22 files).
The existing repository-only validator stays in source and is not transferred.
Main operating instructions are explicitly loaded before Cerebro use, followed by
relevant references as needed; discovery alone is insufficient.

Exact changed paths:

- `docs/README.md` (modified index).
- `docs/skills/AGENT_SKILL_DISTRIBUTION.md` (added).
- `docs/testing/CT02R_SKILL_DISTRIBUTION_REPORT.md` (added).
- `docs/testing/ct02r/SCENARIOS.md` (added, adapted host-neutral framing).
- `docs/testing/ct02r/fixtures.json` (added, byte-identical archived fixtures).
- `docs/testing/ct02r/results.csv` (added, byte-identical blank result template).

All ten [scenario rows](ct02r/SCENARIOS.md), including exact prompts, expected
outcomes, forbidden behavior and acceptance criteria, are unchanged from CT-02.
Only surrounding host/loading language and historical test claims were adapted.
No evaluator, recorder, model training or new dependencies were introduced.

## Focused checks

- Checkpoint and clean-tree inspection passed; archived branch/HEAD retained.
- Official skill files matched CT-01 byte for byte. Payload completeness: 22 files;
  relative links: 23 internal links and 21 source-only maintainer links resolve in
  the source checkout. Maintainer source links are intentionally not portable;
  runtime operating instructions/references are local to the copied directory.
- Documented transfer block executed with disposable mocked SSH/SCP: 22 identical
  files at the separate destination, no maintainer scripts, existing destination
  refused. No real remote commands were run.
- Existing CT-01 `audit()` passed: 128 registered operations, matching contract
  digest, inventory and links across 20 Markdown files. Skill frontmatter validator
  passed (`Skill is valid!`). The unadapted validator invocation still reaches its
  20-second timeout (124) in this execution environment. An independent
  standard-library `asyncio.to_thread` example reproduces a wait without Cerebro.
  With idle selector waits bounded to 10 ms in a temporary diagnostic runner, the
  unchanged full validator completes (0): **54 calls, 49 successful, four expected
  rejections and one expected partial write**, discovery counts **128/59/6**.
  All trace assertions execute, including recovery identity and denied-write
  effects. No tool/handler, fixture, expected outcome or assertion is replaced.
  This indicates an environment event-loop wakeup problem; the underlying system
  cause remains unestablished. No application defect or fix is claimed.
- All ten scenario table rows and archived JSON/CSV preservation checked.
- Original patch dry-run/application passed against disposable CT-01 documents
  and then applied to the requested CT-01-based branch. New-document links
  resolved and whitespace checks passed. Only the six documented paths changed.
- Patch scope is documentation only. `copy_to_vm.sh`, delivery scripts, application
  runtime/installer, Engine, MCP and Graph remain exactly as in CT-01. The archive's
  sidecar workflow is not carried onto the requested CT-01-based patch.
- `./copy_to_vm.sh --print` passed and selected the unchanged A6-R2 DIST-1
  `linux-x86_64` bundle, format 4, version `0.4.28`, with sealed manifest SHA-256
  `8283fe6340df6592e1d3dcaf24155e15957bf7cfd49a18037be06d0764b90044`.
  `scripts/next_candidate.py verify` passed for the selected Next candidate,
  manifest SHA-256
  `a8de3ad9d46dd6cf738b73808b0c05b926ba535bfb8d8a5fb5f3cc666729aacf`.
  Both operations were local read-only verification, without VM access.
- Next selector SHA-256 remains
  `e73f285de00fd28f8f000b2a6d9052cc44bd97fed932ed788be436ab66484738`.
  The selected sealed candidate was not rebuilt, selected, modified or transferred.

No full regression or new application candidate was run: there is no application
change, and both are explicitly excluded from this task.

## Reproducing the validator diagnostic

The normal command is unchanged:

```sh
.venv/bin/python -I docs/skills/cerebro-agent/scripts/validate.py
```

For the observed environment only, the temporary diagnostic runner used:

```python
import runpy
import selectors

class TimedSelector(selectors.DefaultSelector):
    def select(self, timeout=None):
        return super().select(0.01 if timeout is None else min(timeout, 0.01))

selectors.DefaultSelector = TimedSelector
runpy.run_path('docs/skills/cerebro-agent/scripts/validate.py', run_name='__main__')
```

It was run with `timeout 20s .venv/bin/python -I` against that temporary file.
This is validation evidence, not part of the distributed skill or an application
runtime change. No diagnostic runner is installed or added to tracked source.

## Remaining limits and approvals

A normal unadapted validator invocation remains environment-limited; the complete
trace results above use the temporary selector diagnostic. Real VM transfer, host
loading and model evaluations remain unexecuted. Explicit loading makes guidance
available but cannot guarantee model obedience; application authorization remains
authoritative. Host-specific manual registration is optional and is not configured
by this patch. No Hermes source/config API/runtime contract is required.

Owner approval is still required before integration/merge or any VM activation.
No production profile or installed application was modified or reinstalled.
