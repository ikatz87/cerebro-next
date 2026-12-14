# Timeline

Own Timelines, optional nested Branches and historical Events in this workspace.
Use `timeline search --kind all --query TEXT` for flat discovery and returned entity_ref values.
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
Other modules own their records. Use `context contacts REF --entity-ref CONTACT_REF` for linking.
Names never establish identity. `--mode find_or_link --query TEXT` returns candidates for selection.
Contextual CREATE and FIND-OR-CREATE are unavailable; never retry a domain create after a partial failure.
After committed_pending_sync run `graph sync`, then retrieve the returned entity reference.
