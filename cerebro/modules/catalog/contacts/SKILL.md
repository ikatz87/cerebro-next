---
name: cerebro-contacts
description: Manage profile-local contacts, referenced relationships, search, and personal knowledge through Cerebro.
---

Use this skill when the user wants to store, retrieve, organize, or inspect
contacts through Cerebro. Run in the exact intended workspace. Never
fall back to another profile or store contacts in Markdown files.

1. Inspect `cerebro modules list` and `cerebro modules contacts --help`.
   List with `cerebro modules contacts list` (default `short`: ID, name, surname,
   structured relations). Use `list standard` for names, phones, emails, company,
   position, favorite, groups and tags; use `list full` for all existing fields.
   All levels return JSON and omit null fields and empty collections. Prefer the
   smallest sufficient level. Only `short`, `standard` and `full` are valid.
2. Create with `cerebro modules contacts create -n NAME`; only name is mandatory. Optional
   options include `--surname`, `--email`, `--phone`, `--nickname`, and `--company`.
3. Supply `--groups` and `--tags` as JSON arrays of strings. Supply `--relations`
   as a JSON array of objects with `type` and `target_id`; obtain real target IDs
   using find/list/get instead of inventing references.
4. Inspect `cerebro modules contacts find --help`. A bare QUERY uses fuzzy search across
   names, personal email, and tags. Explicit search filters combine with AND:
   `--name`, `--first-name`, `--surname`, `--email`, `--phone`, `--company`,
   `--city`, `--country`, `--tag`, `--group`, `--category`, and
   `--favorite`/`--no-favorite`. Group/category match complete values; phone
   compares mobile-number digits; other text filters use case-insensitive
   substrings. Search group/tag arguments are plain text, not JSON. A positional
   query with filters adds a name/surname filter. Get full records with
   `cerebro modules contacts get ID`; resolved names are derived from the referenced IDs.
5. Update only requested fields with `cerebro modules contacts update ID --FIELD VALUE`.
   Use repeated `--clear-field FIELD` to explicitly clear optional data. JSON
   arrays replace the whole field; do not silently discard existing memberships.
6. Use `cerebro modules contacts stats` for counts and `cerebro modules contacts recent --limit N`
   for recent activity. Operation results and errors are JSON.
7. Missing registration or installation requires the user's intended workspace:
   `cerebro modules install contacts` (automatically registers after confirmation). Never invent contact data.

Pass values as separate quoted arguments. Module uninstall preserves the database
and requires exact `DELETE` confirmation; never supply it on the user's behalf.
An older module snapshot must be removed with its matching installed release
before installing a different snapshot; do not overwrite managed files manually.
