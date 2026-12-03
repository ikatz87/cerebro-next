# A6-R2 stabilization investigation

Date: 2026-12-03. Investigated source: `778aa83382f812fe732c48c1c24fdf974e88278d`.
Scope: investigation and proposed implementation only. No application changes,
VM access, installation changes, candidate preparation, or subagents.

The architecture does not need redesign. The highest priority correction is an
endpoint authorization defect: a Timeline-only MCP binding can retrieve a linked,
ungranted Contact's name and canonical reference through `timeline_overview`.
The reported F10 tool disappearance is also reproduced, but removing its coarse
filter without replacing endpoint enforcement would expand this exposure.

## Evidence and acceptance boundaries

The owner's A6-R2 request confirms independent agent-lab VM exercise of shared
installation, isolated workspaces and persistent identities, independent Hermes
bindings, CLI activation independence, cross-workspace read/write isolation,
module installation isolation, explicit grant expansion, Timeline hierarchy and
historical events, Timeline links to Contacts/Companies, read-only tool filtering,
data preservation during MCP uninstall, persistent revocation, and rejection of
revoked-binding startup with exit 2 and `MCP binding is revoked.` These results
remain acceptance constraints; they do not cover every tool or endpoint.

Original Hermes tool-call traces, exact F09 arguments, and the complete independent
series artifacts were not supplied. Local reproductions below establish current
source behavior, not the exact cause of every original VM event. Direct forbidden
calls and revocation during a running real Hermes session remain independent
acceptance gaps, despite passing local transport tests.

Relevant contracts reviewed: [workflow](../../WORKFLOW.md),
[ARCH-1 baseline](../ARCH1_BASELINE.md), [Protocol 1.0.0](../graph/PROTOCOL_V1.md),
[Native standards](../NATIVE_TOOL_STANDARDS.md),
[AI retrieval/search](../AI_NATIVE_ARCHITECTURE.md),
[CLI discovery](../CLI_DISCOVERY.md), [Timeline TL-1](../TIMELINE_TL1.md),
[TL-2](../TIMELINE_TL2.md), [A6 procedures](A60_ACCEPTANCE.md), and
[previous registry investigation](A61_R1_VM_INVESTIGATION.md).
Architecture, data ownership, existing CLI/JSON contracts and Graph v1 remain
fixed. Native integration expansion/deprecation and NG11 naming remain separate
owner decisions. Repository acceptance headings predate the newly supplied VM
evidence; this report records its bounded scope without rewriting old results.

Severity: HIGH blocks Alpha through authorization exposure or the owner's required
AI usability/coverage criteria; MEDIUM impairs reliable normal use; LOW is bounded
cleanup. A proposed improvement is not itself a confirmed domain defect.

## Findings and minimal corrections

