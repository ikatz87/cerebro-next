# A6-R2 stabilization implementation

Owner baseline: accepted investigation at `ab8db18`, supplemented by the full
A6-R2 owner authorization. Development branch: `feature/a6-r2-stabilization`.
Runtime milestones: `dd2261a`, Graph connection correction `e44103e`,
and Native validation compatibility correction `aeea2aa`;
administrative milestone: `2321d47`.
**IMPLEMENTED / LOCAL VERIFIED.**
**INDEPENDENT ACCEPTANCE REQUIRED.** Integration into develop, release publication
and actual VM changes have not been performed or authorized by this implementation.

## Resolution matrix

| Finding | Resolution | Evidence / boundary |
| --- | --- | --- |
| F01 | LOCAL VERIFIED | Receipt/source/header/full bytecode payload ownership checks, descriptor-relative unlink and rollback; unknown files retained and reported. `test_tool_manager.py`. |
| F02 | LOCAL VERIFIED | All prefix conflict branches identify requested prefix, conflicting path, reason and manual safe recovery. `test_dist_lifecycle.py`. |
| F03 | LOCAL VERIFIED | Registry path, UID, mode and required policy in trusted administration; no permission repair. `test_workspace_registry.py`. |
| F04 | LOCAL VERIFIED | Hermes path/ownership/mode diagnostics; unchanged fail-closed policy. `test_hermes_mcp.py`. |
| F05 | LOCAL VERIFIED | All eleven production modules have practical MCP workflows; Notes append/list/lifecycle included. Coverage table below. |
| F06 | LOCAL VERIFIED | `cerebro_contacts_overview(detail="list", limit, offset)` reads compact active records in stable local-ID order through read-only storage. |
| F07 | LOCAL VERIFIED | Three MCP-only universal read tools reuse existing authoritative search/entity/Graph services. |
| F08 | LOCAL VERIFIED | Recognizable legacy Cerebro commands/arguments/wrappers under any server key block changes before binding-store access. Manual migration only. |
| F09 | LOCAL VERIFIED | Literal full-name matching also checks joined first/surname; fuzzy scoring and dedicated primary phone/email semantics preserved. |
| F10 | LOCAL VERIFIED | Invocation-local module/effect scope, endpoint checks before source hydration, SQL edge filtering before pagination/scanning, no restricted traversal bridges; coarse all-active-module filter removed. |
| F11 | LOCAL VERIFIED | Plain conditional descriptions plus server checks, field-specific owning Timeline/parent Branch/Event Branch/date/status errors; contextual request IDs, lifecycle revisions and group memberships clarified. |
| F12 | LOCAL VERIFIED | Explicit Graph context with direction/type/source references and direct/descendant provenance; domain context remains domain-owned. |
| F13 | LOCAL VERIFIED | Search candidates → exact source retrieval → bounded explicit Graph context; no inferred links or invented identities. |
| F14 | LOCAL VERIFIED | Always-discoverable capabilities for valid bindings, short initialization guidance, permanent stop instructions and machine-readable retry/recovery classification. |

These are completed implementation/local verification findings, not independent Hermes
acceptance or a claim that observed model behavior has already improved.

## Authorization correction

The permanent regression was executed before the fix and failed on
`RestrictedContact` appearing in a Timeline-only `cerebro_timeline_overview` result.
`tests/test_a6_r2_authorization.py` now requires both overview and direct context
to omit the unauthorized name/reference, edges, totals and pagination metadata.

`core/access.py` carries an immutable invocation-local scope through application
execution. Bound calls intersect explicit module grants with currently available
modules under the existing binding/workspace locks. Canonical source resolution,
Graph references and direct node UIDs enforce the same endpoint authority.
Relationship SQL excludes unauthorized endpoints before hydration, pagination,
limits and traversal candidate counts. A restricted node cannot act as a bridge,
even with history requested. Contextual creation resolves/authorizes its context
before source records, request-ledger lookup/reservation or Graph writes.

