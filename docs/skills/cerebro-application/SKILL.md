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

1. Use the exact existing canonical directory. A nested directory is a separate
   workspace. Run as the owning ordinary user, without sudo. Use
   `cerebro -d WORKSPACE ...` consistently when the shell is elsewhere.
2. When installation state is unknown, run
   `cerebro modules list -d WORKSPACE --json` once. In `modules`, `available`
   means the module is bundled and awaits installation in this workspace.
   `installed` means its workspace installation is present. Inspect
   `incomplete` or `invalid` using the reported details.
   `cerebro -d WORKSPACE --help` shows usable workspace commands, including
   Graph when its infrastructure is initialized and readable. Graph is shared
   infrastructure initialized by module installation.
3. Install only with authorization. In a new workspace,
   `cerebro modules install MODULE -d WORKSPACE` requires manual `Y`/`yes`
   or the explicit flag `--yes`/`-y` for authorized unattended use.
   Choosing a directory does not confirm registration. Missing input returns
   `confirmation_required` without registering or installing.
4. Read `cerebro -d WORKSPACE MODULE skill` once for the installed module
   you need. Contacts and Learning print Markdown. Other current module skills
   return Markdown in `data.markdown`. Use `cerebro MODULE COMMAND --help`
   for exact syntax when uncertain, even before installation. For example,
   Tasks takes a named title (`tasks create --title TEXT`), while Assets takes
   a positional name (`assets create NAME`). Read the module skill for the
   rest of the command.

## Use Graph for connections

Use `cerebro graph --help` for discovery. Resolve an existing supported entity
with `graph nodes resolve`, using its module's `module:entity_type:local_id`
reference and actual record ID. Use `graph types list` to select a registered
relationship type, `graph relate create` for a requested connection, and
`graph relations list` to verify it. For related context, use `graph context`
with a small depth and node limit. Check for truncation. Normal Graph results
show active Graph entities and usable links. A finished task can still be an
active Graph entity. The owning module's skill gives its supported references
and formats.

## Verify the outcome and recover

- Read the exit code and the command's actual response. Data operations usually
  return JSON. Inspect the outcome and returned ID or state. Result fields can
  differ by command. Exit 0 can also mean help, a preview, or `cancelled`.
  Errors usually return a code and message on stderr. Some usage failures
  return CLI text.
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