| Finding | Classification | Severity | Evidence, root cause, and proposed correction |
| --- | --- | --- | --- |
| F01 | Confirmed application defect | LOW | A real Python import with bytecode enabled leaves `__pycache__/__init__.cpython-312.pyc` after managed uninstall. `tool_manager.uninstall` removes only `FILES` and the receipt, then removes an empty directory. Add conservative cache ownership validation and report retained unknown files. Never recursively delete the plugin tree. |
| F02 | Environmental issue; public interface issue | MEDIUM | Synthetic `.cerebro` ancestor reproduces `prefix_conflict` before destination creation. `dist_install.initialize` reports neither requested prefix nor conflicting ancestor/marker. The original VM collision path is unknown. Report both paths, conflict kind, and a safe choice of another dedicated prefix; never remove a marker automatically. Cover the separate bundle/prefix and public-command/prefix collision branches too. |
| F03 | Environmental issue; public interface issue | MEDIUM | Existing VM evidence identifies registry ancestor `.local/state` mode 0775. Current `_check_directory` rejects it with a generic workspace-directory message. Local 0775/0755 regression cases pass. Add caller context identifying the registry ancestor, observed mode/ownership and required policy; suggest inspection and an owner-authorized targeted correction or a safe XDG location. Preserve fail-closed behavior. |
| F04 | Environmental issue; public interface issue | MEDIUM | A disposable Hermes `profiles` directory at 0775 reproduces the same generic `unsafe_permissions`. `hermes_mcp.profile_directory` passes only a stat result to the shared checker. Add the actual Hermes path and reason at the integration boundary. Native manager's bounded ancestor exception is a different policy; do not copy it into MCP or infer that the original VM permissions were safe. |
| F05 | Missing functionality | HIGH | Production registry contains no Assets, Bills, Links or Shopping group/operation registrations. Installed/granted status does not manufacture tools. Add compact MCP domain interfaces over existing services; the matrix below separates gaps from exclusions. |
| F06 | Missing functionality; public interface issue | MEDIUM | `contacts_search({})` fails minimum-properties validation; `query=""` fails schema validation; `{limit:2}` reaches `find_contacts` and fails because a query/filter is required. CLI `contacts list` exists, but its service is unbounded and uses the writable access path. Extend existing `contacts_overview` with `detail="list"`, bounded `limit`/`offset`, compact records and pagination metadata, using read-only database access. Describe it explicitly as listing all contacts without a search term. No new tool or magic query. |
| F07 | Public interface/discoverability issue; missing MCP functionality | MEDIUM | CLI has universal `search`, `entity get`, and `graph context`; the Native/MCP registry has no equivalent universal operations. Existing domain descriptions do not provide a complete route. Add a small authorized read interface to these existing services after endpoint authorization is fixed; preserve references and search/edge distinctions. No Graph Engine correctness defect established. |
| F08 | Public interface/discoverability issue | MEDIUM | YAML rendering retains `cerebro`, an unrelated server, and a new `cerebro-next`. Administration checks ownership/conflict only for the exact managed key. Detect likely legacy Cerebro command/argument signatures under any key, including wrappers that require manual inspection; report ambiguity before binding/configuration mutation. Supply a previewed, explicitly authorized migration or a manual procedure. Never silently adopt or delete the unmanaged entry. |
| F09 | Public interface issue reproduced; original incident not reproduced exactly | MEDIUM | `query="Ana Petrović"` finds a contact with separate fields; `name="Ana Petrović"` and `query="Ana Petrović",city="Novi Sad"` return none. Separate first/surname filters work. `find_contacts` changes query semantics when any literal filter is present and checks each name part separately. CLI and Native calls agree. Clarify schema immediately; propose matching a full-name value against the joined name as well as individual parts, retaining literal AND semantics when filters exist. Obtain the original arguments before attributing the VM failure. |
| F10 | Confirmed application defect | HIGH | Exact 86/83/95 counts and the three missing tools reproduced. `mcp_server.permitted` requires every active module to be selected for four Graph-wide tools. Additionally, `timeline_overview` is absent from that set but calls `queries.context` internally, exposing an ungranted linked Contact. Replace the coarse rule with endpoint-aware authorization across direct and nested reads/writes. Do not merely restore tool visibility. |
| F11 | Public interface/validation issue | MEDIUM | A Branch with `parent_id` and no `timeline_id` reproduces `invalid_uuid: A valid entity UUID is required.` Top-level schema requires only kind/title; domain creation validates missing `timeline_id` as an unnamed UUID. Root Branch creation requires `timeline_id`, with `parent_id` omitted/null; `parent_id` is a Branch, not a Timeline. Publish kind-dependent requirements and safe field-specific errors. Event creation without `occurred_at` also loses its specific explanation in generic translation. |
| F12 | Public interface/discoverability issue; agent behavior | MEDIUM | Owner reports guided recovery; existing Timeline `context` already returns explicit edges with direct/descendant provenance and canonical references. Projects `context` retrieves project records, not a general Graph neighborhood. Explain the distinction and route to existing retrieval/Graph services. No evidence that missing speculative links should be created. |
| F13 | Public interface/discoverability issue; agent behavior | MEDIUM | Owner reports failures to reconstruct cross-domain context, but no exact failed call sequence was supplied. Static inventory confirms domain-specific context and absent universal MCP discovery. Use canonical references and a bounded search → exact read → explicit Graph context route, labeling search hits as candidates. The alleged Graph defect is not reproduced. |
| F14 | Public interface/discoverability issue; agent behavior | HIGH | Read-only discovery reproduces 39 versus 86 tools. Direct valid write calls already return `not_authorized`, but only “This operation effect is not authorized.” No capability tool or MCP initialization instructions identify effective read-only access. Add a compact current-permissions tool and short initialization instructions; classify denials and instruct the agent to stop. Filtering and server enforcement remain mandatory. |

