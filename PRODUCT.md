# Cerebro product and design

## Approved architecture evolution

[ARCH-1](docs/ARCH1_BASELINE.md) is the owner-approved **FROZEN IMPLEMENTATION BASELINE**:
one shared installation, multiple independent workspaces, explicit registration/
selection/activation, persistent authorized MCP bindings and default authorized
initialization of accepted production modules. Public domain CLI contracts,
standalone CLI usage, Graph Protocol 1.0.0 and DIST-1 recovery guarantees remain
preserved. Timeline is available but excluded from the default set pending
completion/acceptance; Hermes Native Tools remains frozen. A0 is documentation
only, **VERIFIED / COMPLETED**. [A1 workspace management](docs/WORKSPACES_A1.md)
is integrated with local verification; independent acceptance is deferred. A2
production initialization and module enable/disable are integrated with owner authorization
([lifecycle contract](docs/WORKSPACES_A2.md)). A3 [persistent MCP bindings](docs/WORKSPACES_A3.md)
are implemented on a task branch with local verification; A3 integration requires
owner authorization. Independent acceptance remains deferred for A1–A3 until
consolidated pre-Alpha acceptance. A4–A6 remain unimplemented.

## Timeline history in UX010 (1.0.0a5 source)

Timeline and Branch overview, events and context include substructure unless
direct scope is selected. Event scope selects one Event. A complete response
covers the requested sections from their current cursors. It excludes earlier
skipped rows. Explicit continuations preserve order, scope and bounds. Context
offsets affect only relationships. Limited connections have an unknown count
and leave authorized structure and history available. Historical writes reject
future facts. Inclusive query bounds may lie in the future.

An explicitly requested single placement correction within one Timeline is
an ordinary write with a fresh revision. Record and Graph identities persist.
Existing authority, lifecycle, Mutation and Recovery rules continue to apply.
See the [Timeline walkthrough](docs/user-guide/TIMELINE.sr.md).

## Purpose and architecture

Cerebro is a local Linux CLI data engine for AI agents, initially Hermes, and
human operators. The agent interprets requests; Cerebro routes commands to
predefined optional modules; each module owns validation, domain logic, schema,
CLI operational instructions, and profile-local SQL storage. Structured records belong in databases,
not Markdown. Agents must request missing required data, never invent it.
Cerebro supplies reliable local tools and structured memory to personal and household AI assistants; it does not require an AI model for direct usage.

The installable application works outside the source checkout without a daemon
or systemd. Bundled modules are statically registered; a release may add modules
without a remote registry. Workspace code snapshots and Skills are managed
artifacts, never dynamically imported executable profile code. The packaged CLI
ignores legacy dynamic Skill discovery; the old direct-script wrapper retains
legacy behavior. Do not introduce a web service, generic plugin framework, or
unrelated domain modules into this scope.

Delivery order was installable CLI → profile/module lifecycle → Contacts → Skill
integration, with minimal SQLite Contacts included in the lifecycle test slice.
Current implementation and acceptance status belong in ROADMAP.md; command and
configuration reference belongs in README.md. The reminder-first proposal and
HERMES_HOME-only profile targeting were superseded.

## AI-Native record discovery

Universal search queries installed modules for compact, deterministic matches.
Each hit carries an owning record reference for universal retrieval. Modules
declare search and reader hooks independently of Graph participation. The
selected workspace and owner lifecycle rules govern access. Graph context
provides recorded associations for supported identities. See the
[architecture and acceptance criteria](docs/AI_NATIVE_ARCHITECTURE.md).

## Universal Module Protocol (0.4.5)

Graph Protocol 1.0.0 versions the public integration contract independently of
Engine and database schema versions. Modules explicitly register trusted code,
declare entity types and capabilities, and retain domain ownership. The small
public SDK reuses existing snapshots, resolvers, outbox delivery and recovery.
Infrastructure-only modules require no fabricated nodes. See the authoritative
[protocol](docs/graph/PROTOCOL_V1.md) and [authoring guide](docs/modules/MODULE_AUTHORING.md).
The contract remains a release candidate until independent acceptance is complete.

