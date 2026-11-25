---
name: cerebro-application
description: Use Cerebro to organize or retrieve workspace records. Choose the right module or Graph workflow, check prerequisites, and verify or recover CLI operations.
---

# Cerebro Application Skill

Cerebro is a local-first CLI for personal, household, and project records.
Each workspace has its own module data and Graph. Modules own the records.
Graph connects supported records across modules in the same workspace.

## Choose where the information belongs

| User intent | Use |
| --- | --- |
| Bill, recurring obligation, or actual payment | **Bills**. Find the bill first. Record the actual amount and date as a payment in the bill's known currency, then check its payment summary. A note or completed reminder leaves payment totals unchanged. |
| Equipment or other physical inventory | **Assets**. Select an existing Asset Type. Define the type and any custom fields first if needed and authorized. |
| Shopping list, wishlist, items, or purchase history | **Shopping**. Record a purchase against the relevant list item. |
| Appointment or event on a date or time | **Calendar** |
| Work to do or a confirmed general activity | **Tasks**. Finish the existing task when completion is confirmed. The default list is the active queue. For history, use `list --status finished` or get the known ID. |
| Project registry, decision, milestone, or structured project memory | **Projects** |
| Person or organization | **Contacts** for people, **Companies** for organizations |
| Concepts, learning progress, sessions, or evidence | **Learning** |
| Bookmark or saved web resource | **Links** |
| Free-form information with no better structured home | **Notes** |
| A connection or related context for existing records | **Graph**, with details retrieved from the owning modules |

Use the specialized module for the event and Tasks for any distinct reminder.
If the right module is unavailable in the workspace, report that prerequisite.
Use an alternative record only when the user asks for it.

## Select the workspace and learn only what you need

1. Run `cerebro capabilities` for the bundled catalog, selected workspace
   status, skills, and Graph entity types. Narrow discovery with
   `cerebro capabilities --module MODULE` for command paths, arguments, and
   prerequisites.
2. Use the exact canonical workspace directory as the ordinary owner. A
   nested directory is a separate workspace. Put `-d WORKSPACE` immediately
   after `cerebro` when working elsewhere.
3. Install only with authorization. In a new workspace, `cerebro modules
   install MODULE` requires manual `Y`/`yes` or explicit `--yes`/`-y`.
   Directory selection alone grants no authorization. Missing input returns
   `confirmation_required` without writing.
4. Read `cerebro MODULE skill` for the installed module. Contacts and Learning
   print Markdown. Other module skills return Markdown in `data.markdown`.
   Create with named fields, such as `tasks create --title TEXT` or
   `assets create --name NAME --type TYPE`. Use `MODULE search` with the
   query argument or filter named in capabilities. Use a positional record
   ID for `get`, including `learning concepts get UUID`.

## Retrieve context entity first

1. Find the primary record in its module. For example, use
   `cerebro tasks search --query router --status all` to include finished work.
2. For a supported entity, read bounded context using its actual record ID,
   for example `cerebro graph context --node tasks:task:TASK_UUID --depth 1`.
   See `cerebro graph skill` for references, lifecycle and verified relationships.
3. Read related source records using `retrieval.command` and
   `retrieval.arguments` from each Graph node. Contacts takes a positive
   integer local ID. Learning and Assets take their own record UUIDs.
4. Fill gaps with targeted module searches. If one entity has no Graph
   support, still use Graph for the other relevant supported records.
5. Report what the records establish and distinguish conclusions.

Use typed `projects records` for decisions, findings, and milestones.
Record a payment in Bills only for an actual transaction. Inspect Task
history to distinguish finished work from Trash. Read Learning progress and
evidence before drawing conclusions about knowledge. Search for existing
records before creating them, and link records only for verified relationships.

## Verify the outcome and recover

- Read the exit code and the command's actual response. Data operations usually
  return JSON. Inspect the outcome and returned ID or state. Result fields can
  differ by command. Exit 0 can also mean help, a preview, or `cancelled`.
  Errors usually return a code and message on stderr. Follow `recovery`
  when present, preserving the selected workspace.
- Use the smallest read that confirms the requested result when the write
  response is insufficient. Get the returned record ID, check the finished
  task state, or inspect Bills payment history and summary. Check filters,
  pagination, and Trash before concluding that an empty result means absence.
- For `invalid_arguments`, read the exact command's help and correct the
  invocation. For `workspace_not_registered` or `module_not_installed`,
  check the selected directory and installation before requesting setup.
  For `unsafe_permissions` or `unsafe_path`, check the canonical path,
  ownership, and access. The workspace must be owned by the user and writable
  only by that user. `.cerebro` must be private. Ask the owner to resolve unsafe
  storage instead of switching profiles or changing permissions broadly.
- For an uncertain write, look up the record before creating again. Bills
  payment retries use the same idempotency key and identical payment fields.
  For `graph_sync_pending`, the module write committed. Keep the returned ID
  or find the record, verify it in its module, then use `graph sync` in the same
  workspace if authorized before retrying the Graph operation.
- Treat syntax, setup, permissions, validation, and filtering as possible
  explanations first. Report a suspected defect when a documented invocation
  still misbehaves with prerequisites met. Include the version, command, exit
  code, and relevant output, with private values redacted.