### F01 cleanup ownership boundary

The fixture imported a managed plugin, added `personal.txt`, and uninstalled it.
Observed retained entries were `personal.txt`, `__pycache__`, and the compiled
`__init__` cache. The personal file remained unchanged. Manifest generation itself
disables bytecode temporarily; an ordinary Hermes import can still generate it.

Only consider direct cache entries derived from the receipt-owned `__init__.py`.
Before removing source/receipt, validate the cache directory and file identities:
real directories/files, current UID, no symlinks/hardlinks, no unsafe write modes,
recognized interpreter cache filename, valid header, and source validation against
the managed source where possible. Filename and UID alone do not prove ownership.
Unverifiable, foreign, stale or unexpected entries must be retained and reported.
Use descriptor-relative operations and identity rechecks; remove directories only
when empty. Prefer preserving a questionable cache over deleting user content.
Cache deletion must fit existing uninstall compensation/backup behavior. Disabling
bytecode during Cerebro-owned imports prevents new management caches but cannot
guarantee Hermes import behavior.

### F09 exact synthetic arguments and results

Seed through `cerebro_contacts_create`:
`{"name":"Ana","surname":"Petrović","city":"Novi Sad","email":"ana@example.org","phone":"+381 64 123-456"}`.
All entries below are arguments to `cerebro_contacts_search` on that workspace.

| Arguments | Current result |
| --- | --- |
| `{"query":"Ana Petrović"}` | Contact found |
| `{"name":"Ana Petrović"}` | Empty |
| `{"query":"Ana Petrović","city":"Novi Sad"}` | Empty |
| `{"first_name":"Ana","surname":"Petrović"}` | Contact found |
| `{"query":"ANA PETROVIĆ"}`, `{"query":"Ana"}`, `{"query":"Petrović"}` | Contact found in each call |
| `{"query":"Ana Petrovic"}` | Contact found through current fuzzy threshold; this does not establish accent-insensitive matching |
| `{"phone":"38164123456"}` | Contact found through digit normalization |
| `{"query":"+381 64 123-456"}` | Empty; free query searches full name, primary email, tags and related names, not phone |
| `{"email":"ANA@EXAMPLE.ORG"}`, `{"query":"ANA@EXAMPLE.ORG"}` | Contact found in each call |

CLI `contacts search --query 'Ana Petrović'`, `--name 'Ana Petrović'`, and
`--query 'Ana Petrović' --city 'Novi Sad'` produced the same respective matches.
Dedicated phone/email filters cover primary fields; secondary field expansion
and accent normalization need separate compatibility decisions. Do not silently
change fuzzy scoring, Unicode storage, or identity selection during stabilization.

### F10 security reproduction

In a disposable registered workspace, install Timeline and Contacts; create a
Timeline and Contact named `RestrictedContact NotGranted` using trusted local
administration. Explicitly relate their returned references with `RELATED_TO`.
Authorize a read-only persistent binding with `modules=["timeline"]`.
Invoke actual server `tools/list` and `tools/call` handlers:

1. `cerebro_timeline_context` is hidden; a direct call is rejected.
2. `cerebro_timeline_overview` is visible.
3. Calling overview with the Timeline ID succeeds and returns both
   `RestrictedContact` and its `contacts:contact:ID` reference.

This is a confirmed module-grant read disclosure within one workspace, not an
observed cross-workspace escape. `queries.overview` calls `context`, which resolves
peers through workspace availability and `get_entity`; those checks do not carry
the MCP binding's selected module set. Existing tests exercise partial-grant
filtering but do not cover this nested read. Retain this scenario as a regression.

## Public CLI and Native MCP coverage matrix

Counts are registered domain operations, including the two Contacts contextual
operations. Native and MCP use the same current production registry. MCP discovery
then applies binding, availability and effect filters; registration counts are not
a guarantee that a partially granted binding sees every listed operation.
Public command names were enumerated from the registered Click/Typer command tree,
not inferred from installed module names.