## Graph integrity and recovery (0.4.4)

Explicit maintenance separates SQLite structure, Graph invariants and agreement
with authoritative modules. Read-only diagnostics never migrate or acknowledge
outbox events. Authorized safe repair creates backups and preserves identities
and relationships; ambiguous missing source entities require manual investigation.
Independent database commits are recoverable, never claimed atomic. See
[Integrity](docs/graph/INTEGRITY.md) and [Recovery](docs/graph/RECOVERY.md).

Every ordinary delete of a persistent Graph participant means soft delete.
Trash retention is indefinite; restore reuses original identities. Permanent
purge is disabled. Its future human-authorized administrative boundary is
[proposed only](docs/graph/PURGE_DESIGN.md); CLI confirmation cannot protect
files from an unrestricted process running as their owner.

## Graph traversal (0.4.3)

Graph context navigates arbitrary registered entities through bounded, deterministic
BFS, with typed directions, lifecycle filtering and explicit historical inspection.
Modules retain domain ownership. See
[Traversal](docs/graph/TRAVERSAL.md) for the API and response contract.

## User-defined Graph relationship types

Explicitly register workspace-local types by symbolic name. A type is directed
by default and can include an immutable description of what its endpoints mean.
Use the same relationship creation, filtering, traversal and lifecycle commands
for built-in and custom types. See [Relationships](docs/graph/RELATIONSHIPS.md).

## Graph Foundation

Graph is workspace-local Core infrastructure, initialized by authorized module
installation, and does not appear in the business module catalog. Modules retain
their data and local invariants. Stable internal entity UIDs survive contact rename,
Trash and Restore. Graph diagnostics are read-only. Foundation does not activate
semantic links or replace Contacts groups/relationships. Design and staged scope:
[docs/graph/FOUNDATION.md](docs/graph/FOUNDATION.md).

## Learning foundation

Contacts is considered complete by the user, with future extensions possible.
Learning was prioritized ahead of the earlier Projects/Shopping order.
Learning provides workspace-local concepts with stable Graph identities,
declared provenance, revision-specific content verification and safe creation
retries. Knowledge organization, proficiency assessments and optional
embeddings remain planned. See the [Learning database design](docs/learning/DATABASE_DESIGN.md)
and [development roadmap](docs/learning/DEVELOPMENT_ROADMAP.md).

## Notes N1

Notes N1 is **ACCEPTED** in Engine 0.4.24. Notes 1.0.1 is
**STABLE / FEATURE FROZEN** with SQLite schema 1 and Graph Protocol 1.0.0.

Notes is the workspace-local destination for unstructured personal memory.
A note requires a nonblank title and body. It has an immutable UUIDv4 and UTC
creation time, last effective modification time, optional user-defined category,
optional tags, a pin and a recoverable deletion timestamp. Each create stores
one independent note. Bodies retain literal Unicode and multiline text.

Each workspace has private authoritative Notes SQLite storage. Bounded views,
substring search across the whole note, metadata-only lookup, recent notes and
on-demand statistics aid retrieval. List, find and recent default to IDs and
descriptive titles so agents can choose UUIDs before fetching bodies. Standard
provides metadata and bounded previews on request. Full get returns the entire
body. Last-N retrieval shares list pagination and follows update time.
Quoted heredocs with `--content-stdin` preserve literal text through the shell.
Update replaces supplied fields, while
append atomically preserves the previous body and adds the supplied text.
The Graph outbox carries identity and lifecycle only. Users can link
`notes:note:UUID` to existing Graph entities, and source data survives module
uninstall. Notes uses the shared authorization and workspace-aware discovery.

Use specialized modules for structured records. Notes has no autonomous
classification, relationship creation, revision history or background indexing.
See [the Notes CLI contract](docs/notes/CLI.md) for limits and recovery.

