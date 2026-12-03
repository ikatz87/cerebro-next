# Compatibility, maintenance and safe installation

Maintainer/training-author reference; do not load for ordinary record retrieval.

## Contract baseline

The exact application source commit, Graph Protocol version and registry digest
are recorded in [contract.json](contract.json). This is a CT-01 documentation
revision against A6-R2 source `921d1e1e46af3760f4782cd8e2d2d2db1b7042d1`.
Graph Protocol is **1.0.0**. MCP has no separate application tool-contract semantic
version; `CT-01/A6-R2` is this skill's compatibility label, not an invented server
version. The SHA-256 pins all registered names, descriptions, schemas, groups,
effects and required effects. It does not fingerprint every handler behavior.

The [128-tool inventory](tool-inventory.md) includes optional Timeline. Default
fully granted discovery is 119 read/write or 53 read-only; with Timeline it is
128 or 59. Partial grants and availability produce smaller sets. The live MCP
registry is authoritative, not a historical Native count or installed CLI skill.
No model-specific prompt, training framework, dataset system, session recording,
Training Agent or Training Lab is part of this skill.

Repository sources for auditing (these paths are not required on an agent host):

- [MCP composition](../../../../cerebro/integrations/mcp_registry.py),
  [binding enforcement/server](../../../../cerebro/integrations/mcp_server.py),
  [public operations and errors](../../../../cerebro/application/operations.py).
- [Protocol 1.0.0](../../../graph/PROTOCOL_V1.md) and
  [domain contracts/navigation](../../../README.md).
- [A6-R2 investigation](../../../testing/A6_R2_STABILIZATION_INVESTIGATION.md) and
  [implementation](../../../testing/A6_R2_STABILIZATION_IMPLEMENTATION.md).
- Existing [CLI Application Skill](../../../../cerebro/skills/application.md) and
  packaged module skills linked from each module reference. They remain unchanged;
  their CLI setup/recovery commands are owner administration, not MCP bypasses.

## Updating after a contract change

1. Identify the exact source revision and changed MCP registrations, descriptions,
   conditional validation, effects, endpoint scope and response semantics. Inspect
   all affected domain ownership/public contracts, not only JSON Schema.
2. Compare live `tools/list` under full, read-only and affected partial bindings.
   A changed count or digest requires review; never merely bless a new digest.
3. Update only affected module/recovery guidance and synthetic traces. Preserve
   progressive disclosure and hard stop behavior. Verify any example payload
   against `Operation.validate` plus real MCP execution in disposable workspaces.
4. Update the inventory, source commit and contract digest after semantic review.
   The deterministic digest algorithm is specified in `contract.json` and the
   [validator](../scripts/validate.py). Run the validator and skill frontmatter
   checks, link/diff review and focused fault/denial checks. Record actual results.
5. Version/review the documentation change. Re-evaluate affected Hermes scenarios
   before independent acceptance; never infer model improvement from schema tests.

Run from the source checkout with existing local dependencies:

```sh
.venv/bin/python -I docs/skills/cerebro-agent/scripts/validate.py
```

This maintainer helper requires the repository, Git and existing MCP dependencies;
it does not install the skill. It creates temporary HOME/XDG/workspace/installation
fixtures, exercises all twelve domains and removes those synthetic fixtures on
exit. It reads no VM/profile paths. The deliberately forbidden probes and injected
link fault belong only to the test harness. Output reports schema compatibility,
trace assertions and approximate document sizes. UTF-8 bytes divided by four is a
rough size estimate, not measured Gemma or reference-model tokens.

## Proposed installation in the next phase (not performed)

The owner first chooses an agent host/profile and confirms the desired MCP
binding/grants. Verify its application revision against this compatibility
baseline; schema match alone does not prove behavior or authorization acceptance.
Back up the existing skill configuration and preserve unrelated skills/profiles.
Stage a reviewed, versioned copy of `SKILL.md`, `references/` and `examples/` in
the host's supported skill location. Do not overwrite an existing skill silently;
exclude maintainer scripts if the deployment host does not need repository audits.
The entrypoint and behavioral references must remain reachable by relative paths.
Repository-only links in maintainer notes need not be loaded by operating agents.

Have the owner review the staged change, then explicitly authorize activation and
restart/reload using the host's documented procedure. Use a disposable workspace
and least necessary grants for smoke tests. Confirm the host loads the entrypoint
and only relevant references, and that a read-only request stops without writes.
Do not install modules, alter bindings or modify Hermes profiles implicitly.
Retain the previous skill version for rollback. Rollback restores skill selection;
it must not delete workspace data or change authorization. CT-01 does not install
anything on the VM, rebuild an application candidate or authorize deployment.

## Future independent training use

Use this skill as behavioral reference, its trace cases as synthetic seeds and
live tool results as evidence. Resolve fixture variables to actual returned
identities; retain correct/incorrect distinctions and fault conditions. Separate
application correctness, expected refusal, partial completion and model task
success. New examples must be independently executed/verified before labeling;
never treat a narrative expected outcome as an observed result. Keep generated
datasets and session infrastructure outside this skill. See the
[Hermes evaluation plan](../../../testing/CT01_HERMES_EVALUATION.md).