| Module | Public CLI functionality | Native / MCP registered tools (read) | Missing operations and intentional boundaries |
| --- | --- | --- | --- |
| Assets | Asset create/get/list/find/search/update/delete/restore; type create/list/get; custom field add/list/get; group CRUD/search/stats/Trash | 0 / 0 | Entire domain missing from tools, including group/type/field discovery. Existing Graph asset/group support is not tool coverage. Filesystem import/repair and installation stay trusted administration. |
| Bills | Bill CRUD/list/search/Trash lifecycle; categories; providers; recurring template CRUD/pause/resume/generate/upcoming; payments add/list/summary/lifecycle; status/statistics/compare | 0 / 0 | Entire domain missing, including recurring generation and payment workflows. Bills declares no Graph entities: reuse source references for exact retrieval, never invent Graph support or change its domain model. |
| Calendar | CRUD/list/find/search/lifecycle/Trash; now; month/week/today/tomorrow/upcoming/past | 7 / 7 (3) | Tools: now, search, get, create, update, delete, restore. Named date-window CLI shortcuts/Trash convenience views have no dedicated tools; prefer existing search filters and exact get instead of alias tools. |
| Companies | CRUD/list/find/search/delete/restore; Graph CLI for relationships | 7 / 7 (3) | Tools cover search/get/create/update/lifecycle and Graph relationships/relate. Partial-grant availability is broken as F10 describes. General traversal and relationship removal are not provided by these two tools. |
| Contacts | CRUD/list/find/search/delete/restore; stats/recent/audit/Trash; relation removal; group management; import/export | 12 / 12 (5) | Ten Contacts tools plus context_contacts/context_types. No unfiltered paginated list. Import/export of host paths remain intentional administrative exclusions; domain symmetric relations differ from Graph edges. |
| Learning | Concepts, areas/hierarchy, sessions, evidence, memberships, verification/history, progress/history, context/search/status | 30 / 30 (14) | Core domain covered; CLI status/skill and aliases are not separate tools. Context summarizes Learning-owned records; it is not cross-module Graph traversal. No new Learning feature scope. |
| Links | Link CRUD/list/find/search/lifecycle; observation create/get/list/find/update/lifecycle | 0 / 0 | Entire domain missing, including observations. URLs are stored data; MCP coverage must not introduce fetching/network dependencies. Observations are not automatically Graph nodes. |
| Notes | CRUD/list/find/search/recent/append/pin/unpin/stats/Trash | 4 / 4 (2) | Tools cover create/get/search/update, including category/tags/pinned fields. Pin/unpin is available through update. Unfiltered listing, atomic append, stats and soft delete/restore lack direct registered operations. Read followed by full-content update can emulate append but is not equivalent to atomic append under concurrency. These are gaps, not proven intentional exclusions. |
| Projects | Project CRUD/search/summary/stats/context/lifecycle; record CRUD/search/recent/history/revisions/rollback/Trash | 16 / 16 (9) | Core project/record/revision workflows covered through compact context/overview/lifecycle tools. Context is project-local. Project records support source retrieval but are not Graph nodes. No separate tools for CLI aliases/convenience views. |
| Shopping | List create/get/update/list/lifecycle; item add/get/edit/search/buy/history/lifecycle; Trash | 0 / 0 | Entire domain missing, including purchases/history and list/item distinctions. Both list/item Graph declarations already exist; preserve their separate identities and soft deletion. |
| Tasks | CRUD/list/find/search/start/finish/reopen/lifecycle/stats/Trash | 10 / 10 (3) | Core task workflow covered. `list`/`find` and Trash convenience names need no alias tools where search/get cover them. Finished versus deleted meanings must remain distinct. |
| Timeline (explicit opt-in) | Timeline/Branch/Event create/get/update/search/list; hierarchy/events/context/overview/lifecycle | 9 / 9 (6) | Core TL-1/TL-2 coverage; F10/F11 defects apply. Not one of the eleven default modules. No scheduler, task ownership, automatic entity duplication or inferred relationships. |

Default registered total: **86**, including **39 reads**. Timeline adds **9**,
including **6 reads**, giving **95/45** when fully granted. Installing Timeline
without updating an existing full default grant removes the reported three tools
and yields **83** in the writable profile. The read-only total and the writable
total must be tested separately after changes.

All modules intentionally exclude application/workspace installation, binding
administration, permission changes, arbitrary shell execution, and filesystem
backup/restore from agent domain tools. Skill/status CLI wrappers need not become
individual tools. Other omissions above are gaps or compact-interface choices,
not retroactively declared intentional exclusions.

