# Learning

Own knowledge concepts, Knowledge Areas, completed sessions, evidence and
explicitly declared learning progress. These are separate facts: concept
existence, evidence, verification and activity do not establish proficiency.

`cerebro_learning_concept_search` accepts query, direct `area_id` and declared
`status`; use concept-list for plain browsing. Exact get uses `concept_id`.
`cerebro_learning_concept_context` gives bounded concept/progress/areas/sessions/
evidence; page only required collections. Area-list returns roots or one
parent's direct children, not a recursive subtree.

Concept create requires `name`, supports stable `request_id` for explicit keyed
recovery. Verification requires `concept_id`, reviewed `expected_revision` and
`verifier`; it records an unauthenticated declaration, not assessment or mastery.
Progress-set uses a documented status only on an explicit request; prefer
`actor_kind: "ai"` for an AI declaration. Do not infer progress from evidence.

Session create requires `title`, timezone-qualified `activity_at`. Evidence create
requires `title`, `evidence_type`, timezone-qualified `occurred_at`; an optional
session does not automatically link its concepts. Membership uses `concept_id`,
`related_type` (area/session/evidence), `related_id`, `add` boolean. These are
Learning-owned links. Deletion/restore uses each kind's set-deleted tool with
required confirmation/version fields; inspect its schema. Do not invent tutors,
quizzes, active timers or assessment operations.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/learning/SKILL.md); its CLI commands do not grant MCP authorization.