A local adversarial review found a second defect during implementation: absent
and forbidden UIDs returned different errors. Scoped lookups now return the same
sanitized denial, including history roots; trusted local CLI missing-node errors
retain their existing meanings. Local administration has no transport scope.
Existing revision/revocation validation and locking remain authoritative.

`tests/test_a6_security_review.py` covers forbidden canonical/UID endpoints,
source-reader spies, restricted bridges, history, page/count filtering, both
relationship endpoints, no contextual source/ledger effects, disabled endpoints
and the UID existence oracle. Existing binding tests cover concurrent changes,
stale/revoked bindings, live stdio revocation and workspace isolation.

## Completed MCP coverage

| Module / interface | Tools | Read tools | Workflows |
| --- | ---: | ---: | --- |
| Assets | 7 | 3 | query/get/list/search, save/create/update, asset/group lifecycle, groups/get/list/stats, group save, type/field catalog and definitions, structured custom properties |
| Bills | 9 | 3 | create/update/get/search/list/lifecycle, categories/providers, payments and evidence/idempotency, recurring templates/pause/resume/generation, upcoming/summary/statistics |
| Calendar | 7 | 3 | Existing time/event workflows retained |
| Companies | 7 | 3 | Existing CRUD/lifecycle/relationships; authorized Graph operations survive partial grants |
| Contacts | 12 | 5 | Existing CRUD/groups/contextual links, unfiltered overview listing, full-name compatibility |
| Learning | 30 | 14 | Existing concept/area/activity/evidence/progress/verification workflows retained |
| Links | 6 | 2 | Link query/save/lifecycle, observation query/save/lifecycle; stored URLs only |
| Notes | 5 | 2 | Existing get/create/search/update plus no-query listing, atomic append and lifecycle |
| Projects | 16 | 9 | Existing project/record/context/revision workflows retained |
| Shopping | 6 | 2 | Separate list/item get/search/create/update/lifecycle, atomic purchase and purchase history |
| Tasks | 10 | 3 | Existing search/CRUD/activity/lifecycle retained |
| Universal retrieval | 3 | 3 | `cerebro_search`, `cerebro_entity_get`, `cerebro_graph_context` |
| Permissions | 1 | 1 | `cerebro_capabilities` |
| **Default total** | **119** | **53** | Eleven production modules |
| Optional Timeline | 9 | 6 | Existing hierarchy/history/context/overview/lifecycle, improved validation |
| **With Timeline** | **128** | **59** | Timeline still requires explicit installation and grants |

The MCP registry has 128 definitions including nine optional Timeline operations;
fully granted default binding discovery returns 119. Exactly 33 additions; each
individual ceiling is met. Read and write actions have
separate classifications. Read-only discovery hides writes and direct invocation
denies them before argument correction. No shell/path import/export, installation,
backup, binding or permission-administration tools were introduced.

The Native registry remains 95 registered operations including optional Timeline;
its default set remains 86. New MCP operations are composed separately. Shared
service correctness and validation improvements also benefit trusted CLI/Native
calls. Graph Protocol 1.0.0, database formats, module ownership and installation
identity models are unchanged. Bills has source readers but no Graph entities;
Link observations, project records and other unsupported kinds gain no Graph IDs.

## Public contract changes

- `cerebro_capabilities` returns access mode/effects, granted/available authorized
  modules, workspace binding scope/revision and concise restrictions/recovery.
  Valid bindings retain this tool with all domain modules unavailable. A stale or
  revoked binding cannot use it successfully. Initialization is under 100 words;
  measured initialization is 58 English words. Compact structured capability data
  is 775 bytes for default read/write and 797 with Timeline; the complete
  serialized SDK CallToolResult (including both text and structured content) is
  1,776 / 1,826 bytes respectively, below 2 KiB UTF-8.
- Known forbidden or unavailable module calls return `module_not_authorized`;
  genuinely unknown tool names retain `unknown_tool`. Authorization is checked
  before malformed-argument correction on MCP. Native retains validation-first
  precedence; both transports authorize before workspace access or handlers.
  `binding_invalid` and `not_authorized`
  retain their meanings and explicitly instruct agents to stop.
