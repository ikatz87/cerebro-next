# Compatibility, maintenance and safe installation

Maintainer/training-author reference; do not load for ordinary record retrieval.

## Contract baseline

The directory handoff below is a historical snapshot. UX009 changes Contacts
operations and descriptions. Use live discovery and the [Contacts guide](modules/contacts.md).
The historical counts and digest do not certify the UX009 registry.

The directory handoff's base commit, Graph Protocol version and registry digest
are recorded in [contract.json](contract.json). The sealed candidate manifest
identifies the final source commit. Graph Protocol remains **1.0.0**.
The registry digest covers names, descriptions, schemas, groups, effects,
required effects and statically required endpoint modules. Domain handlers
also check dynamic endpoints and lifecycle.

The historical registry contained 145 tools, including 67 reads. The
[draft inventory](tool-inventory.md) adds three reads and nine writes for UX009.
The pinned CT-01 validator will report drift until an independent semantic
review establishes the new registry fingerprint. Actual
MCP discovery uses the active workspace, binding selection and effects. A branch
requires both Companies and Places. A historical all grant retains its original
module keys. The legacy native bridge keeps its 95 definitions and revisions.

Repository sources for auditing (these paths are not required on an agent host):

- [MCP composition](../../../../cerebro/integrations/mcp_registry.py),
  [binding enforcement/server](../../../../cerebro/integrations/mcp_server.py),
  [public operations and errors](../../../../cerebro/application/operations.py).
- [Protocol 1.0.0](../../../graph/PROTOCOL_V1.md) and
  [domain contracts/navigation](../../../README.md).
- [A6-R2 investigation](../../../testing/A6_R2_STABILIZATION_INVESTIGATION.md) and
  [implementation](../../../testing/A6_R2_STABILIZATION_IMPLEMENTATION.md).
- Existing [CLI Application Skill](../../../../cerebro/skills/application.md) and
  packaged module skills linked from each module reference. Their CLI setup and
  recovery commands require owner administration and never bypass MCP rules.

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
fixtures, exercises the synthetic domain traces and removes those synthetic fixtures on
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
