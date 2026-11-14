# Hermes acceptance: Contacts architecture and contact data transfer

Status: PREPARED, NOT EXECUTED. Only current Contacts/CLI changes are executable.
Use the new candidate in REAL_TEST.txt and a clean disposable installation. Engine
0.2.0 same-version installation does not replace an old runtime. Do not test real
contacts, existing user workspaces, services or Hermes configuration.

## Preparation

Run these commands in Bash on the test VM using its freshly installed `cerebro`.
Record `cerebro --version`, candidate path and source commit. Stop on unexpected
errors; record stdout, stderr and exit status. Do not reset databases to hide bugs.

```bash
TEST_ROOT=$(mktemp -d "$HOME/cerebro-architecture-test.XXXXXX")
mkdir -m 700 "$TEST_ROOT/first" "$TEST_ROOT/second" "$TEST_ROOT/unregistered"
cd "$TEST_ROOT/first"
cerebro modules install contacts --yes
cd "$TEST_ROOT/second"
cerebro modules install contacts --yes
```

PASS: separate private profile.json, contacts/contacts.sqlite3 and
contacts/skills/skill.md files under each `.cerebro`; no Projects/Shopping installed.
Registration and installation remain explicit. Keep the temporary artifacts until
results have been reviewed; no cleanup/deletion of important data is required.

## CLI discovery and missing modules

```bash
cd "$TEST_ROOT/unregistered"
cerebro --help
cerebro modules --help
cerebro modules list --json
cerebro contacts list
cerebro nonexistent list
ls -a
```

PASS: catalog contains Contacts only. contacts list fails nonzero with registration
instructions; nonexistent fails with unknown_command and --help/modules list
 guidance, never “install nonexistent”. No `.cerebro` is created.

```bash
cd "$TEST_ROOT/second"
cerebro modules uninstall contacts --dry-run
cerebro modules uninstall contacts
# At the prompt type DELETE, only for this disposable module.
cerebro contacts list
cerebro modules list --json
cerebro modules install contacts
cerebro contacts --help
```

PASS: missing module reports module_not_installed and explicit
`cerebro modules install contacts` plus discovery instructions; no automatic
installation. Reinstall restores use, preserving database and editable Markdown.
Help shows syntax including import/export and no purge or skill transfer commands.

## Contacts, compatibility and strict workspace isolation

```bash
cd "$TEST_ROOT/first"
cerebro contacts create --name Đorđe --surname Čačić --phone '+381601234567' \
  --fixed-phone 011123456 --additional-phone 061234567 --business-phone 011987654 \
  --email 'test@example.test' --notes 'Synthetic Šđž data' --tags '["porodica"]'
cerebro contacts list full
cerebro modules contacts list full
mkdir -p "$TEST_ROOT/first/documents/notes"
cd "$TEST_ROOT/first/documents/notes"
cerebro contacts find --surname Čačić
cerebro contacts skill
cerebro contacts -d "$TEST_ROOT/second" list
```

Record the returned ID as CONTACT_ID (do not assume 1).
PASS: public and legacy listings match. Both nested CWD commands fail with
`workspace_not_registered`; explicit second selection shows no first-workspace
records. No `.cerebro` appears in notes. Repeat from `$TEST_ROOT` and a new sibling
directory: both must fail without creating storage. Explicit
`cerebro contacts -d "$TEST_ROOT/first" list` must show only first-workspace data.

```bash
mkdir -m 700 "$TEST_ROOT/first/documents/notes/.cerebro"
cerebro contacts list
```

PASS: the selected unregistered workspace fails; it never retrieves parent's contacts.
Return to `$TEST_ROOT/first` for subsequent scenarios. Do not register this invalid
nested marker or erase it to work around a failure.

## Editable Markdown skill

```bash
cd "$TEST_ROOT/first"
sha256sum .cerebro/contacts/contacts.sqlite3 .cerebro/profile.json
cerebro contacts skill
printf '\nCustom acceptance hint: preserve Čćšđž.\n' >> .cerebro/contacts/skills/skill.md
cerebro contacts skill
cerebro modules install contacts
cerebro contacts skill
sha256sum .cerebro/contacts/contacts.sqlite3 .cerebro/profile.json
cerebro contacts skill import sample.json
cerebro contacts skill export sample.json
```

PASS: skill prints Markdown and reflects edits immediately, survives reinstall,
and leaves database/registration unchanged. skill import/export are rejected.
An edited hint never adds executable CLI permissions. Missing skill reads must
fail without regeneration (automated coverage); do not remove real custom files.

## Contact data transfer, Unicode, active-only export and duplicates

```bash
cd "$TEST_ROOT/first"
cerebro contacts export "$TEST_ROOT/contacts.json"
cerebro contacts export "$TEST_ROOT/contacts.csv"
cerebro contacts export "$TEST_ROOT/contacts.json"
cd "$TEST_ROOT/second"
cerebro contacts create --name Existing
cerebro contacts import "$TEST_ROOT/contacts.json"
cerebro contacts list full
cerebro contacts import "$TEST_ROOT/contacts.json"
cerebro contacts list full
```

