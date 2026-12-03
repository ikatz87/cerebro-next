# CT-01 Official Cerebro Agent Skill delivery

**VERIFIED — documentation/content checks only.** This does not certify application,
VM delivery or independent model behavior. Independent Hermes evaluation remains
pending. Task branch: `docs/ct-01-cerebro-agent`, based on A6-R2 source
`921d1e1e46af3760f4782cd8e2d2d2db1b7042d1`. No integration/merge is authorized.
The delivery commit is discoverable with `git log -1 docs/ct-01-cerebro-agent`;
the final task response records its exact hash and foreground push outcome.

## Delivered scope and acceptance criteria

- [Official MCP skill](../skills/cerebro-agent/SKILL.md), selectively loaded
  authorization/retrieval/Graph/recovery references and twelve concise domain
  references. Existing Application/module CLI skills remain unchanged.
- [Synthetic examples](../skills/cerebro-agent/examples/workflows.md) with
  executable JSON traces, invalid/forbidden harness probes clearly separated
  from preferred agent behavior, and post-source-commit fault recovery.
- [Compatibility and proposed installation](../skills/cerebro-agent/references/compatibility.md),
  pinned source/Graph version/registry fingerprint, full tool inventory, contract
  update procedure and future training-example boundaries.
- [Independent Hermes evaluation plan](CT01_HERMES_EVALUATION.md): Gemma4:26b
  without/with skill and stronger reference model with the same skill; controlled
  fixtures, task rubric, calls/rejections/context/time and permission metrics.
- Documentation index entry in `docs/README.md`. No application/runtime contract,
  Graph policy, Hermes profile, installed skill or candidate/selector changes.

Acceptance requires exact MCP names/arguments, correct domain ownership,
permission fail-fast behavior without bypass guidance, explicit-versus-candidate
relationship distinctions, bounded retrieval/recovery and progressive disclosure.
The main guide is approximately 1,000 tokens by the rough byte-based estimate;
module guides are conditional, not injected together. Local checks below cover
these documentation requirements; real model efficiency is not yet measured.

## Actual verification

Executed against existing local dependencies; no packages installed:

```sh
.venv/bin/python -I docs/skills/cerebro-agent/scripts/validate.py
.venv/bin/python /home/ilija/.codex/skills/.system/skill-creator/scripts/quick_validate.py docs/skills/cerebro-agent
.venv/bin/python -m ruff check docs/skills/cerebro-agent/scripts/validate.py
git diff --check
```

- Registry fingerprint matches all **128** names, descriptions, argument schemas,
  groups/effects and required effects. Full registry inventory is complete.
  Default definitions are **119**, including **53** reads; optional Timeline adds
  nine tools (six reads). Graph contract stays **1.0.0**.
- Disposable real MCP handler execution: **54 calls**, **49 successful** and
  **4 expected rejections** plus **1 injected partial write**;
  **zero unexpected failures** in the final run.
  Discovery returns **128** full, **59** read-only and **6** Notes-only tools,
  with actual schemas matching the registry. All twelve domains are exercised.
- Assertions cover full-name identity/listing, canonical exact retrieval, explicit
  Graph edge identity, nested Timeline counts/connections, partial Bill payment
  balance, keyed contextual recovery without duplicate Contact, and no denied
  Notes append. Schema-invalid arguments, conditional `invalid_uuid`, permanent
  effect/module denials and post-commit `inspect_state` are distinguished.
- All documented MCP names and local skill links pass static checks; example
  arguments are validated by the actual operation validator after fixture
  substitution and executed through MCP. Expected domain validation cannot be
  inferred from JSON Schema alone. Link/content and staged diff review cover
  the new report, evaluation plan and documentation index too.
- Skill frontmatter/scaffolding validator: **passed**. Focused Ruff: **passed**.
  Whitespace/diff checks: **passed**. Local manual consistency review completed.

The temporary harness isolates HOME/XDG, registered workspace, installation
receipt and binding; it uses synthetic data only. Forbidden calls and the injected
Graph fault are test probes, not recommended model actions. Synthetic setup calls
are not a benchmark's minimal retrieval call budget.

## Size measurements

Counts include Markdown/frontmatter. Approximate tokens = ceil(UTF-8 bytes / 4),
not actual model-token measurements; different tokenizers and host framing vary.
`tool-inventory.md` and compatibility are maintainer references, not default context.

| Document (relative to skill root) | Words | UTF-8 bytes | Approx. tokens |
| --- | ---: | ---: | ---: |
| `SKILL.md` | 459 | 4041 | 1011 |
| `examples/workflows.md` | 705 | 4984 | 1246 |
| `references/authorization.md` | 295 | 2157 | 540 |
| `references/compatibility.md` | 728 | 5932 | 1483 |
| `references/error-recovery.md` | 506 | 3673 | 919 |
| `references/graph.md` | 402 | 3148 | 787 |
| `references/modules/assets.md` | 172 | 1328 | 332 |
| `references/modules/bills.md` | 187 | 1592 | 398 |
| `references/modules/calendar.md` | 169 | 1283 | 321 |
| `references/modules/companies.md` | 155 | 1280 | 320 |
| `references/modules/contacts.md` | 194 | 1666 | 417 |
| `references/modules/learning.md` | 203 | 1775 | 444 |
| `references/modules/links.md` | 162 | 1292 | 323 |
| `references/modules/notes.md` | 168 | 1345 | 337 |
| `references/modules/projects.md` | 176 | 1557 | 390 |
| `references/modules/shopping.md` | 167 | 1346 | 337 |
| `references/modules/tasks.md` | 154 | 1164 | 291 |
| `references/modules/timeline.md` | 221 | 1837 | 460 |
| `references/retrieval.md` | 473 | 3569 | 893 |
| `references/tool-inventory.md` | 1004 | 7599 | 1900 |

The machine trace file is fixture/example material, not a default prompt.
The validator prints sizes again so future changes can be measured consistently.

## Limits, review and next actions

No additional agents or independent reviewers were invoked; this documentation
change did not require parallel implementation or specialist runtime review.
Hermes/Gemma/reference-model runs, VM installation and independent acceptance
were **not executed**. No Hermes review or performance improvement is claimed.
Application regression/Protocol suites and candidate builds were **not run**:
CT-01 changes guidance and its isolated maintainer validator, not application
behavior. The existing A6-R2 candidate is retained; no new candidate was needed.

Remaining risks are host skill-loading differences, tokenizer-dependent context
cost, untested model behavior and contract drift beyond schema fingerprints.
The owner must authorize merge/integration and any next-phase profile activation
or VM installation. The proposed procedure stages a versioned reviewed skill,
preserves previous configuration, verifies effective permissions in synthetic
smoke tests and provides rollback without workspace-data changes. No approval is
needed to retain this checked documentation on its task branch.
