# Declarative definitions 1.0

## Internal 1.0.0a5 source status

The following describes the source on `feature/bts-schema-core`. The clean
offline Linux x86_64 trial and installed verification are pending. Earlier
pilot sections below retain their phase-specific limits and version examples.

**D — local-owner CLI.** In a registered workspace, `cerebro definitions`
manages JSON drafts, diffs, revisions, activation, export, disable and enable.
`rights show` reports the current grant revision for one exact module ID.
`rights replace` sets the full grant at the expected revision. `rights revoke`
removes access and preserves data. Activation does not confer rights.
The `records` commands support create, read, list, search, update and delete
subject to declared operations and current grants. Writes require a definition
revision and a saved request ID. Update and delete also require the record
version. Graph delivery and historical restore remain internal interfaces.

**R1 — confirmations and help.** Review the exact workspace, module,
record reference and version before issuing the command. A local terminal
invocation authorizes this exact move to Trash directly. The scoped host
confirmation and version checks still apply. `records delete` preserves history. See
`cerebro definitions records --help` and the
[record examples](../user-guide/TUTORIAL.sr.md#unos-izmena-i-premeštanje-u-korpu).

**R2 — shared Recovery.** After `cerebro init`, the local owner must
run `cerebro definitions prepare-recovery` once per workspace at a local terminal
before comparing or activating definitions or using records. Review the path
and profile ID first. This direct command grants no rights,
activates no module and cannot be repeated to repair or adopt existing
storage. Type exactly `yes` for each rights change. Review and confirm the
exact activation proposal, then grant only the record operations needed.

After enrollment, ordinary mutations require automatic backup even with no
active user module. For example, edit a Notes entry, update an authorized
`user.proba` record, then run `cerebro recovery snapshot --workspace "$PWD"`
from the workspace root. Expect a new `generation_id` covering built-in data,
Graph and the enrolled definitions and records. A manual snapshot does not
replace automatic protection. If a write is unconfirmed, preserve its request
ID and inspect Recovery before retrying. See the
[coexistence example](../user-guide/TUTORIAL.sr.md#prva-priprema-i-prvi-zapis).

Shared restore requires an approved offline operation, a verified generation
and the absent original canonical path. One restore lineage is supported per
workspace, with exact retries only. Current grants and disable restrictions
still apply. Do not remove or replace a workspace to attempt recovery. See
[internal restore constraints](#d2b3-offline-restore-of-a-confirmed-generation).

## Source format and storage pilot

BTS-SCHEMA-004-B provides an internal source-format validator and in-memory catalog.
A trusted host passes UTF-8 bytes to `load_definition` or `DefinitionStore.register`.
The format is explicit. Legacy installation receipts, catalogs, Forge definitions,
and Workflow Engine plans use their existing formats. Registration has no execution,
installation, grant, migration, or persistence effects.

The storage pilot for 004-D uses a private SQLite database per user module, with
a shared storage mechanism, stable system fields, and variable record data in JSON.
Definitions do not describe physical storage, system fields, SQL, or migrations.

## Versions and identity

All documents have `schema_version: "1.0"`, `kind`, `id`, `revision`, and `name`.
Optional `description` and `annotations` carry metadata only. Annotations are
flat JSON scalars under `x_` keys and have no interpretation by the catalog.
Unknown schema versions are errors. The application version is independent and
is absent from the format.

A definition ID contains two to four dot-separated identifiers. An identifier
starts with a lowercase ASCII letter and contains at most 64 lowercase ASCII
letters, digits, or underscores. The catalog reserves one identity per ID and
revision across the three kinds. A pinned definition uses `{id, revision}`.
Re-registering the same bytes is idempotent while authorized. Different bytes
under the same identity are rejected, including whitespace or ordering changes.
Supply a new revision for an edited document. There is no implicit selection of
an earlier or later revision. A contract pin uses `{id, contract_version}`.
A managed script pin uses `{resource_id, version}`. All three numeric version
fields are integer JSON tokens from 1 through 2,147,483,647.

## Modules, nodes and workflows

| Kind | Shape and validation |
| --- | --- |
| `module` | `fields` is a map of typed record fields. `operations` contains 1–64 exact registry contract pins, one per contract ID. |
| `node`, operation mode | `mode: "operation"`, `module` and `operation` pin a registered module revision and one contract exposed by it. Ports come from the contract. |
| `node`, Forge mode | `mode: "forge"`, `inputs`, `outputs`, and `script` are required. The host must confirm the exact managed script resource and version through a trusted metadata resolver. Script bytes, commands, paths, and execution options have no structural fields. |
| `workflow` | `trigger: {kind: "manual", fields: {...}}` provides named source fields. Each entry in `steps` has a unique local `id` and a pinned `node`. The reserved source `trigger` cannot be a step ID. A link connects `from: {source, port}` to `to: {step, port}`. The `outputs` map exposes named source endpoints as `{source, port}`. |

Dependencies must already be registered. A workflow has 1–32 steps and 1–128
links. Each step has exactly one distinct predecessor, and each source has at most
one distinct successor. Multiple links from a predecessor may feed different inputs.
Together with cycle detection, this requires a single chain rooted at the manual
trigger. This subset has no dependency-only edges for steps with zero linked inputs.
Links determine order independently of the order of entries in `steps`.

Each consumer input has at most one link. A required input needs a linked source
that guarantees presence and a compatible value type. An optional input can be
unlinked. Workflow outputs retain the presence and type of their referenced ports.

## Value types

A field or port has `type`, optional `required` (default true), and optional
`nullable` (default false). Required describes whether a value must be present.
Nullable describes whether a present value can be JSON null. An absent field,
null, false, zero, and empty text are distinct. There are no defaults or
implicit value conversions.

- Scalars are `null`, `string`, `boolean`, `integer`, and `number`. Integer
  values can flow into number ports without conversion.
- `array` requires an `items` type descriptor. `object` requires a `fields`
  port map and rejects undeclared properties. Links between objects check
  their named fields and presence guarantees recursively. Nullability must be
  safe for the consumer, including within arrays and objects.
- `date` is a calendar date in `YYYY-MM-DD` form.
- `record` is `{module_id, record_id}`. The module ID follows definition ID
  syntax. `artifact`, `file`, and `image` values are `{artifact_id, kind}`.
  `kind` is `artifact`, `file`, or `image`. File and image values can flow
  into generic artifact ports. Record and artifact IDs are opaque ASCII tokens
  of up to 128 characters, using letters, digits, underscores, and hyphens,
  beginning with a letter or digit. Validation of a value checks its shape.
  Ownership, reference existence, and media verification belong to the host
  when a value is used.

## Registry and authorization

`OperationRegistry.register_contract` binds immutable contract metadata to a
trusted Python callable. Legacy operation names, aliases, and execution
contracts retain their existing API. The operation proposal catalog is outside
registration and discovery.

The internal `list_contracts` returns summaries and an optional next offset,
ordered by ID and version. Its area filter and offsets apply to the visible
result set, and its limit is 1–100 (default 25). Request details with
`describe_contract` and an exact version. Details include named ports, effect,
area, rights, and channels. Neither response includes the callable. Offsets
are relative to the currently visible set and can shift after revocation or
registration.

The trusted host supplies `ContractAccess` with a channel and a callback
`allows(scope, right)` that reads current grants. Discovery checks the contract's
channel and the `effect.read` or `effect.write` right plus all named rights in
the contract's area. Definition binding also checks those rights in the target
module's scope. The host must grant `definition.read` on each referenced
definition and `script.use` on a Forge script resource. JSON contains no
authorization decisions. Unknown and unauthorized dependencies use the same
failure. Reading back definitions rechecks the full pinned dependency chain
and returns no document when any dependency becomes unavailable. A module
revision is visible only when all of its listed contracts are visible.

An operation ID can add a higher version while preserving area, effect, rights,
channels, accepted inputs, and existing output guarantees. Adding an optional
input is compatible. Existing outputs must remain available and retain
compatible types and presence guarantees. Changes that break these constraints
require a different contract ID. Previously pinned versions remain addressable.
The host decides actual execution permissions and owns the correctness of its
executor.

## Internal Contacts read pilot

BTS-SCHEMA-004-C supplies an internal composition through
`cerebro.application.contacts.compose_declarative_contacts(access=...)`. It
registers trusted bindings in one `OperationRegistry` and loads four packaged
JSON declarations into a `DefinitionStore`. The module `builtin.contacts`
and its three operation nodes are pinned at revision 1. Their contracts are
pinned at version 1. The packaged module declaration describes the projected
record and is separate from the Contacts installation receipt.

| Node ID | Contract ID | Named inputs | Existing application operation and output |
| --- | --- | --- | --- |
| `builtin.contacts_read` | `record.read` | Required integer `contact_id` | `cerebro_contacts_get` with fixed `include_deleted=false`, returning `contact` |
| `builtin.contacts_search` | `record.search` | String `name`, string `query`, optional integer `limit`. At least one search string is required. | `cerebro_contacts_search`, returning candidate `items` in service order |
| `builtin.contacts_list` | `record.list` | Optional integer `limit` and `offset` | `cerebro_contacts_overview` with fixed `detail=list`, returning `items`, `has_more` and nullable `next_offset` |

For example, a trusted host calls
`store.execute_read_node("builtin.contacts_search", 1, {"name": "Marko"}, access=access, context=context)`.
The named string port becomes the existing operation's `name` argument, which
`find_contacts` uses for literal name matching. `query` retains the service's
existing search semantics. Two matching records produce two independently
selectable items. To read one, the host passes its explicit integer ID to the
read node. Contacts uses positive signed 64-bit SQLite integer IDs. Each
projected item contains only `id`, `name` (the stored given name) and the
existing operation's canonical `entity_ref`, such as `contacts:contact:7`.
The binding verifies that the reference agrees with the ID. A malformed ID
returns `invalid_arguments` and a missing or deleted contact returns
`contact_not_found` in an authorized workspace.

Search and list accept limits from 1 through 1,000 and default to 50. Listing
accepts offsets from 0 through 1,000,000 and defaults to 0. It preserves the
service's ascending ID order and continuation fields. Follow `next_offset`
while `has_more` is true. Each page reads current storage. A sequence of
separate calls does not pin a snapshot across updates. The pilot exposes no
total, Trash, statistics, audit, write operation, user interface or transport.

The host supplies current `ContractAccess` and `WorkspaceContext` on each
invocation. The dedicated channel is `internal`. Each contract requires its
named `record.*` right and `effect.read` in both its area and module scope,
and the store checks definition visibility again. The workspace context must
include an explicit Contacts module grant, read effect and expected profile ID.
The registry validates named inputs and narrows workspace grants before routing
through application `execute`. That path checks the selected workspace,
profile identity and module activation before invoking the existing operation.
The underlying reader retains its storage checks. No grant is created by
composing, discovering or invoking a definition. Only the trusted bindings
choose the existing operation and any fixed arguments. Both projection and
output ports must validate before a result is returned.

The source tests use two synthetic states in one in-memory SQLite connection
with the actual Contacts queries. The fixture replaces the read-storage context
because the production context requires a registered on-disk database, its exact
schema and DELETE journal mode. The fixture uses a minimal schema, forces
`query_only` during reads and checks that migration was never requested.
Registration and the disabled marker are synthetic files in a temporary
workspace. The real identity and module-activation checks evaluate those files.
The tests do not exercise physical database opening, schema integrity validation,
migration or installation.

## Limits and diagnostics

The parser caps input at 65,536 bytes and scans structural nesting before JSON
decoding, with a depth limit of 32. Before schema and dependency validation, it
checks up to 4,096 value nodes, 128 members per container, and 4,096 Unicode
characters per string or key. Numeric tokens are limited to 64 characters.
Fractional or exponent tokens are parsed as decimals with a stored exponent
between -324 and 324, including in annotations. Duplicate keys, nonstandard
numbers, and invalid UTF-8 or Unicode surrogates are rejected. Each port map
allows up to 64 names. Names, descriptions, and annotation strings are capped
at 120, 1,024, and 256 characters respectively, and annotations allow at most
16 entries.

The Draft 2020-12 schemas load through package resources. Schema references
resolve from the four local schemas with a registry that has no remote
retriever. Unknown structural properties, remote or physical resource paths,
embedded script bodies, and fields requesting grants or migrations are outside
the grammar. Error objects expose a stable code and location. Object member
ordinals and array indices are zero-based. Syntax errors use a byte offset or
one-based line and column. Parser errors without an available position use
`$`. Schema diagnostics, raw values, private keys, and underlying parser
exception messages are omitted.

## Synthetic examples

The fixtures in `tests/fixtures/definitions/` show two revisions of
`demo.cars` (Automobili). Revision 1 binds `record.create`, `record.read`, and
`record.update`. Revision 2 adds `record.delete` and optional integer
`mileage`. Existing write rights do not imply the explicit delete right.
`demo.garden` uses dates and booleans with `record.read`, `record.list`, and
`record.search`. The latter two accept optional `query.filter` as data under
their own contract. The garden workflow links a manual trigger to the garden
read node and feeds its record reference into a Forge node. These examples
validate registration and compatibility in memory.

## Internal 004-D1 record pilot

The synthetic host composes `RecordPilot` with an existing
`OperationRegistry` and a dedicated SQLite connection for each module. The
host owns connection lifetime, database placement, file privacy and profile
selection. The pilot accepts module IDs in the `demo.*` and `user.*`
namespaces. The connection must be idle, use the default row factory and have
only the main database attached. Explicit initialization requires an empty,
unversioned database. Opening an existing database checks its version, schema
and profile/module metadata without initialization or migration. This API is
restricted to private synthetic scratch databases under the D1 test directory.

`propose` validates the candidate and reports the next revision, exact byte
digest, added field specifications and operation IDs, and before/after
metadata values. The caller can compare the proposed bytes with the active export.
`activate` checks the proposal again under a write transaction. The trusted
host confirms the byte digest, expected previous active revision (or absent
for the first activation), profile and module. Approved bytes and the active
pointer commit together. Approved revisions remain immutable. Identical
activation retries can return the same current revision while confirmation
and rights remain valid. Changes to existing field specifications, newly
required fields and all removed operations are refused. This conservative
rule also covers dependencies that the pilot cannot inspect. Revisions must
increase by one.

The operation registry resolves pilot contracts by profile, module ID,
definition revision, operation ID and contract version. The original Contacts
and catalog calls retain their existing contract keys. Pilot contracts are
rebuilt on demand from committed bytes by the existing definition store and
operation registry. An old cached binding has no authority after a revision
change. Binding on invocation keeps cache population outside activation's
commit result. The active definition is available as its original bytes using
`export`. Listing revisions and selecting a historical export require
`definition.history`. Export uses separate definition rights and does not
grant any operation.

`PilotAuthority` supplies the current profile, internal channel, grant evaluator
and confirmation evaluator on every call. Operations require `definition.read`,
`definition.use`, and the specific operation and effect rights. The operation
and effect rights apply in both the module and the `declarative` area. Proposal
requires `definition.edit` and activation also requires `definition.activate`
and `effect.write` in the module. Deletion additionally requires confirmation
of the profile, module, active definition revision, record ID and record
version. Write requests use a module-local request ID (1–128 ASCII letters,
digits, underscores or hyphens). While authorized, an identical current request
has at most one effect. A changed request under a used key conflicts. Record
receipts cannot bring back deleted records or old versions. A confirmed delete
retry returns only its prior success receipt.

Create and update return full record snapshots and also require current
`record.read` and `effect.read` in both scopes. The pilot checks those rights
before applying a write or returning a saved response. A denial leaves the
record, history, outbox and request receipts untouched. Delete returns only
a boolean receipt under its write and confirmation rules.

Create receives `fields`, read receives `ref`, update receives `ref`,
`version` and a nonempty partial `fields` object, and delete receives `ref`
and `version`. All use an explicit active definition revision. References contain
`module_id` and an opaque stable `record_id`. A record snapshot includes its
version, write-time definition revision, timestamps, state and fields. Update
merges supplied properties and leaves omitted properties alone. Explicit null
is accepted only where allowed. Dates use the existing date type. SQLite integer
values are limited to signed 64-bit. Numbers use JSON integers or finite
floating-point values in this pilot. Strings must be valid UTF-8 text without
NUL characters. Mutating request payloads are capped at
65,536 ASCII-encoded JSON characters. Record and artifact values validate as
shapes only, with no resolution or cross-module access.

List and search return items and a nullable next offset. Limits are 1–100
(default 25), offsets 0–1,000,000, and ordering is ascending by stable record
ID. Pagination reads current rows on each call. Search uses literal,
case-sensitive substring matching over top-level text values, including dates.
A search text must contain 1–256 characters. List and search accept a single
schema-typed predicate with one top-level field under `query.filter`, for example
`{"query":{"filter":{"eq":{"mileage":0}}}}` for a list. Search adds
`"text":"Roadster"` inside the same query object. `eq` accepts scalar fields.
`lt`, `lte`, `gt` and `gte` require numeric fields and non-null operands.
Missing values do not match null or zero. Field paths and operands are
parameterized and comparators come from a fixed set. There are no compound
predicates, totals, Trash reads, restoration, or cross-module queries.

Record writes commit the row, immutable snapshot, queued outbox marker and
request receipt in one transaction. The outbox is evidence for future delivery
and has no delivery consumer. Authorized record history requires the read
operation rights and `record.history`, and is available only for live records.
Each snapshot is checked against its write-time definition. Soft deletion
leaves previous snapshots in storage and removes the record from every
record-reading operation.

The D1 VM review uses the Automobili and Pčelinjak definitions under
`tests/fixtures/definitions/record-pilot/`, alongside the 004-B and 004-C
regressions. D2 needs explicit authorization for production registration,
managed storage with REC-3 mutation protection and recovery, grant and
confirmation integration, lifecycle, Graph delivery, and public composition.
D1 has no product entry point.

## Internal 004-D2a inventory and restart reads

`open_record_inventory(inventory, registry)` accepts a trusted host's
`RecordInventory` for one absolute canonical workspace and exact profile ID.
The inventory is exhaustive and profile-scoped. Each
`ExpectedRecordDatabase` supplies a qualified `demo.*` or `user.*` ID,
storage version 1, the SHA-256 of the closed database image, and the approved
definition byte digests for revisions 1 through the expected active revision,
in order. The synthetic host retains this information independently of the
database under test. It must derive the definition pins from its approvals and
establish the image pin from trusted state. Reconstructing pins from an
untrusted disk during loading would discard that evidence. Built-in namespaces
and installation receipts are outside this inventory.

The sole canonical location is
`<workspace>/.cerebro/declarative-records/<sha256(module_id)>.sqlite3`, using
lowercase hexadecimal SHA-256 over the ASCII module ID. Hashing the module ID
keeps even the longest valid identifier within filesystem component limits.
Definition JSON has no influence over paths. An empty expected set permits
an absent or empty dedicated directory. Its exact entries must otherwise match
the inventory. Unexpected files, links and sidecars result in rejection. The
workspace and private storage use the existing ownership and permissions
checks. Private directories and databases cannot cross the workspace mount
boundary. Database files must be private regular files with one link.

The host supplies a quiescent workspace. The loader pins the directory and
file descriptors, checks the inspected inode before reading, and checks the
paths and metadata again before publication. SQLite receives a detached
in-memory image of exactly the bytes read from that inode. It never opens a
workspace filename. The loader accepts complete SQLite images with both
DELETE-mode header flags and no sidecars. It enables query-only mode, disables
trusted schema, uses memory for temporary SQL state, and checks the exact D1
schema and SQLite integrity before interpreting contents. There is no on-disk
initialization, journal handling, migration, repair, or event delivery.
The loader needs Linux procfs, SQLite serialization support in Python, and
memory for the inspected database images and their validation state. It is a
point-in-time, single-context read view. The host must open a fresh context to
see changes. Descriptor checks do not provide a cooperative writer lock.

Validation checks profile and module identity, consecutive and compatible
definition revisions, the active pointer and every host pin. It checks typed
write-time snapshots, per-record version chains, stable references, deletion
and current-row consistency, and a one-to-one correspondence among history,
outbox and request receipts. Create and delete request fingerprints can be
recomputed. An update receipt must match its exact historical snapshot and
contain a well-formed fingerprint. The D1 receipt omits the original patch,
so the loader cannot recompute the fingerprint when different patches could
produce the same snapshot. The trusted image pin covers those persisted bytes.
SQLite and content checks test consistency. The separately supplied definition
pins establish which definition bytes the host approved.

Only after validating the entire inventory does the loader yield a scoped
view. A host with a fresh registry context can call
`view.active_revision("demo.cars", authority=authority)` and receive `2` for
the approved Automobili example. A read at revision 2 uses the same D1
reference and typed snapshot as before restart. The D1 definition store and
operation registry resolve the bindings lazily on authorized calls. Current
authority applies at invocation, including after revocation. The view has no
enumeration or write entry point and becomes unavailable when the context
closes. A rejected inventory yields no view and binds no contracts. Invalid
inventories have a generic error without internal paths, member details or
stored values. The host must discard failed contexts and supply current
authority for each call.

### D2b integration points

- Establish the durable trusted binding to a registered workspace identity,
  with owner-approved definition revisions and a trusted image provenance
  policy for committed changes and restored images. The synthetic list and
  exact closed-image pins are inputs to D2a, with no production persistence
  or automatic enrollment.
- Acquire the recovery UUID lock before the workspace lock and obtain the
  inventory and managed storage under those locks. Design the read and write
  lifetimes together with the existing mutation scope. Exclude cooperating
  writers before pinning files and hold the appropriate locks until the
  corresponding read, capture, validation, or publication boundary.
- Extend Recovery's `database_paths` from that same trusted inventory when
  composing a snapshot, then include the inventory's exact expected members
  and trusted provenance in snapshot metadata. Preserve pending outbox rows
  and capture only settled SQLite images.
- Run the physical and semantic validation against the staged snapshot using
  its verified workspace binding before accepting it or restoring it. Resolve
  registered identity, canonical placement and image provenance again at the
  restore destination before activation. Wire future writes, activation and
  any persisted inventory changes to REC-3 intent and generation publication.
  Include failure and rollback acceptance before exposing them.

D2a is internal restart-read evidence for synthetic storage. Backup, restore,
production registration, REC-3 mutation protection for declarative modules
and user-facing composition remain future work.

### D2b1 internal preparation and publication

`RecordPublication` accepts a trusted workspace UUID, a `RecordCheckpoint`
and a pre-existing private journal directory outside the canonical workspace
on the same Linux mount. The host provisions and durably links both roots.
It holds exclusive access to both trees and the checkpoint across each call
and across the handoff of the returned checkpoint. All processes capable of
changing those trees must respect that exclusion. Filesystem ownership and
descriptor checks do not isolate another unrestricted process under the same
OS identity. The journal and the checkpoint are host-controlled provenance.
An attacker who can rewrite or roll back all trusted evidence can defeat it.

The caller supplies its durable checkpoint after restart, with an independently
established initial D2a inventory. It persists the returned checkpoint before
allowing another mutation. `activate` and `call` run exactly one D1 activation
or record write in an isolated memory database, with the current caller's
exact authority and D1 confirmations. First activation requires the inventory
and its verified on-disk membership to show the module as absent. Definition
pins come from approved bytes and previously approved digests. New image pins
come from the serialized result of that transaction. The final image is
reopened in memory for D2a validation after the working connection closes.
There is no input for SQL or a replacement SQLite image. D2a remains the read
entry point. An authorized request receipt hit or repeated identical activation
does not prepare a generation or publish evidence.

The journal retains private, exclusively created predecessor and successor
images for the changed module only and one immutable manifest per generation.
It syncs their bytes and directory entries before atomically publishing
`transition.json` with the same manifest bytes. The transition binds the two
inventories, parent checkpoint, exact definition and image pins, workspace
path and UUID, profile, module, operation UUID and generation UUID. Only after
syncing this proof and receiving the host guard's durable authorization for its
exact digest can publication create canonical directories or write a canonical
member. Publication copies the pinned successor to a separate private temporary
file on the same mount. A descriptor-relative atomic rename replaces the pinned
old member under the host's exclusion, or uses Linux no-replace for an absent
member. In both cases the canonical directory and journal are synced and the
resulting D2a inventory is verified before returning a checkpoint.

On a fresh instance, an absent transition at the initial checkpoint or the
matching settled checkpoint requires an exact D2a inventory. For a transition
based on the caller's checkpoint, the old active image (or expected absence)
with intact prepared artifacts permits finishing the exact rename after the
guard. A visible successor with the expected inventory is verified and synced
again. Missing, altered or inconsistent required evidence stops publication and
new mutations. Recovery uses the transition and stored image bytes without
replaying D1 or returning any previous record response. A host guard refusal
leaves evidence intact and can be retried when durable authorization is
available. Interrupted staging before a head becomes visible can leave
unreferenced private artifacts. They confer no publication authority.

Space increases by the predecessor and successor sizes for each changed module
(successor only for first activation), plus one successor-sized publication
copy while pending. Interrupted copies can remain in the journal. D2b1 adds no
copies of unaffected modules. It reads and validates every inventory member,
one image at a time for inspection, and needs memory for the changed module's
working and verification images. It defines no retention or cleanup policy.
Process-exit tests exercise real filesystem operations and fresh instances.
Power-loss behavior also depends on Linux filesystem and device sync guarantees.

D2b2 owns lock acquisition, the durable checkpoint handoff and the REC-3 guard.
D2b3 owns historical restoration and independent restore acceptance. Public
management, production grants and Graph delivery are outside D2b1.

### D2b2 internal Recovery validation boundary

The internal staged-member validator takes a private, quiescent extracted tree,
the original canonical workspace path and a trusted D2a inventory supplied
by its caller. It checks the staged profile against the original path and
inventory identity, then applies D2a's exhaustive membership, mount, privacy,
image, schema, revision and semantic checks to the extracted members. An exact
copy of approved Cars r1/r2 and Apiary storage can pass this check after the
drafts have disappeared. A missing member, an extra member, a foreign profile
or image, a changed image or an unapproved revision fails it. Inspection is
read-only and leaves the outbox bytes intact.

The staged-member validator relies on its caller to provide independently
established pins. The ordinary snapshot, backup, restore and protected write
paths continue to refuse the reserved `.cerebro/declarative-records` entry.

### D2b2b checkpoint and publication binding

The internal Recovery host can explicitly enroll an empty workspace inventory
and stage one confirmed first activation through D2b1 under the REC-3 UUID
lock followed by the workspace lock. The checkpoint comes from the private
Recovery catalog and the exact registered workspace. The image journal must
share the workspace mount. A regular inspection never enrolls a workspace.
The host durably binds the D2b1 intent to the parent checkpoint in REC-3 before
staging image bytes and verifies the binding again before canonical publish.
Restart needs the registered workspace and intact bound evidence. It returns
only the internal state awaiting a verified generation. A bound request
without a complete head stays blocked and keeps its pending intent.

### D2b2c confirmed first activation

The internal host can complete the reserved Recovery generation for the first
confirmed activation, such as Cars r1 alongside existing Notes and Graph state.
It requires the original approved D2b1 bytes and the exact durable pending
binding. An extracted copy must match the independently pinned declarative
membership, image and definition revisions. The complete generation also keeps
built-in databases, Graph state and undelivered events. See the
[REC-3 completion contract](../RECOVERY_MUTATIONS_REC3.md#d2b2c-first-generation-completion)
for publication ordering, retry evidence and extraction costs.

A fresh internal host can reconstruct the checkpoint and verify the settled
generation without a proposal. Subsequent inventory reads still require the
caller's current authority. During completion the host neither replays the
activation nor issues a grant or business response. The pending operation
stays blocked if required evidence or a complete member fails verification.

### D2b2d successive internal calls

On 1.0.0a5.dev1, the internal Recovery host can reopen a settled workspace
without the original proposal. A trusted caller can pass the original approval
for a new definition to `_activate_protected_record_definition`, use
`_call_record_publication` for D1 writes, and open
`_read_record_publication` for D1 reads. Each real write acknowledges success
after its complete generation validates. For example, activating Cars r1 and an
independent Apiary r1, creating one record in each, and updating the car yields
five successive generations. Each includes all currently enrolled declarative
databases as well as the built-in state. Reloaded reads and exact authorized
request replays add no generations. An outstanding publication is resumed via
`_complete_record_publication`, which returns checkpoint evidence and does not
run D1 again or return the saved business response.

The Cars r2 definition adds optional `mileage` and the existing D1
`record.delete` contract. Activation keeps record IDs, versions, rows, SQL
schema and existing built-in Graph links. A missing mileage remains absent. The host
must authorize a delete separately for the active definition revision and
exact record version. Current D1 authority controls operations and receipt
disclosure, including after revocation. Definitions convey no grants.

### D2b2d administrative availability

The internal owner host queries a known module through
`_record_module_availability`. The response contains only its module ID and
enabled state. `_set_record_module_availability` changes availability for
the same enrolled module and definition revision. Both calls require current
`module.lifecycle` and `effect.write` rights in the module and declarative
scopes on the internal channel. A change also needs an explicit
`ModuleAvailabilityConfirmation` for the exact registered workspace UUID,
module ID, active definition revision, expected state, desired state and parent
transition digest. A new transition invalidates confirmations of an older parent.
The lifecycle authority confers no record or definition rights.

After a verified disable of Cars r2, normal reads, history, active revision
lookup, registry discovery and dispatch, activation, writes and receipt replay
treat Cars as unavailable even when the caller retains its grants. Apiary
continues to use its own contracts. Definitions and records remain in their
original database. A trusted owner can re-enable Cars r2 with a fresh
confirmation and the same identity, schema, data, history and grants. Current
revocations still apply. Authorizing a draft cannot enable a module.

Registered read views hold the Recovery UUID and workspace locks for their
scope. Closing the scope retires its registry bindings before releasing the
locks. A retained view or registry cannot reopen a disabled module. The detached
D2a loader remains available for unregistered synthetic inventories. Registered
workspaces must read through the Recovery host, which rejects detached stale
pins even when all database bytes still match. The staged verifier can inspect
disabled member bytes to validate Recovery without offering a module interface.
Data already returned to an external caller and OS-level file access remain
outside the availability contract.

[D2b2d recovery evidence and retention](../RECOVERY_MUTATIONS_REC3.md#d2b2d-successive-protected-publications)
describe restart and storage costs. D2b3 owns historical restore, D2c owns
production rights and Graph delivery, and D2d owns public CLI composition.
Process interruption and whole-generation checks require independent VM acceptance.

### D2b3 offline restore of a confirmed generation

In 1.0.0a5.dev1 the internal restore host can select a confirmed generation of
a known registered workspace. For example, an owner can preserve the current
tree separately and restore the generation containing Cars r2 and Apiary r1
to the now-absent original path. The restored tree contains the exact sealed
definitions, records, schemas, history, outbox and built-in state including
Notes and Graph. A new host can reopen the registered inventory and publish
a new protected record operation without the original definition proposals.

The owner must confirm the exact canonical destination, workspace, restore
ID, selected generation and expected current generation, and stop other
workspace processes. A current disable restriction must still hold in the
selected generation. After a restore with Cars disabled, Apiary is available
under its current grants and Cars offers neither discovery nor receipt access.
A key confirmed only in discarded newer history cannot execute again under
either the original or different inputs. A key in the restored database keeps
its ordinary authorized replay behavior.

The internal path admits one restore lineage per workspace and permits exact
retries of that restore. It retains existing evidence and requires the verified
historical chain on reload. See [D2b3 offline historical restore](../RECOVERY_MUTATIONS_REC3.md#d2b3-offline-historical-restore)
for interruption behavior and storage costs. Independent VM acceptance is
required for the restore and for a subsequent protected write.

### D2c internal local-owner record host

`record_host.RecordHost` binds an internal call to the UUID of an existing
registered workspace. It reads one module's exact rights under the Recovery
catalog and workspace locks and supplies them to the existing operation
registry and protected publisher. An owner must explicitly set or revoke the
module's rights with the expected grant revision. An empty grant revokes all
rights for that module. An owner may prepare rights for a prospective exact
module ID before first activation. Definition activation and lifecycle changes
leave rights unchanged. A read with absent policy performs no enrollment.

Activation, lifecycle transitions and Trash use the existing exact approval
requests. The host binds each approval to its own instance, the current
grant token and the protected checkpoint. The owner must reconfirm after a
grant or checkpoint change, including after restart. Create and update
require their individual write rights and the read rights for the returned
record. Replay applies current rights again. Transport invocations cannot
use this local-owner host. This is a procedural authority boundary under the
same operating-system identity.

### D2c internal Graph delivery

The records host returns an additive `entity_ref` in record results. A
single workspace adapter projects every authorized declarative module as
`record_<56 hex digits>:record:<record ID>`. The module token is derived
from the complete approved definition ID. The record token is the existing
local ID. Source operations keep their existing structured `ref` values.

`sync_graph` uses the registered record source and the shared Graph node
registry. It requires the explicit `graph.sync` right and both read and
write effects. `link_graph` uses the existing Graph relationship types,
direction rules and endpoint constraints. Each declarative endpoint
requires its current read, link and write permissions. For example, an
authorized owner can link a delivered record to a Notes entity with the
existing `RELATED_TO` type and traverse the edge from either endpoint.
The same logical edge keeps its UID on retry.

Record publication and Graph delivery are separate protected operations.
A record's Graph reference is resolvable after delivery of its current
source state. Pending source changes and Trash are hidden by the
authoritative resolver. Disable and revocation exclude the module and its
edges from ordinary Graph queries, including requests using previously
returned references or UIDs. Enable preserves the Graph identities and
edges. Grants are administered separately. Built-in resolvers participate
in the same workspace query composition.

The host and its Graph operations are internal source interfaces. VM
verification and independent acceptance are pending. Historical restore
keeps D2b3's original-path, single-line, exact-retry constraints.
