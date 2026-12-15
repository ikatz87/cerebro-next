# Directory upgrade and VM retest

Hermes uses an owner-approved Linux x86_64 private VM and synthetic workspaces.
Record the candidate commit, SHA256SUMS digest, wheel digest, runtime identity,
previous release, workspace UUIDs and generation IDs. Use separate old and new
workspace fixtures and keep the binding store outside them.

## Storage and compatibility

| Surface | Before | Directory candidate |
| --- | --- | --- |
| Initialization | v1 with 11 owners, v2 with those owners and Timeline | v3 adds Places to v2; Inbox is outside all three sets |
| Organization source | Companies SQLite v1 | v2 retains the original tables and adds branch intents and separate central/local channels |
| Place source | Absent | Places SQLite v1 in `.cerebro/places/places.sqlite3` |
| Graph | SQLite v4, Protocol 1.0.0 | Same schema and protocol, with EMPLOYS and HAS_BRANCH_AT prepared during explicit init |
| Organization identity | `companies:company:UUID`, grant `companies`, MCP `cerebro_companies_*` | Same identities, canonical CLI `cerebro organizations`; hidden `companies` and `modules companies` remain callable |
| Contact identity | Numeric local ID, immutable entity UID, Contacts audit and native relationships | The same Contact can have multiple explicit organization links |
| Integration scope | Saved binding ID, revision, concrete modules, effects and sharing | New Places access requires a grant decision. Unbound default/all and the legacy native bridge retain their pre-Places ceiling. |

Ordinary reads of supported pre-upgrade stores preserve bytes. Before directory
preparation, Organizations can read v1 data. Its writes require the supported
schema. A confirmed init validates existing stores, receipts, Graph and versioned
init membership, upgrades Companies transactionally under Recovery, prepares
missing built-ins, registers both types and publishes the ready v3 marker. An
existing custom definition with either name stops the upgrade for owner review.
A repeated init preserves workspace identity, records, disabled state and
customized instructions. Unknown schemas, unsafe paths and unresolved Recovery
must be inspected before continuing. Legacy values retain their original meaning.
Only an explicitly selected source value and target can be structured.

## Installation and upgrade on the approved VM

Use the transferred architecture directory as `DIST1_BUNDLE`, its trusted
SHA256SUMS digest as `DIST1_SHA`, and an absolute private user-owned prefix
as `DIST1_PREFIX`. Keep the full previous DIST-1 installation and archive.
Perform the following validation in the transferred directory before installation.

```sh
(cd "$DIST1_BUNDLE" && sha256sum SHA256SUMS && sha256sum -c SHA256SUMS)
python3 -I -B "$DIST1_BUNDLE/multiarch_bundle.py" verify --bundle "$DIST1_BUNDLE" --sha256 "$DIST1_SHA"
```

For a fresh private test installation, use the verified installer without public launcher options.

```sh
python3 -I -B "$DIST1_BUNDLE/dist_install.py" install --bundle "$DIST1_BUNDLE" --sha256 "$DIST1_SHA" --prefix "$DIST1_PREFIX"
"$DIST1_PREFIX/bin/cerebro-manage" verify-runtimes
"$DIST1_PREFIX/bin/cerebro-manage" status
```

For the historical upgrade trial, use a disposable previous installation and a
workspace prepared by the old program. Seed both active and trashed organizations,
legacy fields, a Contact with personal data, person-to-person links and audit.
Retain a disabled built-in, customized instructions and an original limited or
old all binding. Record receipts, timestamps, Graph IDs and grant/revocation
state. Snapshot using the previous program, save its generation ID, then stop
workspace processes and upgrade the same private prefix.

```sh
"$DIST1_PREFIX/bin/cerebro" recovery snapshot --workspace "$WORKSPACE"
"$DIST1_PREFIX/bin/cerebro" recovery list --workspace-id "$WORKSPACE_UUID"
"$DIST1_PREFIX/bin/cerebro-manage" install --bundle "$DIST1_BUNDLE" --sha256 "$DIST1_SHA"
"$DIST1_PREFIX/bin/cerebro-manage" verify-runtimes
"$DIST1_PREFIX/bin/cerebro" -d "$WORKSPACE" workspace status
"$DIST1_PREFIX/bin/cerebro" -d "$WORKSPACE" organizations get "$COMPANY_ID"
```