## Proposed authorization and fail-fast design

### Effective permissions and discovery

Add one MCP-only read tool, provisionally `cerebro_capabilities`, visible for every
valid binding even if no granted domain module is currently available. Return
effective effects (binding intersected with transport), granted/usable modules,
binding revision and scope, and a concise denial/recovery policy. Do not return
binding secrets, other workspaces, ungranted entity metadata or an enormous command
catalog. An optional authorized module selector can return its supported primary
operations and domain prerequisites. Do not pass CLI `capabilities` output through
unchanged: it describes workspace installation, not effective binding authority.

The installed MCP SDK's `Server` accepts `instructions` and includes it in
`create_initialization_options`. Use a short session introduction naming effective
read-only/read-write access and instructing a permissions check before changes.
This is supported locally; whether Hermes forwards it to Gemma is an acceptance
test, not an assumption. The tool is the portable fallback for clients/models
that omit initialization instructions. Do not rely solely on resources, prompts,
tool annotations, or a description attached to forbidden tools.

Revalidate capability calls and all domain calls against the persistent binding.
A stale or revoked session must not receive a successful capability response.
Do not expose forbidden writes to explain denial. Read-only filtering stays intact.

### Denial and retry contract

Preserve existing `status`, `error.code`, `message`, `stage` and uncertain-commit
meanings. Add safe structured fields such as `retryability`, `recovery`, and, for
correctable validation, `field`/`required_fields`. Proposed vocabulary:

| Situation | Code and retryability | Agent instruction |
| --- | --- | --- |
| Valid write call through read-only access | Existing `not_authorized`; `never` in this session | “Action denied. This workspace binding is read-only. Do not retry or search for alternative execution methods. Inform the user that authorization from the workspace owner is required.” If only the transport is narrowed, accurately name effective read-only transport access. |
| Known operation or endpoint outside module grant | Dedicated `module_not_authorized`; `never` | Stop. Owner must explicitly grant access; no CLI/shell workaround or automatic grant expansion. Do not disclose the forbidden entity's existence. Preserve `unknown_tool` for genuinely unknown names. |
| Revoked, stale or invalid binding | Preserve `binding_invalid`, add safe reason where known; `never` | Stop this session. Owner must inspect/re-authorize/restart through trusted administration. Do not suggest retrying the same invalid binding. |
| Missing/invalid argument | Existing validation code; `after_correction` | Identify the field and expected value or missing requirement. Permit one corrected request; never advise blind retries. |
| Workspace busy or known pre-execution temporary failure | Existing code; `later` | Bounded retry only where no write could have committed. |
| Committed pending sync, incomplete or unknown commit | Preserve existing status/code; `inspect_state` | Inspect state and follow existing identity/request-id recovery; never automatically repeat a create. |

For known tools, transport authorization should precede domain argument correction
so malformed unauthorized calls cannot invite a retry loop. Keep generic messages
for unknown names and sanitize diagnostics; do not publish arbitrary domain
exception text or host paths in agent responses. Rich environmental path diagnostics
belong in trusted CLI/install administration. No denial text is added to successful
domain responses.

### Endpoint enforcement and cross-module context

Carry immutable effective module/effect scope through the MCP application boundary.
Use existing Graph SDK/resolver interfaces and source readers; keep Graph Protocol
1.0.0 unchanged. Explicit reference and node-UID inputs must resolve through the
same authorization check. A direct unauthorized endpoint is denied before source
retrieval or mutation. For relationship creation, authorize both endpoints before
any domain create/request-ledger/Graph write, then retain existing lock and lifecycle
checks. For contextual create, authorize the context module before creating Contacts.

Reads must restrict edges, peers, nested summaries and traversal to authorized
modules before hydration and pagination. Unauthorized intermediates must not become
traversal bridges. Exclude restricted data from totals, pagination metadata, failed
module lists and provenance as well as records. Post-filtering the final JSON is
insufficient. Audit both `timeline_context` and `timeline_overview`, company Graph
operations, contextual Contacts, and new generic tools. Learning/project-local
context remains within its existing domain contract.

Once these checks pass, remove the all-active-modules prerequisite. Installation
of an ungranted Timeline must leave previously authorized company/contact operations
available, while a call targeting Timeline is explicitly denied. Grants never grow
implicitly. Dynamic availability/revision changes remain fail-closed under the
existing serialized authorization/operation locking.