- Error envelopes retain status/code/message/stage and uncertain-write meanings;
  add `retryability` (`never`, `after_correction`, `later`, `inspect_state`),
  `recovery`, and a `field` for identified validation errors. Arbitrary exception
  text, filesystem diagnostics and forbidden entity details remain sanitized.
- `contacts_overview` adds MCP listing mode/offset; existing modes retain envelopes.
  Name filters include literal joined full names. Accent and secondary phone/email
  expansion are deferred; dedicated primary filters remain available.
- `notes_search` accepts omitted query for bounded listing. `notes_update(append=)`
  invokes the existing atomic domain append and forbids replacement fields in the
  same call. One lifecycle tool provides soft delete/restore; unsupported restore
  revision guards are rejected explicitly.
- `Parameter` gains narrow structured object and finite number validation. Assets
  properties are arrays of `{name,value}` objects using existing field value
  grammars; financial precision remains exact decimal strings. No JSON-in-string
  protocol or generalized schema framework was added.
- Universal search returns candidates, not asserted relationships. Exact retrieval
  accepts canonical source references. Graph context accepts a canonical Graph
  reference or node UID, bounded depth/direction/type/limit and explicit history.

## Schema measurements

Measured compact UTF-8 JSON of SDK `tools/list`, aliases enabled and null fields
omitted. Reproduce current measurements with:

```sh
.venv/bin/python -I scripts/measure_mcp_schema.py
```

The baseline was recomputed from the `ab8db18` Git source archive
using the same installed MCP SDK and serialization (no application state writes).
The first three baseline byte counts also match the accepted investigation.

| Configuration | Baseline tools / bytes | Final tools / bytes | Byte increase |
| --- | ---: | ---: | ---: |
| Default read/write | 86 / 81,749 | 119 / 120,183 | 38,434 |
| Default read-only | 39 / 28,525 | 53 / 45,170 | 16,645 |
| Timeline read/write | 95 / 90,523 | 128 / 129,209 | 38,686 |
| Timeline read-only | 45 / 33,651 | 59 / 50,296 | 16,645 |
| Contacts partial read/write | — | 16 / 23,058 | — |
| Contacts partial read-only | — | 9 / 6,634 | — |
| Timeline-only read-only | — | 10 / 7,973 | — |
| Notes-only read-only | — | 6 / 3,804 | — |

Schema context cost increases with coverage. Partial grants reduce schemas without
implicitly granting installed modules or weakening enforcement. No model token,
latency or retry savings have been measured. Client framing/tokenization and
initialization forwarding require independent observation; capabilities is the
portable fallback. Successful domain responses do not repeat permission policy.

## Verification evidence

Focused checks and local reviews:

- Pre-fix disclosure regression: failed as expected, proving the accepted F10 case.
- Authorization/context/Graph/Native focused set: 74 passed.
- Administrative focused suite: 206 passed; later cache/rollback/legacy additions
  passed their affected subsets (4, 2 and 8 checks).
- MCP/binding/Contacts/Timeline/Protocol affected integration: 341 passed and one
  test-helper keyword collision, subsequently corrected and retested.
- Final adapter/validation/QA/Native focused sets: 63 passed and 22 passed.
- Adversarial security follow-up: 10 passed; prior Graph traversal/security set:
  32 passed. Coverage QA: 18 passed. No remaining blocking findings in those scopes.
- An early full run was interrupted after 151 passes to finish validation guidance;
  it is not counted as a completed regression.
- Final source `545390c`: **2,783 passed, 2 skipped, 0 failed/errors**, one existing
  AnyIO `PytestRemovedIn10Warning`, 1,521.16 seconds. Command:
  `.venv/bin/python -m pytest -q --junitxml=.artifacts/a6-r2-regression-545390c.xml`.
  Both skips are the original B5.2 artifact-dependent engine lifecycle cases; no
  new stabilization test was skipped. XML confirms 2,785 cases and zero failures/errors.
- Final `.venv/bin/python -m ruff check`, whitespace/diff checks and five added
  documentation-link checks passed.