## Assets groups

The integrated Engine 0.4.28 includes Assets 1.3.0 groups with SQLite schema 4. Independent
acceptance is pending. Each workspace can organize individual possessions by
room, location or purpose. An asset retains its independent type and typed
custom properties, with at most one optional primary group. Current assets
start ungrouped after migration. Group names are unique among active groups
under Unicode case folding, with UUIDs and original display names retained.

Compact, paginated discovery returns IDs and names. On request it includes
metadata or complete fields and properties, with combined filters and
recently updated results. Group statistics compute active group, membership
and type counts on demand. Group modification time reflects metadata,
lifecycle, and changes to active membership. Readers and asset assignments
can use unique partial group names. Group update, deletion and restoration
require exact selection.

Trash retains group membership history. Active assets must be moved or
unassigned before their group can be deleted. Restoring a deleted asset
requires restoring its deleted group first. Assets SQLite owns membership.
Graph Protocol 1.0.0 exposes stable item and group nodes for explicitly
created relationships. Workspace uninstall and reinstall retain group data,
asset data, Graph identities, and edited skills. See the
[Assets CLI contract](docs/assets/CLI.md).

## Shopping S1

Shopping S1 is **ACCEPTED** in Engine 0.4.25, which is **STABLE**. Shopping
1.0.0 is **FEATURE FROZEN**, its SQLite schema is 1, and Graph Protocol
1.0.0 is **FROZEN**. Shopping S2 is **DEFERRED**. Independent Hermes
functional acceptance returned ACCEPT with 12 PASS, 0 FAIL, 0 BLOCKED,
and no confirmed defects. See the [acceptance record](REAL_TEST.txt).

Shopping is a persistent workspace-local purchasing assistant for people and
agents. It stores everyday lists, wishlists, pending items, requested quantities,
units, product preferences, optional target and actual prices, and recorded
purchases. Purchase history comes from those same item records. Shopping and
wishlist are immutable list types. There is no separate product catalog.

Agents interpret requests, sensor observations and history, research products
and prices, recommend purchases, and select existing lists. Cerebro validates,
stores and retrieves records deterministically. It does not read sensors, place
orders, transfer money, send notifications, create records in other modules, or
act on saved URLs or notes. A repeated notification is handled by transactional
pending-item uniqueness, with explicit edit required for quantity replacement.

Each workspace owns one Shopping database. Graph references are optional and
stable, and list membership remains authoritative in Shopping. Trash and
uninstall preserve data and relationships. Compact projections and bounded
queries support agent discovery. See the [Shopping CLI contract](docs/shopping/CLI.md)
for exact quantity and price representation, matching, views and lifecycle.

## Calendar

Calendar C1 is **ACCEPTED** in Engine 0.4.21. Calendar 1.0.0 is
**STABLE / FEATURE FROZEN**. The freeze permits confirmed defect fixes,
security fixes, and documentation improvements. Future functionality requires
a demonstrated user or agent requirement.

Calendar is a personal workspace-local calendar for people and AI agents.
`calendar now` reads the host clock and reports the effective IANA timezone.
Calendar 1.0.0 stores one occurrence per record in
`.cerebro/calendar/calendar.sqlite3` (schema 1). A timed occurrence uses a UTC
start and optional UTC end. All-day occurrences use calendar dates and an
exclusive end. Relative queries use local calendar boundaries and return
bounded, deterministic pages. Content is passive, and elapsed events carry no
completion state.

Calendar owns scheduled occurrences and reserved time. Tasks owns actionable
obligations and confirmed completions, Bills owns financial obligations and
payments, and Contacts owns personal contact data. Optional Graph Protocol 1.0.0
relationships link independently useful records and survive rescheduling,
Trash, and reinstall. C1 covers one occurrence per record and has no recurring
events, reminders, or external synchronization. See the
[Calendar CLI contract](docs/calendar/CLI.md).

## Tasks

