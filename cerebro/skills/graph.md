---
name: cerebro-graph
description: Retrieve related workspace records and maintain verified cross-module relationships.
---

# Cerebro Graph Skill

1. Find the primary record in the owning module. For a task, use
   `cerebro tasks search --query TEXT`. Include finished work when relevant.
2. Use its actual record ID in `cerebro graph context --node tasks:task:TASK_UUID`.
   Start with depth 1 and a small limit. Inspect `truncated` before inferring absence.
3. For each relevant node, use `retrieval.command` and `retrieval.arguments` as
   CLI tokens, retaining the same workspace. For example, a connected Learning
   concept points to `cerebro learning concepts show CONCEPT_UUID`, an Asset
   to `cerebro assets get ASSET_UUID`, and a Contact to `cerebro contacts get 12`.
4. Use targeted module searches for gaps. If one entity is unsupported, continue
   Graph retrieval for other supported entities. Report verified records and
   label conclusions separately.

`node_uid` identifies a node within this workspace's Graph. `entity_uid` is
the stable source identity used by Graph. `local_id` is the source record ID
accepted by the owning CLI. `reference` is the full Graph reference built from
the module key, canonical entity type, and percent-encoded local ID. Never
substitute one identifier for another based on appearance. Unavailable nodes
may lack retrieval hints.

Use `cerebro capabilities` to discover supported entity types and commands.
Project UUIDs resolve as `projects:project:UUID`. Use
`graph types list` to check registered relationship meanings. Link an existing
task to a project with `PART_OF` only when it actually belongs to that project.
Use `USES` when a project uses an asset, `DEPENDS_ON` for an actual dependency,
and `RELATED_TO` for a verified general connection when no specific type fits.
A connection never substitutes for domain data or proof of learning.

Normal context includes active Graph nodes and usable edges. A finished task
or completed project can still be active in Graph. Use `--include-inactive`
for retained Graph history, and read the source record for domain lifecycle.