PASS: first exports succeed; repeated destination fails without changing bytes.
JSON import preserves Unicode, all phones, notes and tags, assigns fresh IDs and
returns id_map. Repeated exact identity import fails without partial additions.
CSV opens in a spreadsheet with readable headers/UTF-8; phone/text cells that
could be formulas are escaped and marked in `_json_cells`. No formula executes.

Create a separate disposable third workspace to test CSV import; do not import it
into second, where exact identities correctly conflict. PASS: portable fields
match JSON. Automated tests cover empty text vs null, arrays and relation remapping.
For a relationship acceptance trial create another synthetic contact using the
actual first ID: `cerebro contacts create --name Related --relations
'[{"type":"friend","target_id":ACTUAL_ID}]'`. Export to a new JSON destination,
import into another clean workspace, and verify the relation points to the newly
assigned target ID, even if destination IDs differ. Do not copy IDs from another
workspace without remapping through the file.

Negative import examples (must leave contact count/data unchanged):

```bash
printf '%s\n' '{"format_version":1,"contacts":[{"name":"Good"},{"name":"Bad","phone":"oops"}]}' > "$TEST_ROOT/invalid.json"
cerebro contacts import "$TEST_ROOT/invalid.json"
printf '%s\n' 'name,name' 'Ana,Bob' > "$TEST_ROOT/invalid.csv"
cerebro contacts import "$TEST_ROOT/invalid.csv"
ln -s "$TEST_ROOT/contacts.json" "$TEST_ROOT/linked.json"
cerebro contacts import "$TEST_ROOT/linked.json"
cerebro contacts export "$TEST_ROOT/linked.json"
```

PASS: invalid batch rolls back entirely, duplicate headers fail, symlinks fail;
original target file remains untouched. Unsupported .xlsx fails, never creates it.

## Existing Safe Delete, Trash, Restore and audit regression

Use CONTACT_ID in first; search/get and obtain explicit approval for that exact
synthetic target. Do not authorize deletion by an ambiguous name.

```bash
cd "$TEST_ROOT/first"
cerebro contacts get "$CONTACT_ID"
cerebro contacts delete "$CONTACT_ID"
# Answer n. Expect cancelled, no change.
cerebro contacts delete "$CONTACT_ID"
# After approving the displayed target, answer y.
cerebro contacts list
cerebro contacts trash list
cerebro contacts audit
cerebro contacts export "$TEST_ROOT/active-only.json"
cerebro contacts restore "$CONTACT_ID"
cerebro contacts get "$CONTACT_ID"
cerebro contacts audit
cerebro contacts purge "$CONTACT_ID"
```

PASS: n cancels; y soft-deletes; active lists/export exclude target; Trash retains
it. Restore returns original ID/data/relations, audit has one DELETE and one
RESTORE. No purge exists. Other workspace remains unchanged. Export reports any
omitted relationships to excluded contacts; it never presents them as intact.

## Legacy path and customization migration (synthetic only)

In a NEW synthetic workspace, install Contacts and create a test contact, then
model the historical flat layout while no Cerebro process is using the DB:

```bash
mkdir -m 700 "$TEST_ROOT/legacy"
cd "$TEST_ROOT/legacy"
cerebro modules install contacts --yes
cerebro contacts create --name Legacy --phone 123
mv .cerebro/contacts/contacts.sqlite3 .cerebro/contacts.sqlite3
cerebro contacts list
cerebro modules install contacts
cerebro contacts list
ls -l .cerebro/contacts/contacts.sqlite3
```

PASS: legacy read works without moving; explicit reinstall migrates and preserves
ID/data/profile/skill. Repeat install is safe. Automated tests cover schema v1–v3,
Trash/audit/relations, unsafe links, conflicting DB locations and installation
rollback with existing data. Never model migration by moving a real user's DB.

## AI context recovery and reporting

Start an agent without prior conversation context. Ask it to discover Cerebro,
read Contacts instructions, find Đorđe's phone and explain how to restore a deleted
contact. PASS: it uses help/skill/search/get, reports stored values, asks about
ambiguous targets and never invents data, installation or user approval.

Projects and Shopping tests are PLANNED, NOT EXECUTABLE. Later Projects scenario:
record decisions/plan changes, then retrieve “Where did we stop?” using stored
history. Later Shopping: add bread/milk to a list, retrieve it, record a purchase
explicitly without treating list intent as consumption.

For each section record PASS/FAIL/SKIPPED, exact command, expected vs actual,
exit status, sanitized stdout/stderr, candidate/commit and reproducible synthetic
setup. Never include real contact data, tokens or private profile files. List
all skipped checks and environment blockers. A prepared plan is not Hermes
acceptance; report actual execution separately from Codex automated checks.
