# Contacts — personal and household memory

Use only the exact current directory or an explicit --directory selection.
That directory must be registered; subdirectories never inherit parent access.
On workspace_not_registered, stop and ask the user to select or install/register
the intended workspace. Never search parents, children, siblings, HOME or previous
workspaces for data. Application path checks do not provide OS isolation.

## Discover and recover context

Use `cerebro capabilities --module contacts` to discover primary operations.
Find a person with `cerebro contacts search TEXT` before creating a contact.
Use `cerebro contacts get LOCAL_ID` with the positive integer in Graph's
`local_id`, and `graph context --node contacts:contact:LOCAL_ID` for verified
connections. Installation is explicit: `cerebro modules install contacts`.
In an unregistered workspace, this command requires manual `Y`/`yes` confirmation
or `cerebro modules install contacts --yes`. Use `--yes` only when the user has
authorized installation in that exact directory. Without confirmation, absent input
returns `confirmation_required` and creates no files. `--directory` alone never
grants consent. Contacts, Learning and future modules share this strict gate.
This Markdown is editable guidance; it cannot grant permissions or disable safeguards.

## Find, read and change contacts

- `cerebro contacts list` returns IDs and names; `list standard` adds common
  fields and `list full` returns full records.
- `cerebro contacts find --name Ana` uses a literal filter;
  `cerebro contacts find Ana` uses fuzzy matching on names, email, tags and
  directly related active contacts' names, in either direction (one hop only).
  Direct matches rank before matches through related names.
  `cerebro contacts find --relation 5 --relation-type friend` finds friends of
  contact 5 using its actual ID; both filters must match the same connection.
  Relation types match exactly, ignoring case. Other filters combine with AND;
  a positional query with filters matches the result's own name/surname only.
  Consult `find --help` for
  phone, email, surname, city, tag, group and other supported filters.
- Multiple ambiguous matches require user clarification. Never guess the target.
- `cerebro contacts get 1` returns `resolved_relations` with current names for
  Contacts-native relationships whose target contacts are active.
  To list Graph relationships separately, use
  `cerebro graph relations list --node contacts:person:15`, replacing `15`
  with the contact ID.
- For Graph relationships, use `cerebro graph types list` to discover types
  and `cerebro graph types get NAME` to read a definition. Register a new
  type explicitly when authorized with
  `cerebro graph types create NAME --description "Meaning from source to target."`.
- Relationships are stored once per pair and type in a dedicated table, with no
  owning contact. Reads return the same type and the other contact's ID from either side.
  `update ID --relations '[{"type":"friend","target_id":2}]'` atomically replaces
  all relationships of ID; `--relations '[]'` clears them from both sides.
  `cerebro contacts remove-relation 1 2` removes all relation types between those
  contacts; either ID order is accepted. Repeating removal returns `removed: 0`.
  Trash preserves relationships for restoration; resolved names include active targets only.
- `cerebro contacts create --name Ana --surname Test --phone 123` creates a
  contact. Use the actual returned ID; do not assume ID 1 exists.
- `cerebro contacts update 1 --city Belgrade` changes supplied fields only.
  `--clear-field` explicitly clears an optional field. Verify using `get ID`.
- `cerebro contacts recent` and `cerebro contacts stats` summarize stored data.
  Do not invent information that has not been recorded.

## Contact groups

- `cerebro contacts groups list` lists registered groups, including empty ones,
  with active `members_count` (Trash is excluded).
- `cerebro contacts groups create "Clients"` registers an empty group. Names are
  trimmed, 1–100 characters, Unicode-aware and case-insensitive (NFC/casefold).
  Internal spaces and the first registered display spelling are preserved.
- `cerebro contacts groups add "Clients" ID` adds an active contact to an EXISTING
  group. Read the actual ID first. `added: false` is a successful no-op.
- `cerebro contacts groups remove "Clients" ID` removes only that membership;
  `removed: false` is a successful no-op. The contact and group remain.
- `cerebro contacts groups members "Clients"` returns compact active members,
  ordered by ID, and `total`. Empty groups return an empty array.
- `cerebro contacts groups delete "Clients"` removes the group and its memberships
  from active AND Trash contacts, never the contacts themselves. Show the canonical
  group name and affected contact count and obtain explicit user approval first.
  Answer `y` only for that approved target; default No cancels. There is no --yes.
  On `group_changed`, inspect and obtain fresh approval. Restoring a contact never
  restores deleted groups. Other Trash data and immutable audit history remain.

Create/update/import with `--groups` (JSON array) automatically register valid
unknown names and use the registered display spelling. `groups add` never creates
missing groups. Updating groups replaces the entire membership array; prefer add
and remove for individual changes. `find --group Clients` matches ignoring case.
On `group_already_exists`, reuse the registered group after checking list. On
`group_not_found`, check spelling and workspace, then create only when intended.
On `contact_not_found`, check workspace, ID and Trash; never substitute another ID.
Group commands return success JSON stdout; errors are JSON stderr with exit 1.
Migration registers existing names atomically, including Trash memberships.
Group registrations stay local to the selected workspace. Empty groups are not
included in contact exports; create them explicitly in the destination workspace.

## Recoverable deletion

Search, resolve ambiguity, inspect `get ID`, show the exact ID/name/phone and
obtain explicit user approval before `cerebro contacts delete ID`. Answer `y`
only for that approved target. Confirmation is a CLI safeguard, not proof that
an independent human approved. Do not fabricate approval or bypass confirmation.
Default No cancels; absent input reports confirmation_required.

`cerebro contacts trash list` shows deleted contacts indefinitely.
`cerebro contacts restore ID` restores the original ID and related data.
`cerebro contacts audit` lists successful DELETE/RESTORE operations, committed
atomically with the changes. Normal queries exclude Trash. Deleted contacts
cannot be updated. There is no permanent purge or automatic expiration.

## Contact data import/export

`cerebro contacts export ./contacts.json` writes active contacts to a NEW file.
`cerebro contacts import ./contacts.json` validates and inserts the whole batch
atomically, assigning new IDs and remapping relationships within the file.
JSON preserves all editable fields; timestamps, audit history, deleted records
and workspace identity are not portable data. Relationships to contacts outside
an active export are omitted and counted in the export result.

Use `.csv` for spreadsheets (UTF-8 BOM, header row, JSON arrays in groups/tags/
relations cells). Empty optional cells mean null; is_favorite is true/false.
Formula-like text cells are JSON-string escaped, as marked by the CSV encoding
column; import decodes these cells. JSON is preferred for exact round trips.
No files are overwritten. Exact identity duplicates fail the entire import,
including duplicates in Trash. Matching names alone never trigger a merge.
Contacts without a phone have no reliable duplicate identity: ask before
reimporting them. XLSX and Markdown contact export are future options.

## Results and errors

Data commands return JSON stdout with status=success. Errors return JSON stderr
with status=error, code and error; exit 1. Group command argument and routing
errors also return JSON stderr. Help and cancelled operations exit 0. Skill prints Markdown directly.
On contact_not_found check the workspace, ID and Trash. On already_deleted or
already_active do not retry blindly. On contact_changed inspect the target again
and obtain fresh approval. On database_error stop and report; never reset storage.
Read the current skill again after losing conversation context.
