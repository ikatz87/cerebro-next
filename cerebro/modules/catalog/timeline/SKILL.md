# Timeline

Own Timelines, optional nested Branches and historical Events in this workspace.
Use `timeline search --kind all --query TEXT` for flat discovery and returned entity_ref values.
Use `timeline get UUID` directly when known. Create a missing timeline with
`timeline create TITLE`. For a branch add `--kind branch --timeline-id UUID`
and optionally `--parent-id BRANCH_UUID`. An event needs `--kind event`,
`--timeline-id UUID` and `--occurred-at DATE`, with optional `--branch-id UUID`.
Check the exact kind, owner, parent and date with get. An explicitly requested
single placement correction within that Timeline needs write access and the
latest updated_at from get. Use
`timeline update UUID --changes JSON --expected-updated-at VALUE`.
Set parent_id for a Branch or branch_id for an Event. Null returns it to the
Timeline root. A populated Branch carries its subtree. No owner prompt or
approval flag applies to this correction. Reread on conflict. If Graph sync
is pending after commit, inspect the record and synchronize when authorized.
Never replay the committed write.

Start with `timeline overview UUID`. In UX010, overview, events and context
include descendants by default. Pass `--no-descendants` for direct scope
(the previous events/context default). An Event selects only itself.
Check scope.entity_ref and scope.descendants even on an empty page.
`timeline events UUID` is oldest first. Use `--recent` for newest first.
Inclusive --occurred-from and --occurred-to allow future query bounds.
A date upper bound includes the whole UTC day. Zoned timestamps select exact
instants. Keep date-only precision and never write future historical facts.

Check complete and incomplete_sections, then follow each continuations entry
using its operation and arguments in the same workspace. Inspect --json for
exact identifiers, filters and budgets. A later page excludes skipped rows.
Use `timeline structure ROOT_UUID` for branches and preserve --branch-id
when continuing a subtree. Context --offset pages external edges only.
Its history preview repeats. Continue history and recent_events through
events --recent, retaining scope, filters, offset and output budget.
For limited connections the total is unknown. Use direct context or select
a smaller Branch. Above 100 relationships on one source, inspect Graph
pagination with separate authorization. Report any unavailable summaries.
Deletion refuses active children and events. Restore each retained child after
its ancestors are active.
Other modules own their records. Use `context contacts REF --entity-ref CONTACT_REF` for a requested link.
Names never establish identity. `--mode find_or_link --query TEXT` returns candidates for selection.
After partial failure inspect any committed source by its returned reference.
Never repeat a domain create to finish a link. Synchronize only when authorized
and verify both endpoints separately.
