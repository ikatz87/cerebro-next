# NG5 native tool inventory

The production registry contains 50 tools in three independently selectable groups.
Tool names use `cerebro_<group>_` followed by the exact suffix shown below.
Use the [JSON transport](testing/NG4_HERMES.md#json-transport) to discover the
active JSON Schemas, descriptions, effects, and definition revisions. See
[Hermes binding](testing/NG5_HERMES.md) for profile configuration.

| Group | Operations with read effect | Operations with write effect |
| --- | --- | --- |
| Notes | `get`, `search` | `create`, `update` |
| Learning areas | `area_get`, `area_list` | `area_create`, `area_update`, `area_move`, `area_set_deleted` |
| Learning concepts | `concept_get`, `concept_list`, `concept_search`, `concept_context`, `verification_history` | `concept_create`, `concept_update`, `concept_set_deleted`, `concept_verify` |
| Learning progress | `progress_get`, `progress_history` | `progress_set` |
| Learning sessions | `session_get`, `session_list` | `session_create`, `session_update`, `session_set_deleted` |
| Learning evidence | `evidence_get`, `evidence_list` | `evidence_create`, `evidence_update`, `evidence_set_deleted` |
| Learning membership | `linked_concepts` | `set_membership` |
| Projects | `get`, `search`, `overview`, `context` | `create`, `update`, `lifecycle` |
| Projects records | `record_get`, `record_search`, `record_history`, `record_revision_get`, `record_rollback_preview` | `record_create`, `record_update`, `record_lifecycle`, `record_rollback` |

## Coverage and design

- Learning covers the Knowledge Area hierarchy and classification, literal
  and filtered concept search, concept context and related collection counts,
  sessions, evidence, direct memberships, declared progress, verification
  history, and domain Trash/restore workflows. Concept content verification takes
  the reviewed content revision. Moving a Learning record to Trash requires
  explicit confirmation and uses a reviewed version for areas and concepts. Declared authorship and verification remain
  declarations in the existing domain model.
- Projects covers project metadata, recent records, filters, summaries and
  statistics via `overview`, context with a character budget, and
  revision history with preview and explicitly authorized rollback. The typed
  record schema covers decision, rationale, problem, solution, command,
  reference, milestone, constraint, and finding. Commands and path references
  are stored as data. Recent records use `record_search` without a query.
- Search returns candidates and their canonical IDs. Read and write operations
  that target a record take its ID. A duplicate project name can return several
  IDs, so callers must identify the intended candidate before updating.
  Reads use existing read paths. An absent module or record stays absent.
- Responses use the shared `status`, `data`, and `error` envelope. The
  operator's launcher fixes the workspace and applies the effect grant before
  the handler runs. Write calls are attempted once. For
  `committed_pending_sync`, inspect the committed identity and Graph before
  taking another action. For `commit_unknown`, check workspace state before
  attempting any further write.
- CLI aliases, skills, module installation and upgrades, database or Graph
  administration, filesystem recovery, and diagnostic probes remain operator
  operations. Learning installation status is an infrastructure diagnostic.
  Concept context provides the existing domain summary; a workspace-wide
  Learning aggregate is outside the existing public domain queries. The tools
  do not shell out to run stored commands or load local artifacts.
