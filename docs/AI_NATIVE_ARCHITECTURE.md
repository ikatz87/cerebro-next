# AI-Native Architecture roadmap

Engine 0.4.26 is the discoverability acceptance checkpoint. Complete its
independent VM scenarios and record the owner's decision before releasing AI-G
or AI-H. Develop AI-G first and verify its contract independently before adding
AI-H. See [0.4.26 acceptance](testing/HERMES_DISCOVERABILITY.md).

## AI-G · Unified entity retrieval

`cerebro entity get MODULE:ENTITY_TYPE:LOCAL_ID` routes a canonical reference
to a trusted reader registered by the owner. The ID uses the existing Graph
reference encoding, including percent encoding for punctuation or Unicode.
The catalog's retrieval metadata supplies the ID type and corresponding module
command. A module may register readers for types outside Graph, including
Bills and structured project records. Graph node UIDs are separate identities.

The success envelope contains `data.module`, `data.entity_type`,
`data.reference` and the authoritative `data.record`. The returned reference
uses the owner's normalized ID. Errors use the standard JSON stderr envelope.
Readers operate in the exact registered workspace and preserve owner visibility
rules. When declared by the owner, `--include-deleted` enables an explicit Trash
read. Parent visibility still applies.

Acceptance checks:

- Read a numeric Contacts ID, UUIDs and a non-Graph project record via the
  normal CLI. Verify matching owner records and canonical references.
- Verify missing, malformed, unsupported and cross-workspace references fail
  with structured errors. Verify uninstalled records remain inaccessible.
- Verify default Trash and parent visibility, plus explicit Trash retrieval
  where supported. Verify reads require neither Graph sync nor mutations.

## AI-H · Universal cross-module search

`cerebro search --query TEXT` calls bounded, deterministic text search
providers on installed modules. A provider owns match fields, record visibility
and stable ordering. The engine merges compact results, including title, preview
and the AI-G reference, and returns per-module outcomes and truncation metadata.
Filters select modules and entity types before searches execute. The Projects
provider includes structured records from visible projects.

Acceptance checks:

- Seed at least two installed modules and a structured project record with
  matching text. Retrieve each result through AI-G and verify the owner.
- Verify module and type filters, deterministic ordering, bounds and
  truncation, and distinct searched, skipped and failed module outcomes.
- Verify Trash, hidden parent records and records from other workspaces are
  excluded. Verify a failed module does not discard healthy module results.
- Verify preferred module search syntax using `--query` and compatibility
  with existing positional arguments, named filters and lifecycle options.

The engine routes reads without a daemon, domain database, embeddings, or
reasoning engine. Graph Protocol 1.0.0 stays frozen. Graph relationships are
recorded associations. Relevance requires examining the source records.
