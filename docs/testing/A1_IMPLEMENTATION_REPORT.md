# A1 local implementation evidence

Status: **IMPLEMENTED / LOCAL VERIFIED — INDEPENDENT ACCEPTANCE DEFERRED**.
Owner authorized integration of `d3d370b8c165096f8b10eab559525bfab4f3dc28`
into develop on 2026-12-01 based on local verification. Independent VM and Hermes
acceptance is deferred to consolidated pre-Alpha acceptance.
Baseline: `develop` at `d1f70ceb6c7386d18d8a952bf99d76b5ca12a31f`.
Task branch: `feature/a1-multi-workspace`. No subagents or external reviewer.
No Hermes independent review is claimed. No full regression suite is required/run.

[A1 usage and exact implementation contracts](../WORKSPACES_A1.md) document names,
XDG paths, selectors, compatibility entry points, atomicity and retry. The frozen
[ARCH-1 acceptance gate](../ARCH1_BASELINE.md#focused-a1-acceptance-criteria) remains
the requirement source; its historical A0 phase table retains its original scope.

## Changes

- `core/workspaces.py`: persistent registry, validated name/UUID/root mapping,
  bounded directory locks, atomic activation, registration and read-only discovery.
- `core/workspace_cli.py`, `cli_common.py`, `main_router.py`, `next_cli.py`: additive
  management commands, CLI selection, per-operation pinning and destructive
  confirmation identity; preserve domain result envelopes and legacy recovery.
- `profiles.py`: classify deeply nested malformed JSON safely and fsync newly
  published registration. No domain schemas or Graph Protocol changes.
- `next_candidate.py`: explicit clean task-branch build option, requiring develop
  ancestry and existing provenance. Default develop-only behavior is retained.
  This is necessary to deliver the requested candidate without unauthorized merge.
- Usage, roadmap and bundled tester context describe the actual A1 boundary.

## Focused checks

The focused pytest selection covers workspace registry/CLI/help/isolation/recovery,
Next CLI/backup/candidate/installation, module lifecycle/catalog, MCP, Native Tools,
Hermes bridge, uninstall confirmation and Graph Protocol v1 compatibility. It does
not run unrelated domain regression suites. Actual command output is retained
locally in `.artifacts/a1/targeted-tests.log`: **586 passed**, one existing
AnyIO/Pytest deprecation warning. After the final registry/status refinements,
**39 registry tests passed** (`.artifacts/a1/registry-final.log`), including the
new check preventing unrelated-workspace access. The selections overlap. Ruff
passed for every changed Python file; whitespace and ten-document local link
checks passed. No tests were skipped in these runs.

| A1 criterion | Local coverage |
| --- | --- |
| One installation, two independent workspaces | Real offline candidate installation and installed launcher smoke outside checkout; parallel explicit Notes writes, separate data and UUIDs |
| Names, UUID, root and metadata | Default/custom locations; case-insensitive uniqueness; reject UUID-like names, selector conflicts, root aliases and duplicate identities; preserve legacy UUID spelling and compatible root/extra metadata |
| Consent | Create/register decline and EOF have no registration/state writes; existing every-module consent cases retained |
| Selection/activation | Name/UUID/directory; exact registered CWD before active state; activation across subprocesses; nested CWD behavior; operation pinning |
| Invalid selection and safe retry | Invalid/moved/unsafe profiles and registry; no fallback; injected replacement/fsync failure, rollback and retry without UUID regeneration; bounded lock contention; parallel registry writes |
| CLI compatibility | Existing domain/alias/capability/JSON comparisons and help; Notes CRUD; skills; backup/restore including missing legacy managed root; selected workspace/UUID in destructive prompts |
| Integrations | Managed startup remains bound to original destinations/grants despite active/CWD changes; real MCP stdio, Native Tools and Hermes bridge tests; no new bindings/configuration |
| Delivery | Committed snapshot, offline build, complete tester context, expected digest verification, selected candidate and copy preview; disposable install retry/uninstall preservation |

Ruff checks all changed Python files; `git diff --check` checks whitespace. Local
content checks validate changed Markdown links and bundled tester context. No
production services, personal databases, global packages or VM paths are used.

Initial checks found stale expectations for the already existing `context` command
and Timeline module/group inventory. Representative failures were reproduced from
an untouched `git archive d1f70ce` snapshot. Tests now enumerate the actual existing
catalog and groups; no production inventory or Hermes configuration changed to
make those tests pass. The mocked uninstall test now supplies registration identity
and asserts its presence in the confirmation.

## Delivery and limits

The exact source commit, candidate ID and SHA-256 are available from the local
`next_candidate.py verify` output and the sealed bundle's `candidate.json` /
`SHA256SUMS`. Post-build local evidence is kept outside the committed snapshot in
`.artifacts/a1/build.json` and `.artifacts/a1/installed-smoke.json`, avoiding a
self-referential candidate identity or modifying a sealed bundle. The final task
report records commit, candidate, digest and foreground GitHub push outcome.

Independent VM/model acceptance has not been performed. Owner authorized develop integration; neither tests nor a push establish
independent acceptance. A2–A6, production module initialization, persistent MCP
bindings, Hermes configuration and installer consolidation are excluded.

Local registration and registry publication cannot form one cross-filesystem
transaction. After interrupted creation, repeat explicit register on the retained
root; its UUID remains unchanged. If both registry publication and rollback fail,
the explicit recovery-required error must be investigated before retry. No
workspace data is automatically deleted or repaired. Same-UID processes are not
security-isolated. Full power-loss durability and manual VM acceptance remain
outside the local test evidence.
