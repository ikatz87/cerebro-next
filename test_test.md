# New functionality: agent acceptance test

Use a freshly installed candidate and disposable synthetic data only. Record the
bundle name and `cerebro --version`. Check `cerebro contacts --help` first; if a
command below is absent, report NOT AVAILABLE instead of claiming a pass.
This plan requires Engine 0.2.1 or newer with groups and relationship commands.

## Setup

```bash
TEST_ROOT=$(mktemp -d)
mkdir -m 700 "$TEST_ROOT/first" "$TEST_ROOT/second"
cd "$TEST_ROOT/first"
cerebro modules install contacts
cerebro contacts create --name TestAna
cerebro contacts create --name TestBoris
```

Confirm installation. Record the returned IDs as A and B; substitute their actual
numeric values below. Never assume IDs are 1 and 2.

## 1. Exact workspace isolation

- Create the child with `mkdir -m 700 "$TEST_ROOT/first/child"`. From `$TEST_ROOT`
  and that child, run `cerebro contacts list`.
  Expect `workspace_not_registered`, no `.cerebro` creation and no parent data.
- From there, `cerebro contacts -d "$TEST_ROOT/first" list` must return TestAna and TestBoris.
- Install Contacts in `second`: its list must be empty. Return to `first` and
  verify both original contacts remain. Reads must never register a directory.

## 2. Contact groups

- Run `cerebro contacts groups create "TestClients"`, then `groups list`:
  expect the empty group with `members_count: 0`.
- Run `cerebro contacts groups create "testclients"`: expect `group_already_exists`.
- Run `cerebro contacts groups add "TestClients" A` twice: expect `added: true`, then `false`.
- Run `cerebro contacts groups members "testclients"` and `cerebro contacts find --group testclients`:
  both must include A only; the registered spelling remains TestClients.
- Run `cerebro contacts groups remove "TestClients" A` twice: expect `removed: true`, then `false`.
- Add A again. Run `cerebro contacts groups delete "TestClients"`; cancel once,
  verify unchanged membership, then repeat and confirm only this synthetic group.
  The group disappears; `cerebro contacts get A` still returns the contact.

## 3. Relationships and related-name search

- Run `cerebro contacts update A --relations '[{"type":"friend","target_id":B}]'`
  after replacing A and B with actual numbers, including B inside the JSON.
- `cerebro contacts get A` and `get B` must show the same friend connection from both sides.
- `cerebro contacts find TestBoris` must include B directly and A through the relationship.
- `cerebro contacts find --relation B --relation-type FRIEND` must include A;
  replacing FRIEND with colleague must exclude A.
- Run `cerebro contacts remove-relation B A`; verify the connection disappears
  from both contacts. Repeating it must return `removed: 0`.

Report PASS / FAIL / NOT AVAILABLE per section. For failures include the exact
command, exit code, stdout, stderr and expected result. Preserve test artifacts;
do not modify real profiles or delete databases to hide failures.
