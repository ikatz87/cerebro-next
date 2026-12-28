# Contacts — personal and household memory

Use only the selected registered workspace. Check the exact directory or use
`cerebro -d WORKSPACE ...`. Subdirectories never inherit parent access.
On workspace_not_registered, stop and ask the user to select or install/register
the intended workspace. Never search parents, children, siblings, HOME or previous
workspaces for data. Application path checks do not provide OS isolation.

## Discover and recover context

Use `cerebro contacts get LOCAL_ID --json` for a known positive integer ID.
Otherwise search once with `cerebro contacts search --query TEXT` or specific
filters before creating. If syntax is unclear, use
`cerebro capabilities --module contacts --schema --json`.
Initialization needs the owner's authorization for that exact directory.
Never set up a personal identity link as a side effect of recording a person.
This Markdown is editable guidance; it cannot grant permissions or disable safeguards.

## Find, read and change contacts

- Use `--json` for field-level evidence. `cerebro contacts list --json`
  returns IDs, names and existing relationships. `list standard` adds common
  fields and `list full` returns full records. Prefer `get ID --json` for
  one person. Check `contact` on get and `contacts` on list or search.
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
- Namesakes and matches through a related name are candidates. Compare the
  person's own fields with the supplied facts. Ask for an ID or one distinguishing
  detail when ambiguous. Do not merge, create another person or guess.
- `cerebro contacts get 1` returns `resolved_relations` with current names for
  Contacts-native relationships whose target contacts are active.
  To list Graph relationships separately, use
  `cerebro graph relations list --node contacts:contact:15`, replacing `15`
  with the contact ID.
- For Graph relationships, use `cerebro graph types list` to discover types
  and `cerebro graph types get NAME` to read a definition. Register a new
  type explicitly when authorized with
  `cerebro graph types create NAME --description "Meaning from source to target."`.
- Relationships are stored once per pair and type in a dedicated table, with no
  owning contact. Reads return the same type and the other contact's ID from either side.
  For a requested colleague link read both IDs and inspect `relations`, including
  retained entries. If 12 has no links and 15 is the confirmed other person,
  `cerebro contacts update 12 --relations '[{"type":"colleague","target_id":15}]'`
  creates the pair. This replaces **all** relationships of 12. Preserve every
  unrelated entry in the supplied array. If that is unsafe, stop this change.
  Never submit the reverse write. Read both IDs back and check the reciprocal
  target IDs and type. Text in notes or company fields creates no link.
  `--relations '[]'` clears all links from both sides.
  `cerebro contacts remove-relation 1 2` removes all relation types between those
  contacts; either ID order is accepted. Repeating removal returns `removed: 0`.
  Trash preserves relationships for restoration; resolved names include active targets only.
- Creation requires `--name`. Surname, phone and email are optional. For example,
  `cerebro contacts create --name Ana --surname Test --json` returns `contact.id`.
  Use that ID for the exact read. A birthplace is not a residence. Never put
  birthplace in `--city`. There is no dedicated birthplace option. Ask before
  choosing another representation for a requested change.
- `--personal-email` (alias `--email`) and `--business-email` are distinct.
  The search filter `--email` checks personal email only. Inspect `business_email`
  on the exact record. If asked to set it without a value, leave it pending.
  Once supplied, recheck the ID, use only `contacts update ID --business-email VALUE`
  and read back both email fields. Never copy a personal address into a missing slot.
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
  Leave the exact `yes` to the owner at the terminal. Enter cancels. There is no --yes.
  If the group changes, inspect and obtain fresh approval. Restoring a contact never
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

Resolve ambiguity, inspect `get ID` and obtain approval for that exact target
without disclosing unnecessary fields. The owner's local terminal command
`cerebro contacts delete ID` moves the contact directly to Trash. Do not expect
a second prompt. Check `get ID --include-deleted` for the retained record.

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

With `--json`, data commands return JSON stdout with status=success. Errors return JSON stderr
with status=error, code and error; exit 1. Group command argument and routing
errors also return JSON stderr. Help and cancelled operations exit 0. Skill prints Markdown directly.
On contact_not_found check the workspace, ID and Trash. On already_deleted or
already_active do not retry blindly. On contact_changed inspect the target again
and obtain fresh approval. On database_error stop and report; never reset storage.