Reuse universal search, exact entity retrieval and bounded Graph context through
at most three compact read tools rather than domain-by-domain Graph duplicates.
For each search result, preserve the authoritative reference and identify it as a
candidate. Graph results identify explicit edges, direction/type and source;
Timeline keeps direct versus descendant provenance. Read source records to assess
relevance. A search match never creates or proves a relationship. Do not treat
non-Graph source references such as Bills or project records as Graph nodes.

## Tool budget and implementation boundaries

Proposed additions require demonstrated acceptance value. Reuse existing names
for Contacts listing, full-name clarification and Timeline validation. Replace
the existing Graph filter rather than add alternate authorized/unrestricted tools.
Keep the accepted Native integration frozen: prefer explicit trusted MCP registry
composition for new operations, using existing `ToolRegistry`/`Operation` patterns.
If shared registration would expand Native manifests, obtain that scope decision
first; do not let MCP work silently change the frozen Native surface.

Planning budgets, not implemented counts:

| Addition | Proposed maximum new tools | Reason |
| --- | ---: | --- |
| Effective capabilities | 1 | Permission awareness across all modules |
| Universal search / exact read / Graph context | 3 | Expose existing public functionality across domains |
| Assets | 7 | Search/get/create/update/lifecycle across supported entities plus separate read/write type-field catalog interfaces |
| Bills | 9 | Search/get/overview, create/update/lifecycle, payment changes, recurring operations, category/provider changes; reads remain in compact read interfaces |
| Links | 6 | Search/get/create/update/lifecycle covering links/observations plus compact overview if needed |
| Shopping | 6 | Search/get/create/update/lifecycle for lists/items plus purchase/history workflow; separate effect classifications |

These ceilings total **32** additions: at most **118** default writable tools or
**127** with Timeline before separately approved Notes coverage corrections.
CRUD selectors/action enums must retain clear schemas; never mix read and write
actions under a read-classified tool. Existing search/get/overview should absorb
read variants wherever practical. Final schemas may reduce counts; increasing a
ceiling requires evidence and owner review. Notes gaps need a scope decision:
recommend search/update extensions for listing/append and one lifecycle tool if
included. Statistics can remain deferred; including it requires its own justified
schema/tool budget. Do not count existing pin/unpin support as a gap.

The current `Parameter` supports string/integer/boolean/array, not object maps or
general numeric values. Assets custom properties and some financial inputs need
careful schema mapping to existing validators, not JSON-in-string workarounds or
invented APIs. If structured object support is necessary, keep it narrowly scoped
and test nested validation. This is a coverage dependency, not approval for a new
abstraction framework. Exact operation names/shapes remain implementation design.

Measured baseline: compact UTF-8 JSON of `{"tools":[...]}`, using the installed
SDK's `Tool`/`ToolAnnotations` serialization with aliases and no null fields, is
**81,749 bytes for 86 default tools**, **28,525 bytes for 39 read-only tools**,
and **90,523 bytes for 95 tools with Timeline**. The default median definition is
732 bytes. As a planning illustration only, 32 definitions at that median would
add about 23.4 KB, roughly 29% of the default baseline; action-rich schemas may
cost more. Client framing, tokenization and actual prompt inclusion can differ.

No model-token savings are measured. Target short initialization guidance under
100 English words, a default capability result under 2 KiB UTF-8, and no repeated
policy on successful calls. Measure compact serialized schema bytes and actual
Hermes/Gemma prompt tokens before/after each stage. Thirty-two added schemas may
be substantial for a small model; do not claim compression from tool count alone.
Keep module selection available through explicit owner-managed grants/transport
selection. If routing/schema cost fails acceptance, simplify overlapping operations
within the approved scope; do not hide required functionality or add dynamic tool
loading machinery without evidence.

## Focused verification performed

Two focused pytest invocations completed with **240 passed**, no failed/skipped
tests. Each reported the existing AnyIO `PytestRemovedIn10Warning` concerning
`CallSpec2`. The full application regression and independent reviews were not run.