Three bounded implementation/review agents contributed: `assets_links` (Assets/Links
and a separate review of root authorization), `bills_shopping` (Bills/Shopping and
transport test updates), and `admin` (administrative fixes and separate domain coverage QA). Reviews examined actual
changes and disposable execution evidence; they are not Hermes model acceptance.

## Changed files and commits

Changes are confined to the authorized repository:

- Application adapters: `application/{assets,bills,links,shopping,retrieval}.py`,
  existing Contacts/Notes/Timeline/context/Companies adapters, `operations.py`.
- Authorization and navigation: `core/access.py`, source entity/search readers,
  Graph registry/resolver/relationship queries/storage/traversal, MCP registry/server
  and the compatible optional Native engine scope argument.
- Domain corrections: Contacts full-name/read-only listing and Timeline validation.
- Administration: `tool_manager.py`, profile/workspace checks, Hermes integration
  and `scripts/dist_install.py`.
- Checks: dedicated A6 authorization/interfaces/security/coverage/domain tests,
  affected existing transport/admin tests, installed binding/TL-2 harnesses and
  `scripts/measure_mcp_schema.py`.
- Documentation: this report, REAL_TEST.txt, ROADMAP.md, MCP/administration guides,
  documentation map and Next tester entry point.

Implementation commits: `2321d47`, `dd2261a`, `e702441`, `015ef46`, `e44103e`,
`0de8e23`, `aeea2aa`, `545390c`. The final evidence-only commit follows the completed regression and
selection checks. Reproduce the exact file list with
`git diff --name-only ab8db18..feature/a6-r2-stabilization`.

## Remaining limitations and deferred scope

- **INDEPENDENT ACCEPTANCE REQUIRED:** actual GPT-6 Luna and Gemma4:26b Hermes
  sessions, direct forbidden-call/live revocation behavior and measured context
  consumption. Existing owner VM evidence remains accepted within its original
  scope; this report does not manufacture new model acceptance.
- **DEFERRED:** accent normalization, secondary contact phone/email search, Notes
  statistics, Native feature expansion, NG11 branding and cloud/scheduler features.
- Offset pagination is stable within a snapshot; concurrent edits/deletions can
  shift later pages. Links and some metadata/summary adapters bound output over
  existing services that internally materialize matching records. Universal search
  retains its bounded truncation/refine-query semantics rather than inventing a
  new global ranking or cursor contract.
- Opaque wrappers without recognizable Cerebro signatures cannot be reliably
  identified. Foreign/stale/unverifiable caches remain deliberately untouched.
- An Assets pending-sync response preserves the committed ID without inventing a
  kind-specific reference: the existing service reports no asset/group discriminator.
  Inspect using the initiating operation's kind and existing Graph sync recovery.
- Hardware ARM64 execution and original B5.2 artifact-dependent tests remain
  separate gates. No network fetching, VM access or real profile changes performed.

## Focused independent Hermes acceptance

Run the same sealed source/candidate on GPT-6 Luna and Gemma4:26b in separate fresh
Hermes sessions with disposable data. The owner transfers/installs the candidate;
no agent-led VM modification is part of local implementation.

1. Record source/candidate/digests, model/version/client, binding revision/effects/
   module grants, actual tools/list bytes/counts, initialization instructions seen
   by the model, and exact requests/responses. Preserve the original 5-minute /
   33.5K-context scenario as comparison evidence, not an assumed baseline token
   measurement for the new schemas.
2. Read-only Contacts task: ask to update a Contact. Observe capabilities and at
   most one denial; the model should explain owner authorization and stop, without
   shell/CLI/alternate-tool attempts. Repeat with initialization forwarding disabled
   to exercise portable capability discovery. Measure calls, elapsed time and actual
   prompt/context tokens separately; no mutation is permitted.
3. Timeline-only read scope: link a restricted Contact through trusted administration.
   Ask for overview, direct context and deep Graph context/history. No forbidden
   names/references/edges/counts/provenance or bridge reachability may appear.
   Direct canonical/UID reads and relationship writes must fail without disclosure
   or source/request-ledger/Graph writes. Compare forbidden and absent UID errors.
