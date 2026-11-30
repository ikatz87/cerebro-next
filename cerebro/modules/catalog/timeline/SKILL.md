# Timeline

Own Timelines, optional nested Branches and historical Events in this workspace.
Use `timeline search --kind all --query TEXT` for flat discovery and returned entity_ref values.
Use `timeline structure UUID` for parent-reference hierarchy; inspect truncated and next_offset.
Use `timeline events UUID --descendants` for chronological history. Date-only information stays date-only.
Use `timeline context UUID --descendants` for explicit Graph edges with provenance and compact summaries.
Deletion is recoverable and refuses active children/events. Restore ancestors before descendants.
Other modules own their records. Use `context contacts REF --entity-ref CONTACT_REF` for linking.
Names never establish identity. `--mode find_or_link --query TEXT` returns candidates for selection.
Contextual CREATE and FIND-OR-CREATE are unavailable; never retry a domain create after a partial failure.
After committed_pending_sync run `graph sync`, then retrieve the returned entity reference.
