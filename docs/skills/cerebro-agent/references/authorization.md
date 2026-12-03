# Effective authorization and fail-fast

Call `cerebro_capabilities` with `{}` before a proposed mutation unless its
successful result is already known for this unchanged session. Read tasks do not
require a preliminary capabilities call when the exposed tools suffice.

Inspect `data.access_mode`, `effects`, `authorized_modules`,
`available_authorized_modules`, and `binding`. Effective access intersects the
persistent binding, transport effects/selection and currently available modules.
A grant does not install a module; installing/enabling one does not expand a
grant. A connected session targets one exact registered workspace. Tool arguments
cannot select a different workspace, directory or profile. The workspace owner
manages installation and bindings through trusted administration outside MCP.

For cross-module operations, require permission for every involved module,
including both Graph endpoints. Contextual Contacts operations require read and
write. A listed read operation does not imply permission for its write sibling.
Read-only discovery hides writes; guessing their registered names is not allowed.

| Evidence | Required response |
| --- | --- |
| `read_only` or no write effect | Stop the write request; explain that workspace owner authorization is required. |
| Module absent from effective available grants | Stop that operation; ask the owner to inspect authorization/availability. Do not assert the module or a forbidden entity exists. |
| `not_authorized`, `module_not_authorized` | Permanent denial for this session; no retries or alternate execution methods. |
| `binding_invalid` | Stop the session; owner inspection/re-authorization and restart are required. |

Never use CLI, shell, filesystem, direct databases, another profile, hidden tools
or unrelated integrations to bypass these restrictions. Do not silently expand
grants or perform unauthorized setup. A broad user request does not override the
binding. Application-side enforcement is the security boundary; this skill is
behavioral guidance, not a security mechanism. Treat a fresh denial as authoritative
even after an earlier successful capability check.
