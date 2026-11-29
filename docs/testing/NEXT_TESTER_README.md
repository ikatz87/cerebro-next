# Cerebro Next candidate testing

Current NG9.1.1 MCP stdio procedure: bundled `REAL_TEST.txt` and
`docs/MCP_STDIO_NG911.md`. VM acceptance is pending. NG6.2.1 acceptance remains
frozen in `docs/testing/NG621_REAL_TEST.txt`; its root-cause and configuration
contract are in `docs/HERMES_INTEGRATION_NG621.md`.

Start with `REAL_TEST.txt` in the bundle for the acceptance checklist and
`candidate.json` for the exact build identity. For transfer, offline
installation and rollback, follow `docs/testing/NEXT_DELIVERY.md`.

Run application checks with the isolated Next launcher and interpreter under
`/home/ilija/profiles/ilija/cerebro_next/testing/install`. Use the workspace
reported by `cerebro-next workspace` for native Notes, Learning, Projects, Contacts, Companies, Tasks and Calendar tests. Record the
candidate ID, commands, exit codes and PASS, FAIL or BLOCKED with evidence.

Use `cerebro-next` for commands in the frozen CLI help and bundled skills
that show the original `cerebro` executable. For Hermes plugin configuration
and the remaining independent checks, see `docs/TOOL_MANAGER_NG51.md` and `docs/testing/NG54_REAL_TEST.txt`. NG6.2 acceptance and inventory: `docs/testing/NG62_REAL_TEST.txt` and
`docs/NATIVE_TOOLS_NG62.md`. NG6.1.1 accepted scope is in
`docs/testing/NG611_REAL_TEST.txt`; prior domain acceptance: `docs/testing/NG61_REAL_TEST.txt`; inventory: `docs/NATIVE_TOOLS_NG61.md`.