Compare the old init marker, data and grant store after reads. Only after owner
confirmation, run `(cd "$WORKSPACE" && "$DIST1_PREFIX/bin/cerebro" init --yes)`.
Repeat it and compare bytes and IDs again. Repeat with the other historical
init version. Check `modules list`, enable/disable and rejection of individual
Places install/uninstall. Recovery of damaged retained storage requires a separate
owner decision. Capture the original error on type collision; keep the custom type.

## Directory, denial and Recovery

1. Create two branches in Požarevac and one in Kragujevac. Put a local complaint
   channel on exactly one branch. Ask for all addresses, then for a complaint in
   Požarevac. Both candidates must be offered. Select the branch without a local
   email. Check its empty local result and the separately labeled central address.
   Verify a second organization using the same Place has independent branch data.
2. Keep a Place unlinked and an online organization without Places. Create equal
   names and addresses as distinct records. Check city/address paging, invalid or
   half coordinate pairs, wrong direction, wrong type and a foreign workspace ID.
   Confirm a selected unchanged legacy channel or address, then test a stale value.
   Clear legacy collections and verify confirmed structured values survive.
   Pass a Place UUID with its hyphens written as `%2D` to branch-link. Expect
   `invalid_uuid` and unchanged branch, channel and Graph records.
3. Discover permitted types. End a chosen EMPLOYS link and create its replacement
   with the same Contact at another organization. Preserve other employments, audit
   rows, numeric ID, Graph UID and personal channels. Check Timeline contextual
   linking and an explicitly requested generic Contact–Place relationship.
4. With the existing limited and old all bindings, run standard MCP discovery,
   shared search, entity get, Graph context and branch queries including a known
   UID. Compare matched counts with and without unrelated branches. A read-only
   grant must deny writes. Run an ordinary managed update and compare the binding
   bytes and revision. Explicitly grant both endpoints and check the same calls.
   Revoke that synthetic binding and repeat a call on its existing server.
5. Inspect branch state on interruption before and after the Graph commit. Resolve
   any central pending mutation with the documented `recovery reprotect` procedure
   after inspecting persisted state. Resume the original organization/Place pair;
   compare the reserved UID and count. End and restore the original edge, then
   delete/restore the source organization and Place. Compare branch channels and
   effective Graph visibility in active and retained history. Snapshot and check
   the generation data/Graph identities again. A pending intent must reserve the
   exact organization and Place node UIDs even before the edge exists. On a copy
   with a conflicting reservation, validation must report the identity conflict.
   For a Place update, delete or restore with pending Graph delivery, repeat the
   same change after inspecting its ID. Check the outbox clears when delivery
   resumes and the source record and timestamps stay unchanged. Keep all histories.
6. Repeat the isolated Inbox checks in `REAL_TEST.txt`. Record host fixture results
   separately from installed behavior and the owner's acceptance.

## Data restore and program rollback

After an authorized trial, stop every process using the disposable workspace.
Retain the post-upgrade generation as well as the pre-upgrade generation. Use
the **candidate program** to verify and restore the selected pre-upgrade generation
at its original path. Explicit replacement preserves the displaced copy. Inspect
workspace UUID, old init and source schemas before selecting the previous binary.

```sh
"$DIST1_PREFIX/bin/cerebro" recovery list --workspace-id "$WORKSPACE_UUID"
"$DIST1_PREFIX/bin/cerebro" recovery restore --workspace-id "$WORKSPACE_UUID" --generation-id "$PRE_UPGRADE_GENERATION" --offline --replace --yes
"$DIST1_PREFIX/bin/cerebro-manage" rollback --candidate "$PREVIOUS_CANDIDATE"
"$DIST1_PREFIX/bin/cerebro-manage" status
"$DIST1_PREFIX/bin/cerebro-manage" verify-runtimes
```

Keep `PREVIOUS_CANDIDATE` in the form `ng-FULL_PREVIOUS_COMMIT`. Rolling back the
program selects its retained runtime and wheel. Data rollback requires restoring
the matching old generation. The previous program's exact schema validator expects
Companies v1. Never open Companies v2/init v3 with it. Verify original records,
Trash, disabled state and Graph/Contact identities, and recheck that a revoked
binding remains revoked. Save the result with both generation IDs.
