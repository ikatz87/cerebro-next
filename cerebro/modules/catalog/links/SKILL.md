# Cerebro Links

Save and retrieve bookmarks in a workspace, entirely offline. Use the exact
workspace directory as the working directory or pass it with
`cerebro links -d PATH COMMAND`. In a new workspace, install with explicit
authorization using `cerebro modules install links -d PATH --yes`.
Run `cerebro links --help` or `cerebro links COMMAND --help` for options.

## Save and search

```bash
cerebro links create --url 'https://docs.espressif.com/?lang=en#start' \
  --title 'ESP32 Documentation' --description 'Official ESP32 documentation' \
  --category Electronics --tag esp32 --tag documentation
cerebro links list
cerebro links find --title ESP32
cerebro links find --url espressif --description official
cerebro links find --category electronics --tag ESP32 --tag documentation
cerebro links get LINK_UUID
```

Use the returned `data.id` as LINK_UUID. List and find return `data.items`, sorted
by creation time descending and UUID ascending for ties. URL, title and
description use case-insensitive substring matching. A category is free-form
text and matches exactly after trimming, Unicode normalization and case folding.
The saved category retains its display case. Tags are trimmed, Unicode-normalized,
case-folded, deduplicated and returned in sorted order. Exact tag filters and
other filters combine with AND, so every repeated `--tag` must match.

Links saves HTTP and HTTPS URLs exactly as supplied. Comparison is case-sensitive
over the entire URL, including scheme, host, port, path, query and fragment.
Distinct spellings, such as a trailing slash or different query parameter order,
are distinct URLs. Whitespace in URLs must be percent-encoded. URLs are validated
locally, without fetching or DNS lookups.

An active duplicate returns `duplicate_url` with `existing_link_id` in the JSON
error on stderr and exit code 1. A URL in Trash returns `duplicate_deleted_url`
with its original UUID in the same field. Use `get`, `update`, or explicit
`restore` as appropriate. A rejected duplicate never changes existing data.

## Update and Trash

```bash
cerebro links update LINK_UUID --title 'Espressif Documentation' \
  --tag reference --tag esp32
cerebro links update LINK_UUID --clear description --clear category --clear tags
cerebro links delete LINK_UUID --yes
cerebro links list --status soft_deleted
cerebro links get LINK_UUID --include-deleted
cerebro links restore LINK_UUID
```

An update changes supplied fields atomically. Supplying any `--tag` replaces
the complete tag set. Use `--clear tags` for an empty array and `--clear description`
or `--clear category` for null. Quoted blank optional text also clears that
value. An update preserves the UUID and creation timestamp. Use the same
duplicates policy for a URL update.

Delete moves the record into recoverable Trash after confirmation. Ordinary list
and find show active records. Use `--status all` for both states. Restore
reuses the original UUID and metadata, and fails with `duplicate_url` if
another active record owns the same URL. Repeating delete or restore on a
record already in the requested state returns its current data. Timestamps
are UTC, and lifecycle operations preserve the original creation timestamp.
