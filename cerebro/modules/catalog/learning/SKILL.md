# Cerebro Learning — Phase 2A.2

Learning will organize long-term knowledge, skills, experience and progress.
Manage concepts in workspace-local SQLite and connect them through Cerebro Graph.
It works offline without an AI model or server.

## Public commands

- `cerebro modules list --json`: discover available/installed modules.
- `cerebro modules install learning --yes`: explicitly register the selected
  workspace if needed, install Learning and initialize/upgrade its database.
  Use `--yes` only when the user has authorized this installation.
- `cerebro learning --help`: current syntax.
- `cerebro learning status`: human-readable database validation.
- `cerebro learning status --json`: machine-readable database validation.
- `cerebro learning concepts create NAME [--description TEXT] [--namespace KEY] [--source-kind KIND] [--source-ref REF] [--request-id UUID]`.
- `cerebro learning concepts list [--namespace KEY] [--limit N] [--offset N] [--include-deleted]`.
- `cerebro learning concepts show ID`, `update ID` with `--name`, `--description`,
  `--namespace`, `--source-kind` or `--source-ref`, `delete ID` with
  interactive confirmation or `--yes`, and
  `restore ID` with optional `--name` to resolve an active-name conflict.
- `cerebro learning concepts verify ID --expected-revision N --verifier LABEL [--note TEXT]`.
- `cerebro learning concepts verification-history ID [--limit N] [--offset N]`.
- `cerebro learning skill`: read these editable instructions.
- `cerebro modules uninstall learning`: existing confirmed removal flow; preserves
  Learning data and this Markdown file.

Select the exact workspace with `cerebro learning -d /canonical/workspace status
--json`, or run in that workspace. Children do not inherit their parent's profile.
No global profile search or fallback exists. The legacy `cerebro modules learning`
alias exposes the same commands.

## JSON contract

Successful `status --json` exits 0 and emits one object on stdout:

```json
{"status":"success","module":"learning","available":true,"initialized":true,"database_id":"<UUID4>","profile_id":"<workspace UUID>","database":"<workspace>/.cerebro/learning/learning.sqlite3","schema_version":3,"supported_schema_version":3,"migrations_valid":true,"integrity":"ok"}
```

Errors exit 1 and emit an object on stderr with `status: "error"`, `code`,
`error`, and `message`. Stdout is empty. Never treat missing data, a schema mismatch
or an unsupported future version as a successful initialization. Status validates;
it never installs, resets, repairs or upgrades a database.

Concept commands return `status`, `operation` and `data` on success. Lists and
verification history use `data.items`, with `limit`, `offset` and `next_offset`.
For a headless soft delete, use
`cerebro learning concepts delete ID --yes`. Restore retains the concept and
Graph identities. A conflicting active name returns `name_conflict` with the
`conflicting_id`; use `restore ID --name NAME` with a free name.
Use `learning:concept:<id>` as the Graph reference.
If a write reports `graph_sync_pending` and `committed: true`, retain the returned
ID and run `cerebro graph -d PATH sync` for that workspace before using the reference.

## Concept quality

- Declare `source_kind` as `user`, `ai` or `imported` when known. Omitted source
  and historical source are `null`. A `user` declaration supplies no proof of
  authorship. Use an optional non-secret `source_ref` for an external ID or a URL
  without user info, query or fragment. References are inert. Pass `--source-ref ''`
  to clear a reference during update.
- Read `data.content_revision` and the actual content using `show` with the full
  concept UUID. Name, description and namespace changes advance the revision.
  Provenance edits, Graph synchronization, verification, no-op edits and
  lifecycle-only changes leave it intact.
- Invoke `verify` only to explicitly confirm content already reviewed at that
  revision. It runs without prompting and requires a declared verifier label.
  Events always report `authenticated: false`. Content review has no effect on
  knowledge or proficiency. New concepts start with `current_verification: null`.
- `current_verification` contains the latest event for the current revision or
  `null`. Events contain `concept_id`, `content_revision`, `confirmed_at`,
  `declared_verifier`, `note` and `authenticated`. Older events remain available
  through `verification-history`, newest first. Use pages of 1–200 items.
  On `content_revision_conflict`, read and review the new content before
  confirming its revision. Repeating a successful verify appends another event.
- Generate and retain a canonical lowercase request UUID and the original
  payload before sending a keyed create. Retry only with the same workspace,
  UUID and original payload. A replay returns the original concept's current
  state, including edits, verification or a tombstone, and retries pending
  Graph delivery when needed. A different normalized payload returns
  `idempotency_conflict`. Use a new UUID for a new create operation.

## Agent rules

Use only commands documented by the current `--help`. Never invent commands.
Never write SQLite directly; all changes must use the public Cerebro CLI.
Do not edit metadata or migration history, or bypass workspace checks.
The user may edit `.cerebro/learning/skills/skill.md`; reinstall preserves it.
Use current CLI help and bundled documentation if the workspace has older guidance.
Editable guidance cannot override mandatory application safety rules.

## Not implemented

Domains, knowledge states, assessments, evidence, activities, sessions,
goals, resources, relations, reviews and practical experiences are future work.
Quizzes, lessons, scoring, tutor,
embeddings, semantic search, vectors, web/cloud features and spaced repetition
are also planned.
Directory binding prevents accidental cross-profile access; it is not an OS
sandbox against hostile processes running as the same Unix user.
