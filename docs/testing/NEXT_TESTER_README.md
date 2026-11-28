# Cerebro Next candidate testing

Start with `REAL_TEST.txt` in the bundle for the acceptance checklist and
`candidate.json` for the exact build identity. For transfer, offline
installation and rollback, follow `docs/testing/NEXT_DELIVERY.md`.

Run application checks with the isolated Next launcher and interpreter under
`/home/ilija/profiles/ilija/cerebro_next/testing/install`. Use the workspace
reported by `cerebro-next workspace` for native Notes, Learning, and Projects tests. Record the
candidate ID, commands, exit codes and PASS, FAIL or BLOCKED with evidence.

Use `cerebro-next` for commands in the frozen CLI help and bundled skills
that show the original `cerebro` executable. For Hermes plugin configuration
and the remaining independent checks, see `docs/TOOL_MANAGER_NG51.md` and `docs/testing/NG54_REAL_TEST.txt`.
