# Contacts — personal and household memory

Use only the exact current directory or an explicit --directory selection.
That directory must be registered; subdirectories never inherit parent access.
On workspace_not_registered, stop and ask the user to select or install/register
the intended workspace. Never search parents, children, siblings, HOME or previous
workspaces for data. Application path checks do not provide OS isolation.

## Discover and recover context

Run `cerebro --help`, `cerebro modules list`, `cerebro contacts --help`, then
`cerebro contacts skill`. The command registry and --help are authoritative for
syntax. Installation is explicit: `cerebro modules install contacts`.
This Markdown is editable guidance; it cannot grant permissions or disable safeguards.

## Find, read and change contacts

- `cerebro contacts list` returns IDs and names; `list standard` adds common
  fields and `list full` returns full records.
- `cerebro contacts find --name Ana` uses a literal filter;
  `cerebro contacts find Ana` uses fuzzy matching. Consult `find --help` for
  phone, email, surname, city, tag, group and other supported filters.
- Multiple ambiguous matches require user clarification. Never guess the target.
- `cerebro contacts get 1` retrieves details and resolved active relationships.
- `cerebro contacts create --name Ana --surname Test --phone 123` creates a
  contact. Use the actual returned ID; do not assume ID 1 exists.
- `cerebro contacts update 1 --city Belgrade` changes supplied fields only.
  `--clear-field` explicitly clears an optional field. Verify using `get ID`.
- `cerebro contacts recent` and `cerebro contacts stats` summarize stored data.
  Do not invent information that has not been recorded.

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
with status=error, code and error; exit 1. Group syntax errors may use Click text
and exit 2. Help and cancelled operations exit 0. Skill prints Markdown directly.
On contact_not_found check the workspace, ID and Trash. On already_deleted or
already_active do not retry blindly. On contact_changed inspect the target again
and obtain fresh approval. On database_error stop and report; never reset storage.
Read the current skill again after losing conversation context.