Tasks T1 is **ACCEPTED** in Engine 0.4.20 and Tasks 1.0.0 is
**STABLE / FEATURE FROZEN**. Tasks T2 is **DEFERRED**. Defect fixes, security
fixes, and documentation improvements remain in scope. New functionality
requires a demonstrated user or agent requirement.

Tasks is a workspace-local To-Do list for people and AI agents.
SQLite schema 1 stores one record per task in `.cerebro/tasks/tasks.sqlite3`.
Completion time determines active or finished status. Trash is independent.
Optional actual start and completion times support historical activities, and
optional exact activity keys identify occurrences of a user-defined activity.
Task descriptions are passive data. Completion records a confirmed outcome.

Tasks computes statistics on demand from current records outside Trash, using
completion time and explicit local calendar dates for period filtering.
Elapsed duration requires both timestamps. Reopen resets the current execution
cycle. Graph Protocol 1.0.0 exposes stable task UUIDs and preserves relationships
across module reinstall and Trash transitions. See the [Tasks CLI contract](docs/tasks/CLI.md).

## Projects

Projects 1.3.0 is **STABLE / FEATURE FROZEN** in Engine 0.4.19, with Projects
SQLite schema 3 and Graph Protocol 1.0.0. The P1–P5 cycle is accepted following
the independent Hermes functional CLI retest of P4 and P5. P6 is deferred.
Defect fixes, security fixes, and documentation improvements remain in scope.
New functionality requires a demonstrated user or agent requirement. See the
[Projects acceptance history](ROADMAP.md).

Projects provides a workspace-local project registry and structured
project memory. Each record stores an immutable UUID, one of nine types,
passive text and optional declared provenance. P3 retrieval uses current
records for summary, statistics, recent records, date and type filters,
and bounded context.

SQLite schema 3 adds append-only full snapshots to
`.cerebro/projects/projects.sqlite3`. Each effective record mutation
commits its snapshot in the same transaction. Existing records start
with a migration baseline. P4 exposes paginated history and individual
snapshots. P5 previews and rolls back selected historical content on an
active record. Preview is read-only. Execution requires the current expected
revision, a reason, and confirmation. An effective rollback adds a new current
revision and preserves prior snapshots and Trash state. Project and record
restore return the same UUID from Trash without confirmation. Parent restore
preserves individual record Trash states and adds no record revisions.
Individual record restore appends a `restore` revision. Module uninstall
preserves both Trash states and the history. SQLite schema 4 adds Projects
Graph delivery. Projects use their existing UUIDs and only registry entries
participate as `projects:project:UUID`. Structured memory and its history stay
in Projects. See the [Projects CLI contract](docs/projects/RECORDS.md) and
[CLI discovery and migration](docs/CLI_DISCOVERY.md).

## Companies