```sh
.venv/bin/python -m pytest -q \
  tests/test_mcp_bindings.py \
  tests/test_mcp_server.py::test_unauthorized_write_and_structured_errors \
  tests/test_contacts_find.py tests/test_contacts_list.py \
  tests/test_workspace_registry.py::test_default_creation_with_vm_home_and_state_permissions \
  tests/test_hermes_mcp.py::test_unrelated_mcp_bytes_and_readable_file_preserved \
  tests/test_tool_manager.py::test_project_lifecycle_preserves_grants_modes_and_workspace
# 215 passed, 1 warning, 61.47s

.venv/bin/python -m pytest -q \
  tests/test_timeline.py tests/test_native_discoverability.py \
  tests/test_mcp_server.py::test_timeline_context_reference_integration_stdio \
  tests/test_hermes_mcp.py::test_unsupported_and_conflicts_never_create_binding
# 25 passed, 1 warning, 10.15s
```

Disposable one-off Python probes additionally exercised production registration,
all eleven module installations, bound discovery counts, exact Contacts arguments
and CLI parity, Timeline validation, legacy YAML rendering, prefix collision,
Hermes directory permissions, plugin import/uninstall, and the nested Timeline
authorization disclosure. They used temporary HOME/XDG/workspace/profile paths;
no personal data or installed VM paths. The security probe used the real MCP server
handlers and domain stores, not a mocked authorization result. It did not use a
real Hermes model session.

Local binding tests include direct hidden-write/module calls, stale revisions,
revocation after server creation, persistent configuration, workspace isolation,
serialization against concurrent revocation, and live stdio revocation through a
managed test launcher. Passing these does not cover the newly reproduced nested
endpoint defect or substitute for owner-run forbidden-call/live-revocation tests.

Source locations for reproductions and proposed corrections:
[MCP filtering/dispatch](../../cerebro/integrations/mcp_server.py),
[production registry](../../cerebro/native_tools.py),
[Contacts schema](../../cerebro/application/contacts.py),
[Contacts matching](../../cerebro/modules/contacts.py),
[Timeline schema](../../cerebro/application/timeline.py),
[Timeline validation](../../cerebro/modules/timeline/service.py),
[nested context](../../cerebro/modules/timeline/queries.py),
[error translation](../../cerebro/application/operations.py),
[Hermes configuration](../../cerebro/integrations/hermes_mcp.py),
[Native cleanup](../../cerebro/tool_manager.py),
[directory policy](../../cerebro/core/profiles.py), and
[installation collisions](../../scripts/dist_install.py).

Probe corrections: the first count probe stopped at reauthorization because a
second profile required explicit `share=True`; a fresh single-profile probe then
confirmed 95. The initial cache probe inherited bytecode suppression from installer
imports and produced no cache; rerunning with ordinary bytecode-enabled import
reproduced F01. Neither correction changed application code or security policies.

## Staged implementation and acceptance criteria

Implementation starts only after owner review of this scope. Each stage is a
small reviewable change with focused tests. Do not modify the existing VM.

1. **Authorization correction and regression capture (F10).** First add regression
   evidence for the overview disclosure. Enforce both endpoints and every nested
   context path; preserve direct and stdio denial, no forbidden metadata/side
   effects, workspace isolation, locking and live revocation. Then restore the
   three authorized operations when an ungranted module is installed. Test partial
   Timeline/Contacts/Companies/Tasks/Projects grants, UUID and reference inputs,
   forbidden intermediates, pagination, disabled modules and changed revisions.
   Security-sensitive implementation requires appropriate adversarial verification
   and any specialist review genuinely needed; this investigation used no agents.
2. **Permission awareness (F14).** Add capability discovery, accurate initialization
   guidance and denial classifications. Real stdio clients must see effective
   permissions. A read-only request to update a contact must produce a prompt
   authorization explanation without attempted alternative execution. Measure
   time/tool calls/context against the reported five-minute/33.5K-token session;
   proposed target: owner explanation after capabilities and at most one denied
   call, with no mutation. Revoke a running session and verify the next direct
   read/write/capability call fails without writes. Restart must reject exit 2.