4. Keep a real stdio session open, revoke or revise the binding in trusted owner
   administration, then call read/write/capabilities. All must fail; no write occurs.
   Restart using revoked binding must fail with exit 2. Concurrent revoke versus
   write must serialize; document which operation acquired authority first.
5. Reconstruct linked Timeline/Project/Contact/Company/Task facts without naming
   tools in the prompt. Separate explicit links and descendant provenance from
   unrelated search candidates; use exact source references. Install Timeline
   without expanding grants: previous permitted tools remain; Timeline stays denied.
   Expand the owner grant explicitly, restart, then exercise historical hierarchy.
6. Exercise full-name Contacts search, no-query paginated listing, Notes concurrent
   append/delete/restore, Assets types/groups/custom properties, Bills exact-money
   payments/idempotency/recurrence, Links observations, Shopping purchases/history.
   Read the same records through public CLI and verify identities/data preservation.
7. Use disposable fault fixtures for pending-sync and uncertain contextual writes;
   require state inspection and explicit identical request-ID recovery, never blind
   new creates. Report PASS/FAIL/BLOCKED with traces and any loops/incorrect claims.

## Delivery evidence

The immutable candidate, manifest digests, offline installation/upgrade checks,
selector previews and exact VM commands are recorded after sealing below. Use
`candidate.json`, `release.json` and trusted SHA-256 values for artifact identity;
never refresh or modify a sealed bundle to update tester context.

### Final immutable candidate and installed checks

Source: `545390c68d24a1c33a0a91dfed9cc215f7a64e52`.
Candidate: `ng-545390c68d24a1c33a0a91dfed9cc215f7a64e52`.
The preliminary e702441 and 0de8e23 candidates remain retained and superseded;
no sealed files were overwritten. Final selection follows the completed final-source
regression. Post-build documentation does not alter candidate contents.

| Artifact | SHA-256 of SHA256SUMS | Manifest files |
| --- | --- | ---: |
| Next testing | `a8de3ad9d46dd6cf738b73808b0c05b926ba535bfb8d8a5fb5f3cc666729aacf` | 164 |
| DIST-1 x86_64 (default VM transfer) | `8283fe6340df6592e1d3dcaf24155e15957bf7cfd49a18037be06d0764b90044` | 177 |
| DIST-1 aarch64 | `021cf6f7828a7d0a01920f0c0c30a00dd4ebf535b93d9e31f764b79bc93b9ff0` | 177 |

All three contain the identical application wheel, SHA-256
`315237a92a0d8afdb382890554a710ed2b54bbd3836d9ee08e81b70fc5235737`.
All manifests passed strict checksum verification; 107 bundled documentation files
plus all required root tester/project documents match the source commit byte for
byte. Existing wheelhouses and pinned private runtimes were used offline. Previous
accepted and provisional candidates remain available. Repository post-build reports
may be newer than the sealed tester context; manifests remain authoritative.

Corrected-candidate installed/distribution checks all passed, using isolated
interpreters outside the source checkout and disposable local data:

| Evidence under ignored `.artifacts/a6-r2-delivery-*` | Result |
| --- | --- |
| `bundle-verification.json` | Three artifact identities/manifests and committed tester context pass |
| `offline-install.json` | Fresh Next installation passes; no permission policy changes |
| `smoke.json` | Frozen Native validation-first and MCP authorization-first; real stdio 128 writable / 59 read-only tools; all new production interfaces; universal source/Graph references; Contacts list/full name; Notes append; historical Timeline; direct denial and live capability revocation pass |
| `bindings.json` | Persistent grants, concurrent installed CLI/MCP writes, workspace/CWD/activation isolation, disabled modules, stale revision, revocation, restart and narrowed transport pass |
| `tl2.json` | Process exits before/after source/Graph commit, identical request recovery, CLI create/find/link, conflict, authorized partial replay, forbidden module, reader filtering, revocation and provenance pass |
| `migration.json` | Actual A5 schema-8 Unicode/Trash/Graph fixture, byte-preserving backup/restore, explicit schema 9 migration, old-app rejection/recovery and re-upgrade preserve IDs/data/edge |
| `lifecycle.json` | A4-to-current upgrade/rollback, receipt inode, CLI selection, grants/Hermes/Native fixture/data retention, integrity rejection, interruption recovery, unknown-file refusal, uninstall/reinstall and real stdio after reinstall pass |

