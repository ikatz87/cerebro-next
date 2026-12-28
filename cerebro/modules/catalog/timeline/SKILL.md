# Timeline

Own Timelines, optional nested Branches and historical Events in this workspace.
Use `timeline search --kind all --query TEXT` for flat discovery and returned entity_ref values.
Use `timeline get UUID` directly when known. Create a missing timeline with
`timeline create TITLE`. For a branch add `--kind branch --timeline-id UUID`
and optionally `--parent-id BRANCH_UUID`. An event needs `--kind event`,
`--timeline-id UUID` and `--occurred-at DATE`, with optional `--branch-id UUID`.
Check the exact kind, owner, parent and date with get. For corrections use
`timeline update UUID --changes JSON --expected-updated-at VALUE` from that
read. Reassess changed targets before retrying.
Use `timeline structure UUID` for parent-reference hierarchy; inspect truncated and next_offset.
Use `timeline events UUID` for chronological history in the selected scope. Add
`--descendants` to include nested scopes or `--recent` for newest first.
Date-only information stays date-only. `timeline overview UUID` includes
descendants by default and gives a bounded summary of branches, event counts,
recent history and connections. `timeline context UUID` defaults to the selected
entity and pages explicit external Graph edges by source reference and edge ID.
Its separate `history` preview is newest first.
Deletion refuses active children and events. Restore each retained child after
its ancestors are active.
Other modules own their records. Use `context contacts REF --entity-ref CONTACT_REF` for a requested link.
Names never establish identity. `--mode find_or_link --query TEXT` returns candidates for selection.
After partial failure inspect any committed source by its returned reference.
Never repeat a domain create to finish a link. Synchronize only when authorized
and verify both endpoints separately.
