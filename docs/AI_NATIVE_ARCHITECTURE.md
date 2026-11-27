# AI-Native Architecture roadmap

The discoverability checkpoint, AI-G and AI-H were independently accepted on
Engine 0.4.28. The next development phase uses the application frozen at
`cerebro-cli-frozen-v1`. See [the recorded acceptance](../REAL_TEST.txt).

## AI interface development

NG1 provides four in-process Notes tools with workspace-bound execution,
explicit effect grants, and a shared result contract. See the
[native tools reference](NATIVE_TOOLS_NG1.md) for the implemented Python API
and independent verification procedure.

The repository records local evidence for exact-workspace, read-only retrieval
by canonical reference and bounded cross-module search. The 0.4.27 record at
`047aaf8` reports coverage for module and entity filters, deterministic results,
provider failure isolation, and reads that preserved workspace data. The
owner confirmed that independent VM acceptance of these capabilities passed
on Engine 0.4.28. The compact command index at
`a7f5f18` also records read/write classifications and directs callers to
command help for exact syntax. These existing contracts provide starting points
for structured tool descriptions and evaluation scenarios.

The primary reports `ANALYSIS_004`, `ANALYSIS_005`, `ANALYSIS_006`, and
`ANALYSIS_007` could not be located in the available sources. Their findings
and any comparative results remain unverified. When the reports are
available, cite their observations and identify which interface choices or
Training Lab scenarios they support.

Training Lab can compare tool selection, argument validity, result accuracy,
and observance of workspace and authorization boundaries across the existing
CLI and optional structured entry points. Record the fixture, interface
revision, agent or model used for each run, and the observed outcome so
changes to schemas, descriptions, formats, and instructions can be evaluated
reproducibly across agents.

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

- `--module` and `--entity-type` are repeatable. Search matches any value
  within each filter and applies both filters together. See
  `capabilities` for `searchable_entity_types`. Queries accept 1–200
  printable characters after trimming.
- The default result limit is 10 and the maximum is 50. Each provider returns
  at most `limit + 1` candidates in its existing stable order. The engine
  interleaves those pages in module and type order, taking one candidate from
  each page per pass. Titles and previews are capped at 120 and 160 characters.
- Each `data.items` entry includes `module`, `entity_type`, `title`,
  `preview`, and `reference`. `data.truncation.has_more` and
  `omitted_at_least` describe results available from successfully searched
  providers. The latter is a lower bound. Review `data.modules` for
  `searched`, `skipped` with a reason, and `failed` with an error code.
  A failed module contributes no results. Successful modules remain usable.
- All eleven bundled modules have providers. Projects search project names and
  structured record titles, content and source. Shopping searches list names
  and both pending and purchased items. Tasks includes finished records.
  Other modules reuse their existing search match fields and ranking.
- Module CLI search accepts `--query`. Where the original input was
  positional or used `--name` or `--title`, use one spelling for the text.
  Existing domain filters and `find` commands remain available.
- The module registration defines trusted reader and search callables.
  Retrieval also uses bundled CLI metadata for owner ID conversion and Trash
  behavior. The routing layer reads the existing workspace inventory and
  holds the workspace lock during dispatch. Each module queries its own
  storage. Entity references identify records only within the selected workspace.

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