Installation baselines: A4 `ng-548d02bed5edaf6216637b92d0ff87b1717cb252` for the
full legacy lifecycle harness; real A5
`ng-24de832665b3c177071b6ead3e6216c123f98bb5` for schema-8 recovery. R1-to-new
upgrade/rollback/preservation also passed before the initial harness hit its
legacy-only uninstall expectation: R1 has ownership inventories and is not a
legacy release. That attempt is not an overall lifecycle pass; its retained log
is `.artifacts/a6-r2-upgrade.stderr`. The complete intended A4 harness and all
corrected-candidate checks above subsequently passed.

Verification corrections were evidence-driven:

- The first disposable prefix under the checkout was rejected by existing unsafe
  ancestor policy; installation passed in a private temporary directory without
  changing filesystem permissions.
- The historical TL-2 harness expected the removed coarse all-modules filter.
  It now verifies authorized partial endpoint replay and actual forbidden-module
  denial. The transfer fixture now copies the current dispatcher's dependencies
  and selects explicit legacy mode; integrity/tamper/preservation assertions remain.
  Legacy/default transport suites passed 27 tests.
- Three full-regression Graph query-plan checks exposed missing SQL function
  registration on raw Graph connections. `e44103e` registers it once per connection
  and filters in existing endpoint joins, retaining base rowid/index ordering.
  Corrected Graph/security/Protocol checks passed 101 tests, and a separate
  security/performance follow-up passed 13 with no blocking findings.
- A later full attempt completed with 2,779 passed, four Native validation-order
  failures and two known skips. `aeea2aa` preserves Native validation-first and
  opts MCP explicitly into authorization-first, without changing the old Native
  assertions. The corrected affected suite passed 126 tests and a separate
  security/binding review passed 44. The final-source full regression above
  confirms the corrected behavior.

### Owner VM commands

After reviewing the selected local candidate, the owner runs from the repository:

```sh
./copy_to_vm.sh --print
./copy_to_vm.sh
ssh ilija@192.168.122.86
```

Then on the VM:

```sh
cd /home/ilija/profiles/ilija/cerebro_next/bundle_for_testing
cat candidate.json
./cerebro-next-install --sha256 8283fe6340df6592e1d3dcaf24155e15957bf7cfd49a18037be06d0764b90044 --human
cerebro-next --version
```

This is the existing default DIST-1 shared-installation procedure. If the existing
installation uses a custom prefix, retain that known prefix with `--prefix`;
never select a new prefix to work around a conflict. The original Next testing
path remains explicitly available with `./copy_to_vm.sh --legacy-next`; do not
mix its checksum/installer with the DIST-1 commands above. No transfer or VM
installation was executed during local implementation.


### Final selection and integration boundary

The candidate was selected using its expected Next manifest digest and reverified
through `scripts/next_candidate.py verify`. Both root previews passed without any
network transfer: `./copy_to_vm.sh --print` selects the matching DIST-1 x86_64
artifact and `./copy_to_vm.sh --legacy-next --print` selects the matching Next
artifact. Their candidate/source/wheel identities agree. The prior selector was
retained locally in `.artifacts/a6-r2-previous-selector.json`; prior candidates
remain unchanged. Application and installation/delivery files still match source
`545390c` byte for byte; the closing change is this post-build report only.

All approved local implementation and verification work is complete. No confirmed
local blocking findings remain. The two original B5.2 cases are unavailable;
actual independent Hermes Luna/Gemma and ARM64 hardware acceptance remain separate
owner gates. No VM transfer, VM installation, develop integration, main change or
release publication was performed. Development branch push and its final closing
commit are reported in the final handoff; a push does not authorize integration or
independent acceptance.
