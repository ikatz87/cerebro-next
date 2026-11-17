# Cerebro Learning architecture

Learning stores workspace-local knowledge and learning records. Phase 1 establishes
module installation, identity, database validation and migrations. It does not yet
store concepts or assess knowledge. SQLite and the Python standard library are
sufficient; no service, network, AI model, ORM or additional dependency is required.

## IMPLEMENTED — Phase 1 boundaries

Learning uses Cerebro's existing static module catalog and lifecycle. It adds no
plugin registry, profile discovery mechanism or alternate installation procedure.

| Component | Responsibility |
| --- | --- |
| `cerebro/modules/learning/cli.py` | Typer commands, argument handling and terminal/JSON output |
| `service.py` | Public operations and module-level rules, independent of terminal rendering |
| `storage.py` | Workspace-bound SQLite access, metadata identity and schema/integrity validation |
| `migrations.py` | Ordered schema changes and the migration history contract |
| `models.py` | Data contracts shared by these components |
| `skill.py` | Seed/read editable local Markdown; never execute it |
| `cerebro/modules/catalog/learning/` | Bundled manifest and initial instructions |

Shared `cerebro/core/cli_common.py` supplies the existing JSON argument/error
handling and central workspace selection used by the router and Learning CLI.
This avoids a circular router import and duplicate command error contracts.

These are Python modules with focused functions, not an inheritance hierarchy or
dependency injection framework. CLI code contains no SQL. Storage knows nothing
about terminal layout or AI models. A future caller can use the service without
parsing a terminal table or creating a Typer context.

The command path is:

```text
packaged Cerebro router
  → Learning CLI
  → Learning service
  → Learning storage
  → workspace-local SQLite
```

The installation path is the existing `modules install` operation. It registers a
new workspace only through Cerebro's normal confirmation flow, initializes the
Learning database, and seeds the editable skill. Reinstallation preserves identity,
data and customized instructions, validating/upgrading an older supported database
rather than resetting it.

## IMPLEMENTED — Workspace and lifecycle contracts

The central workspace resolver selects exactly CWD or an explicit `-d` directory.
No ancestor, child, sibling, HOME or previously selected profile is searched.
An unregistered child of a registered workspace is still unregistered.

```text
selected-workspace/
  .cerebro/
    profile.json
    learning/
      learning.sqlite3
      skills/
        skill.md
    modules/
      learning/
        module.json
        module.py
```

The installed `module.py` is an inert lifecycle snapshot. The CLI executes packaged
code, never Python supplied by an editable workspace. Module removal disables the
module and preserves its database, registration and editable Markdown. It is not a
data purge.

Database identity binds the Learning database to the selected registration's
profile UUID, canonical workspace path and OS owner. Copying a database into another
workspace is not an import operation and is rejected. The private workspace
directory, file checks and cooperating workspace lock follow existing Cerebro
mechanisms. Directory binding prevents accidental data mixing; it is not a security
sandbox against a malicious process with the same filesystem access or Unix UID.

The legacy Contacts flat database migration remains specific to Contacts. A
Contacts database cannot make Learning appear initialized or installed.

## IMPLEMENTED — Commands and errors

```bash
cerebro modules list --json
cerebro modules install learning --yes
cerebro learning --help
cerebro learning status
cerebro learning status --json
cerebro learning -d /path/to/workspace status --json
cerebro learning skill
```

Installation initializes storage; there is no separate `learning init` procedure.
Status verifies the selected installation, schema version, migration ledger and
SQLite integrity. It does not create, upgrade or repair a database. Run explicit
module installation again to perform a supported schema upgrade.

Structured success and error output follows Cerebro conventions. Errors use
`status: "error"`, a stable `code`, human-readable `error`/`message`, stderr and a
nonzero exit status. Unsupported schemas and mismatched identities fail without
resetting user data. CLI argument errors must follow the same JSON error envelope.
The successful `status --json` contract is:

```json
{
  "status": "success",
  "module": "learning",
  "available": true,
  "initialized": true,
  "database_id": "7ec3f342-6136-417e-9ae4-cfe33f37d95b",
  "profile_id": "a7ddf795-1405-442d-8174-03e982745e6a",
  "database": "/path/to/workspace/.cerebro/learning/learning.sqlite3",
  "schema_version": 1,
  "supported_schema_version": 1,
  "migrations_valid": true,
  "integrity": "ok"
}
```

UUIDs and the database path above are illustrative. Failed checks produce an error
envelope and exit 1 rather than a misleading successful status with valid flags.
The installed skill and tests carry this same public contract.

`learning skill` reads the current UTF-8 Markdown on every call. Users can edit
`.cerebro/learning/skills/skill.md`; reinstalling must not replace customization.
Guidance cannot create commands that do not exist. Agents use public CLI operations
and must not alter the database directly.

## IMPLEMENTED — Schema maintenance

Only database identity and migration history exist in schema v1. The complete
contract is in [DATABASE_DESIGN.md](DATABASE_DESIGN.md). Every SQLite connection
enables foreign keys. Migration numbers, names and SQL checksums establish an exact
applied prefix; an unsupported newer schema is rejected before schema writes.
Related changes and initial identity binding are transactional.

Migration 1 is additive initialization. Future risky migrations must have a verified
private SQLite backup before schema changes. No current domain migration, automatic
repair or downgrade is implied by this foundation.

## PLANNED — Adding the first knowledge features

Phase 2 adds domains, concepts and their normalized membership relation through a
new numbered migration. Add storage queries first, service validation/transactions
next, then CLI commands and skill instructions. Keep identifiers stable when names
or hierarchy change. Extend the existing module rather than creating a parallel
subsystem.

Each feature must define its contract, integrity constraints and acceptance cases.
It must test migration from a real prior schema, rollback, invalid inputs and
independent workspaces. Future domain operations must not require an AI model.

Assessments, evidence, activities and current knowledge state have distinct
responsibilities. The schema proposal deliberately separates them; adding one
must not force unrelated records to become polymorphic JSON objects.

## PLANNED — Optional AI and search

AI will be an optional consumer/producer of explicit service operations. It must
not bypass validation or become a required storage dependency. Embeddings are
rebuildable derived indexes linked to stable source IDs and content revisions.
The SQLite database remains authoritative if a model or vector backend is absent.
The proposed backend boundary and rebuilding rules are documented separately in
[DATABASE_DESIGN.md](DATABASE_DESIGN.md#planned--embeddings-and-semantic-search).

No embedding adapter, vector interface, model client or semantic search operation
is implemented in Phase 1.

## Decision record

- Reuse the existing catalog, resolver and lifecycle to retain installation and
  profile behavior; generalize only concrete Contacts-only assumptions affecting
  a second module.
- Use separate small Python modules because the responsibilities differ, without
  introducing a generic framework.
- Use UUID4 identities for durable Learning entities; names and paths remain
  mutable presentation attributes.
- Begin with two infrastructure tables because domain requirements belong to
  later phases; document their boundaries before adding schema.
- Keep upgrades explicit and status observational, so an inspection command cannot
  silently migrate user data.
- Keep SQLite authoritative and derived search data disposable, allowing future
  search backend changes without rewriting knowledge records.