3. **Diagnostics and safe migration (F01–F04, F08).** Add path/reason-specific
   administrative errors; test mode/UID/symlink/ancestor variants without chmod.
   Preview legacy entries before authorization, back up configuration, require
   explicit consent for exact replacement/removal and preserve unrelated bytes.
   Manual migration: stop the profile session, back up its configuration, inspect
   the exact unbound Cerebro entry, explicitly remove/disable only that entry,
   then run managed installation with reviewed grants and restart/inspect tools.
   Test interruption, concurrent edits, custom server names and unmanaged entries.
   Cleanup tests must retain unrelated files, foreign caches and symlink targets.
4. **Listing, full-name search and validation (F06, F09, F11).** Add paginated
   no-query Contacts listing with stable ID order and no migration/write access.
   Preserve existing overview/search envelopes for existing modes. Test empty,
   exact-full-page, continuation, bounds, Trash and updates between pages; document
   offset paging's concurrent-change limits. Test full names, components, case,
   primary phone/email and mixed filters through CLI/Native/MCP with exact arguments.
   Timeline Branch requires timeline_id; Event additionally requires occurred_at;
   root/nested parents and forbidden fields receive named errors with zero writes.
   JSON Schema conditional requirements may help capable clients, but plain field
   descriptions and authoritative validation must work when clients ignore them.
   Review contextual mode/request_id fields, lifecycle expected_updated_at,
   Contacts group membership/confirmation, and other existing conditional contracts.
   Publish safe structured errors without weakening generic exception sanitization.
5. **Cross-module retrieval (F07, F12, F13).** Expose the three existing read routes
   with endpoint scope from stage 1. Test exact reference round trips, directed and
   symmetric edges, direct/descendant provenance, search candidates without edges,
   missing/deleted records, bounded output and no speculative writes. Compare CLI
   results within the granted scope. Guided and unguided Hermes tasks must recover
   linked Timeline/Project/Contact/Company/Task facts and distinguish unrelated hits.
6. **Production module MCP completion (F05).** Implement missing modules separately,
   reusing domain services and the stated tool budgets. Each must support create,
   exact read, search/list, update, meaningful lifecycle and its essential domain
   workflow: Assets types/properties/groups; Bills payments/recurrence/providers;
   Links observations; Shopping lists/items/buy/history. Verify CLI interoperability,
   canonical references only where supported, bounded results, read-only filtering,
   explicit grants, permanent denial, pending/uncertain writes and no host-path
   escape. Decide the small Notes gap scope before declaring coverage complete.
7. **Integration and delivery.** After authorized integration and successful focused
   checks, run affected Protocol v1 compatibility and shared Graph tests, plus
   broader checks only as justified by changed shared behavior. Update tester
   context; commit reviewed runtime changes on develop only when authorized; build
   a fresh immutable local candidate from the existing offline wheelhouse; verify
   SHA-256, selector and `copy_to_vm.sh --print`. Owner transfers/installs/tests on
   the VM. Capture exact Hermes arguments, model/version, permissions, counts,
   schema bytes and measured context cost. Preserve previous candidates for rollback.

No production deployment, release publication, branding transition, automatic
permission repair or migration of the real Hermes profile is authorized here.

## Alpha blockers and deferred improvements

Blockers: F10 endpoint disclosure; F14 clear permission awareness/fail-fast behavior;
F05 practical domain usability for every default module; dependable contact listing
and actionable Timeline validation for the reported workflows; safe handling of
legacy configuration conflicts; and independent direct-forbidden-call/live-session
revocation acceptance. Cross-module discovery must pass the scoped real-model tasks
before closure. F02–F04 require useful diagnostics, not weakened permissions.
F01 is low priority and may retain unverifiable artifacts with a clear report.

Deferred: accent-insensitive search beyond existing semantics, expanded secondary
phone/email matching, automatic relevance/relationship inference, new domain
modules, scheduler/services/cloud features, generic tool-loading frameworks,
Graph Protocol changes, Native deprecation and NG11 naming. Broad CLI alias parity
does not justify extra tools. The independent scenario set supplied by the owner
must be retained; it does not establish personal 1.0 Alpha release approval.

Owner decisions before coding: approve the stages/budgets and MCP-only composition;
decide whether Notes lifecycle/append/listing/statistics gaps belong in R2; approve the
full-name literal-match compatibility expansion; and decide whether an explicit
legacy-replacement command is needed beyond detection plus the manual procedure.
Approval of implementation scope does not authorize integration, VM mutation or
release publication. No external Hermes review of this report or independent
acceptance of proposed corrections is claimed.