Companies stores organizations with stable UUIDs, user-defined organization
types and roles, organizational contact details, and recoverable Trash. A
company's type describes what it is. Its roles describe its relationship to
the user. Companies owns the record and Graph owns cross-module relationships.
Graph Protocol v1 identifies companies as `companies:company:<COMPANY_UUID>`.
The public CLI can retrieve a company by UUID for future consumers. See
[Companies usage](README.md#companies).

## Links

Links stores HTTP and HTTPS bookmarks in a workspace-local SQLite database.
A bookmark has a stable UUID, required title, optional description and category,
and a set of tags. Users can combine text and metadata filters and restore
records from recoverable Trash. The CLI validates URL syntax locally, preserves
the complete spelling for duplicate comparison, and reserves URLs in Trash.
Each bookmark can have a local log of timestamped observations with stable
UUIDs. Bookmarks and observations have independent recoverable deletion.
Deleting a bookmark hides its observations and retains their individual states.
Links operates offline and stores observations as user-supplied findings.
Bookmarks participate in Graph Protocol v1 as `links:link:<LINK_UUID>`.
Graph owns relationships, and Links retains observations locally. See
[Links usage](README.md#links-bookmarks).

## Bills

Bills records individual financial obligations with optional amounts, currencies,
due dates and periods. Flat categories and recoverable deletion organize records in
private workspace SQLite. Payments attach to existing bills, retain recoverable
history and determine balances and payment status for confirmed bills.
Recurring templates support monthly, quarterly and yearly schedules, dated
pauses, explicit idempotent generation and read-only preview. Providers can be
assigned to bills or templates. Payment records can include a method, channel
and transaction reference. Read-only statistics aggregate payment-date or
due-date records in separate currency totals. Comparative analytics apply identical
filters to two selected intervals and report recorded values, changes and coverage
for each currency. See the [comparative analytics contract](docs/bills/B4C.md), the
[statistics contract](docs/bills/B4B.md), the
[provider and payment metadata contract](docs/bills/B4A.md), the
[payment contract](docs/bills/B3.md), the
[recurring Bills contract](docs/bills/B2.md) and the
[individual Bills contract](docs/bills/B1.md).

Payment creation accepts a workspace-scoped request key for safe retries.
Bills status verifies financial and SQLite integrity read-only. The offline
recovery tool snapshots all installed modules and restores their identities at
the original canonical workspace path. See the [B5.2 contract](docs/bills/B5.2.md)
and [workspace recovery procedure](docs/testing/WORKSPACE_RECOVERY.md).

## Profiles and module lifecycle

- Root CLI help shows global Engine commands, active module installations and
  initialized Graph infrastructure in the selected workspace. Use
  `cerebro -d PATH --help` for an explicit selection, `cerebro modules list`
  for the full catalog and workspace status, and `cerebro MODULE --help` for
  syntax before installation. Help generation is read-only.
  `cerebro calendar now` remains workspace-independent. Hidden commands remain
  registered and enforce their existing workspace and installation checks.
  Help filtering changes presentation only and does not constitute a security
  boundary.
- Next CLI workspace selection uses an explicit registered name/UUID with
  `-w`, an exact directory with `-d`, or the exact current directory.
  A saved activation does not redirect these operations. Never search ancestors,
  children, siblings, HOME, other profiles or previous workspaces.
  Children are independent and do not inherit registration. Unregistered module
  data operations return `workspace_not_registered` without creating storage.
  Validate the registration against the selected canonical absolute directory;
  missing/invalid/moved metadata never triggers fallback or implicit registration.
  New registrations include `workspace_root` and compatible `root`; existing
  valid legacy registrations, identity fields and additional metadata are preserved.
  Registration is shared by modules; storage is `.cerebro/<module>/<database>`.
  Paths must be existing, owned, safe directories; failures never trigger fallback.
- Initialization prepares the built-in set. Individual `modules install`
  and `modules uninstall` refuse built-ins with `builtin_module` before
  target work. Availability changes and application replacement grant no
  migration authority. Extensions must use the shared installation
  authorization gate. First extension installation registers only after explicit consent
  through `--yes`/`-y` or a default-No Y/N/D prompt;
  D selects another directory and asks again. `--yes` is explicit authorization;
  `-d` alone is not consent. Missing input returns `confirmation_required` without
  filesystem writes. Registered workspaces
  receive no registration prompt. Failed first installations roll back new files
  and metadata, preserving pre-existing data; cooperating operations serialize
  per workspace. Uncatchable interruption may require inspection/retry.
- Root commands include modules, contacts, uninstall (application only), ps and
  service. Module management stays under modules; module usage is direct.
  Legacy modules contacts routing aliases the same implementation.
  Catalog list/info work without registration and expose descriptions plus local
  installation status. No central profile registry or cross-workspace enumeration.
  Installed status requires the selected workspace's `.cerebro/<module>/`
  directory and database, plus a valid local `.cerebro/modules/<module>/module.json`
  receipt and code snapshot. Legacy database presence alone never establishes
  installation. Missing local artifacts must never produce installed status;
  partial installations retain incomplete diagnostics. Each listing inspects the
  filesystem afresh, without inheriting environment, cached or other workspace state.
  An unregistered workspace containing a local `.cerebro/modules/<module>/`
  directory reports that module as incomplete, even without its manifest; listing
  never registers the workspace or executes local code to inspect these remnants.
  Skills remain within the selected workspace; no global/home/system fallback.
- Each profile has independent module data. Registration and Contacts metadata
  bind root, Linux UID, and profile identity; Contacts also records module/schema.
  Reinstallation validates and preserves records rather than resetting storage.
- Installation publishes a bundled code snapshot and manifest; Contacts instructions
  come from `contacts skill`, reading an editable workspace-local Markdown file.
  Relative catalog paths and installed profile/path/hash receipts define managed
  files. Modified/unrelated files must not be overwritten or removed.
- Inventory is read-only: `installed`, `available`, `incomplete`, or `invalid`.
  Missing/modified manifests are not installed; legacy database-only profiles
  remain usable and are available with legacy-data information. A managed module
  missing its database is incomplete. Listing never installs, migrates, or repairs.
- Extension removal requires exact confirmation and revalidation, disables the
  module, and removes only managed code, manifest, and legacy managed Skill.
  Registration, current editable Markdown and database persist; reinstall restores use. Application removal independently
  validates its installed manifest/running venv regardless of the current directory,
  removing only the application and its launcher without discovering profiles.
  Engine updates compare numeric release versions, prepare and verify a candidate
  at its final release path, select it atomically through stable public launchers,
  and retain compatible application releases for explicit rollback. They restore the
  previous selection on a recoverable activation failure. Workspace configuration,
  installed modules, and databases remain outside the Engine. No user-CLI/module
  purge is implemented. See README.md for commands and removal restrictions.

## Contacts data contract

Each profile owns `.cerebro/contacts/contacts.sqlite3`. UX009 introduced
schema **v10** for new workspaces. UX011 adds a separate, owner-controlled
conversion from validated **v9** in the original workspace. Legacy path and
identity checks remain in force. Both storage paths present is a conflict.

**Retained relationships in UX011.** The sole new leaf is `workspace migrate`.
The local owner starts with `cerebro workspace migrate --module contacts --preview`.
Validated schema 10 returns an unchanged result. Other source versions and
invalid storage fail closed. Initialization and enable never convert retained
Contacts. There is no migration tool for agents or implicit grant.

- Bind the read-only plan to the exact root, workspace UUID, schema, data
  and target format. Only unambiguous, compatible symmetric matches are safe.
  Sorted IDs cannot establish historical direction. Require explicit owner
  choices for all unresolved IDs. Neither preview nor a legacy label can
  create a type or alias. Every apply needs a complete private proposal,
  including when both arrays are empty.
- Show the target, impact and effect fingerprint for one local confirmation.
  Recheck identity, source and proposal under the existing guards. Require a
  verified native Recovery generation of schema 9 before the first change.
  Convert in one Contacts transaction and verify the exact planned rows.
- Preserve root, UUID, owner, module identity, Contact IDs, `entity_uid`,
  Unicode and all fields, creation and update times, groups and memberships,
  Trash, audit history and request ledger. Keep each native relationship ID
  and endpoint pair. Apply the reviewed canonical role and orientation.
  `event_date` stays unknown. `recorded_at` records conversion. Keep explicit
  Graph links and IDs independent. Preserve queued Graph effects without
  delivery or replay. Other modules, bindings, rights, user link and active
  instructions stay unchanged.
- A pre-commit failure rolls back the transaction. Publication failure after
  commit can leave `source_committed` pending. Stop writes and inspect
  Recovery without repeating the business action. Report source protection
  and post-change acknowledgment separately. Readiness includes the actual
  remaining module and Graph checks. Local protection alone does not establish
  disaster recovery.

See the [proposal and failure contract](docs/WORKSPACES_A2.md#migration-requirements)
and [owner walkthrough](docs/user-guide/WORKSPACE_MIGRATION.sr.md).

The schema uses autoincrement integer IDs, required name, optional surname,
email/phone and expanded attributes, JSON groups/tags, shared relationship records, favorite boolean,
and created/updated UTC millisecond timestamps. Canonical phone/email are stored
once; `mobile_phone` and `personal_email` are computed compatibility aliases.
No contacts are seeded. Dates remain text; notes preserve newlines; phone values
retain digit/leading-plus formatting. Expanded attributes and CLI options are
listed in README.md.

- Create/list, fuzzy find, get, partial update, stats, and recent are implemented.
  Database writes use parameterized SQL.
  Exact name/surname/phone duplicates with a supplied phone are rejected.
- Groups/tags are JSON string arrays, default `[]`. Registered groups include
  empty groups and use Unicode NFC/casefold identity. Group CRUD/membership
  commands are under `contacts groups`; confirmed deletion removes memberships
  from active and Trash contacts while preserving records and immutable audit.
- Seed 20 defaults when creating schema 10, including during the confirmed
  conversion. Only explicitly approved additional types enter the converted
  vocabulary. A workspace owns stable type
  IDs, editable names, explicit aliases, inverse labels, revisions and retirement.
  Normalized inputs must identify one type and direction unambiguously.
  Retirement prevents new use while preserving existing relationships.
- `contacts relations types` reads the live vocabulary. Ordinary relationship
  entries use `type` and `target_id`. The type is the ID from the first person's
  perspective or `inverse:ID` from the other side of a directional link.
  Symmetric links have a single active identity in either order. New links
  require distinct active contacts in the same workspace. Trash preserves
  target IDs. Resolved names omit deleted targets until restored.
- Friendship conflicts with romantic partnership and marriage. Other compatible
  roles can coexist. An add never replaces a conflicting role. Explicit
  replacement checks the expected active relationship ID and atomically closes
  that interval and opens the new one. Keep recorded timestamps separate from
  optional event dates. Only explicit history reads include ended intervals.
  An exclusion proposal takes effect only after a fresh, conflict-free preview
  and explicit activation with the matching revision. Preview edits no links.
- Find uses Unicode case-insensitive substrings and approximate matches over
  names, email, tags and directly related active names (one hop, either direction)
  when only a positional query is supplied; direct matches rank before related names; SQL wildcard
  characters are literal text. Explicit filters combine with AND without fuzzy
  matching. Name, first name, surname, personal email, company, city, country,
  and tag filters use case-insensitive substrings. Group/category filters match
  complete values case-insensitively; favorite filters match booleans. Mobile
  phone filtering compares digit substrings without formatting or prefix
  conversion. A positional query with filters adds a name/surname filter.
- Update modifies supplied fields only; arrays replace entire lists. Optional
  fields can be cleared; IDs/timestamps cannot be set through update options.
- Stats reports total contacts, group/tag membership counts, and last update.
  Recent sorts by updated time descending, then descending ID. A recognized
  SQLite trigger maintains updated_at. Limits are 1–1,000.
- Relationship filters match the same active connection and the candidate's
  role. A romantic partner search includes spouses once. `remove-relation A B`
  ends all roles between the pair in either ID order. A whole-collection
  replacement ends omitted roles. Use `relations end` for a single role.
- Unknown schemas, unexpected triggers, corruption or foreign profiles fail
  without reset. Automatic repair is outside UX009.

- Safe delete adds nullable deleted_at and a minimal append-only audit_log in the
  same database. DELETE/RESTORE events and mutations commit or roll back together.
  Active queries exclude Trash. Restore preserves IDs, fields and relations;
  deletion/restoration change updated_at. There is no expiration or purge CLI.
- `contacts skill` dynamically reads `.cerebro/contacts/skills/skill.md` without
  touching SQLite. Installation seeds packaged `skillInit.md` only when absent.
  Preserve customized Markdown, legacy Markdown and JSON guidance on upgrades.
  No skill transfer/edit commands exist; filesystem editors/copy suffice.
  Command help is authoritative; safety and data integrity remain code-enforced.
- `contacts import/export FILE` transfers active contact data through CSV/JSON.
  Contacts remaps IDs within the batch and applies the same relationship checks
  atomically. The destination must support the active type IDs and directions.
  Vocabulary, history and event dates stay in the source workspace.

Operation results/errors are machine-readable JSON; help remains readable.
Argument/domain errors must fail predictably, without corrupt data becoming an
empty database. The older `/opt/cerebro/catalog` JSON example is not the storage
contract. English application messages preserve Unicode user text unchanged.

## Security guarantees and limits

Enforce Linux ownership, private managed permissions, canonical paths, and safe
file identities. Reject root module/data operations, unsafe links (including
database hard links), foreign profiles, and cross-profile requests. Never treat
permission to execute a global CLI as permission to access another profile.

Directory binding is routing/access validation, not agent authentication. Agents
sharing a Linux UID can access each other's files directly; concurrent hostile
changes by that account are outside the current guarantee. Use trusted workspace
ancestors: registration does not validate their complete ownership chain.
Cooperating operations serialize per workspace, including registration and rollback.
Installer ancestor validation is stricter (README.md).

Before sensitive real data, revisit OS isolation, credentials, encryption, and
key management. Passwords/encryption are not implemented; a password hash alone
cannot protect database files. This is a design reminder, not a scheduled alert.
Profile relocation and administrative recovery tooling remain future work.
Contacts soft delete, Trash, restore, atomic audit, editable Markdown and CSV/JSON
contact data transfer are implemented; permanent purge remains unavailable. See README.md for contracts,
confirmation limitations and untrusted guidance restrictions.
Ideas `i`, `--install`, and `mini` have no agreed semantics and are not supported.

Linux is the supported platform; local checks do not establish Windows/macOS or
production systemd support. Legacy service limitations are documented in README.md.

## Incremental household modules (historical plan)

The original target order was Contacts → Projects → Shopping → Bills → Shopping
Intelligence → Inventory. Bills is available alongside Contacts and Learning.

The original Projects v1 proposal described name, description, initial idea,
primary objective, status, created/updated timestamps and append-only project
events. It proposed statuses active/paused/completed and event types IDEA,
DECISION, PROGRESS, ISSUE, PLAN_CHANGE, MILESTONE, NOTE. An event has project ID,
UTC timestamp, type, description and
optional supporting information. Decisions/problems/plan changes are event types,
not separate redundant tables. New decisions append history rather than rewrite it.
Proposed minimal CLI: create/list/get/status, event add/history and skill. Final
syntax and JSON contracts were left open in the proposal. A current-state
view reports stored status/objective/recent events and explicitly missing information;
it does not generate unrecorded progress. Tests cover chronology, immutable history,
context recovery, isolation and edited Markdown. No Git integration, branching,
cloud sync, teams or dashboard. Git retains source-code responsibility.

The superseded Shopping proposal separated category/product catalog, current shopping-list items and
completed purchase records/items. Categories are editable; quantities are positive
with simple units and sensible defaults. List intent never implies a purchase.
Recording a purchase is explicit; treatment of matching list items must be explicit
and tested. Define the smallest schema and consistent CLI before implementation:
product/category add/list, shopping add/list/remove/mark, purchase add/history, skill.
Avoid excessive technical fields. Test list/purchase separation, quantities, Unicode,
category rename, isolation and skill discovery. No predictions or inventory in v1.

Later shopping statistics may calculate intervals, weekdays, quantities and simple
confidence using Python/SQLite. Distinguish observed purchases from estimated stock
or consumption. AI explains calculated evidence; the user decides. Bills remains a
separate future module. Sensitive cross-module access must be deliberate; do not
infer health or consumption from purchases or build a permission framework now.
