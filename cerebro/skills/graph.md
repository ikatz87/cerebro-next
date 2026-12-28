---
name: cerebro-graph
description: Retrieve related workspace records and maintain verified cross-module relationships.
---

# Cerebro Graph Skill

1. Resolve each intended endpoint in its owning module in the same workspace.
   Read a known ID directly. Otherwise search once, distinguish namesakes
   and ask when ambiguous. A name in text, a shared address or two search
   hits establish no relationship. Use Contacts-native relationships for a
   symmetric label such as colleague between two people, unless the request
   specifically calls for a Graph link.
2. For a connected question start with
   `cerebro graph context --node REFERENCE --depth 1 --limit 10`. Inspect
   `truncated` before inferring absence. Follow relevant nodes' returned
   `retrieval.command` and `retrieval.arguments` in the same workspace.
   A summary can locate a record. Read the owner for full details, for example
   `cerebro learning concepts show CONCEPT_UUID` or `cerebro contacts get 12`.
3. For a requested link, verify access to both endpoints and Graph. Inspect
   `cerebro graph types get NAME` for meaning and direction, or use
   `cerebro graph types list` when choosing a type. Use `cerebro context types`
   for endpoint constraints. Resolve unfamiliar references with
   `cerebro graph nodes resolve REFERENCE`. Inspect existing edges with
   `cerebro graph relations list --node REFERENCE --type NAME`, paging with
   `--limit` and `--offset`. Reuse an exact active match. A missing type,
   unsupported endpoint or ambiguous direction blocks that link. Never create
   a type, substitute a weaker meaning or restore history without approval.
4. For an authorized new edge use
   `cerebro graph relate create --from SOURCE_REF --to TARGET_REF --type NAME`.
   A task belongs to a project via PART_OF only when confirmed. Preserve
   directed order. Symmetric types may normalize the pair. Read back with
   `cerebro graph relations get RELATIONSHIP_UID`. Compare the type, both
   node UIDs against the resolved records, direction, status and usability.
   If the effect is uncertain inspect the pair before any retry. Continue
   independent work on supported records.

Copy the canonical `reference` including encoding. For example,
`contacts:contact:12` uses local ID 12. A `node_uid` identifies a workspace
Graph node, `entity_uid` the stable source identity and `local_id` the
owner's record. Never interchange IDs. Unavailable nodes may lack retrieval
hints. A connection alone proves neither a domain change nor learning.

Normal results show active nodes and usable edges. A finished task or completed
project can remain active in Graph. Use `--include-inactive` for retained
history and verify lifecycle in the owning module. Restoring an endpoint
does not restore an explicitly deleted edge.
