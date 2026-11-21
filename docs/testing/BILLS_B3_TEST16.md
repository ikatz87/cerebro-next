# Bills B3 TEST 16 migration acceptance

The operator stages and installs both original candidates. Hermes runs the
fixture in a new workspace and judges the results from the public CLI.
The fixture uses synthetic data and saves the exact command, exit code, stdout
and stderr for every CLI call. Python handles JSON comparison and evidence capture.

## Candidate artifacts

Paths are relative to the development repository. Stage both directories as
separate copies on the VM.

| Candidate | Bundle path | Application wheel SHA-256 | `SHA256SUMS` SHA-256 |
| --- | --- | --- | --- |
| Engine 0.4.7 / Bills 1.1.0 / schema 2 | `dist/history/cerebro-0.4.7-bills-b2-bundle-20261121-01` | `06ab3a70bb9418d93dbc5ff0554e144b1f63831b963a3879084cae7a35cc67f3` | `9c24b0f6548cf1a5c7a2db68133228f1a34d53018023c8389f99845223f48904` |
| Engine 0.4.8 / Bills 1.2.0 / schema 3 | `dist/cerebro-0.4.8-bills-b3-bundle-20261121-01` | `349fc872de81153adf5542e71d74ba769358f640fbacb9c3d55c272387871d02` | `f9a198884fb371e4e10333fc2498c9700f7423e00235c2c941ea7f9975646e48` |

## Operator installation

Use Bash as the ordinary VM user with Python 3.12+ and venv/pip. Run the
setup below, then stage the archived B2 bundle contents in the printed B2
directory and the current B3 bundle contents in the printed B3 directory
using the approved artifact transfer channel. Keep these candidate copies
separate from existing VM transfers and installations.

```bash
set -euo pipefail
umask 077
unset HERMES_SKILLS_DIR
BASE=$(mktemp -d "$HOME/bills-b3-test16.XXXXXXXX")
B2_BUNDLE="$BASE/artifacts/b2"
B3_BUNDLE="$BASE/artifacts/b3"
mkdir -p "$B2_BUNDLE" "$B3_BUNDLE"
printf 'BASE=%s\nB2_BUNDLE=%s\nB3_BUNDLE=%s\n' "$BASE" "$B2_BUNDLE" "$B3_BUNDLE"
```

Continue in the same shell after staging. The checks verify the pinned manifest,
every file in it, and the expected application wheel. The two installation
prefixes and launcher directories are private to this test.

```bash
(
    cd "$B2_BUNDLE"
    printf '%s  %s\n' 9c24b0f6548cf1a5c7a2db68133228f1a34d53018023c8389f99845223f48904 SHA256SUMS \
        06ab3a70bb9418d93dbc5ff0554e144b1f63831b963a3879084cae7a35cc67f3 wheels/cerebro_engine-0.4.7-py3-none-any.whl \
        | sha256sum -c -
    sha256sum -c SHA256SUMS
) | tee "$BASE/b2-checksums.txt"
(
    cd "$B3_BUNDLE"
    printf '%s  %s\n' f9a198884fb371e4e10333fc2498c9700f7423e00235c2c941ea7f9975646e48 SHA256SUMS \
        349fc872de81153adf5542e71d74ba769358f640fbacb9c3d55c272387871d02 wheels/cerebro_engine-0.4.8-py3-none-any.whl \
        | sha256sum -c -
    sha256sum -c SHA256SUMS
) | tee "$BASE/b3-checksums.txt"
PATH="$BASE/b2-bin:$PATH" bash "$B2_BUNDLE/install.sh" --prefix "$BASE/b2-engine" --bin-dir "$BASE/b2-bin" </dev/null
PATH="$BASE/b3-bin:$PATH" bash "$B3_BUNDLE/install.sh" --prefix "$BASE/b3-engine" --bin-dir "$BASE/b3-bin" </dev/null
"$BASE/b2-bin/cerebro" --version
"$BASE/b3-bin/cerebro" --version
```

Expect `Cerebro 0.4.7` and `Cerebro 0.4.8`, respectively. Give Hermes the
absolute `BASE` path, both launcher paths and the two checksum logs.

## Hermes verification through the public CLI

Run the following block with `BASE` set to the operator's absolute test directory.
The fixture registers one new directory under `BASE` using B2. Both CLIs use
that exact path. If a run fails, keep its evidence and use a fresh base for
another run.

```bash
unset HERMES_SKILLS_DIR
cd "$BASE"
python3 -I - "$BASE" "$BASE/b2-bin/cerebro" "$BASE/b3-bin/cerebro" <<'PY'
import json
from pathlib import Path
import subprocess
import sys

base, b2, b3 = map(Path, sys.argv[1:])
work = base / "workspace"
work.mkdir(mode=0o700)
evidence_path = base / "test16-evidence.jsonl"
evidence = evidence_path.open("x", encoding="utf-8", buffering=1)

def record(value):
    evidence.write(json.dumps(value, ensure_ascii=False) + "\n")

def call(cli, *args, error=None, plain=False):
    command = [str(cli), *map(str, args)]
    result = subprocess.run(command, input="", text=True, capture_output=True, timeout=30)
    record({"command": command, "exit_code": result.returncode,
            "stdout": result.stdout, "stderr": result.stderr})
    assert result.returncode == (1 if error else 0), (command, result.stdout, result.stderr)
    if plain:
        return result.stdout.strip()
    if error:
        payload = json.loads(result.stderr.splitlines()[-1])
        assert (payload["status"], payload["code"]) == ("error", error), payload
        return payload
    payload = json.loads(result.stdout)
    assert payload["status"] == "success", payload
    return payload.get("data", payload)

def bills(cli, *args, **expect):
    return call(cli, "bills", "-d", work, *args, **expect)

def install(cli, *args):
    return call(cli, "modules", "install", "bills", "-d", work, *args)["schema_upgrade"]

def check_module(cli, version):
    modules = call(cli, "modules", "list", "-d", work, "--json")["modules"]
    entry, = [entry for entry in modules if entry["name"] == "bills"]
    assert (entry["status"], entry["integration"]["module_version"]) == ("installed", version), entry

assert call(b2, "--version", plain=True) == "Cerebro 0.4.7"
assert call(b3, "--version", plain=True) == "Cerebro 0.4.8"
assert install(b2, "--yes") == {"from": 0, "to": 2, "applied": True}
check_module(b2, "1.1.0")
old_status = bills(b2, "status")
assert (old_status["schema_version"], old_status["integrity"]) == (2, "ok"), old_status

category = bills(b2, "categories", "create", "TEST 16 Utilities")
manual = bills(b2, "create", "TEST 16 Manual", "--amount", "125.375", "--currency", "BHD",
               "--amount-kind", "confirmed", "--due-date", "2027-01-10",
               "--period-start", "2027-01-01", "--period-end", "2027-01-31", "--category", category["id"])
template = bills(b2, "recurring", "create", "TEST 16 Monthly", "--frequency", "monthly",
                 "--start-date", "2027-01-31", "--end-date", "2027-03-31", "--amount", "40.125",
                 "--currency", "BHD", "--amount-kind", "estimated", "--category", category["id"])
template_id = template["id"]
bills(b2, "recurring", "pause", template_id, "--effective-date", "2027-02-01")
bills(b2, "recurring", "resume", template_id, "--effective-date", "2027-03-01")
span = ("--from", "2027-01-01", "--through", "2027-03-31", "--template", template_id)
generated = bills(b2, "recurring", "generate", *span)
assert (generated["created"], generated["existing"], generated["skipped"]) == (2, 0, 1), generated
january, february, march = generated["items"]
assert february["reason"] == "paused", february
bill_ids = (manual["id"], january["bill_id"], march["bill_id"])
bills(b2, "delete", bill_ids[2], "--yes")

def snapshot(cli):
    return {
        "categories": bills(cli, "categories", "list", "--status", "all")["items"],
        "all_bills": bills(cli, "list", "--status", "all")["items"],
        "bills": [bills(cli, "get", key, "--include-deleted") for key in bill_ids],
        "template": bills(cli, "recurring", "get", template_id),
        "occurrences": bills(cli, "recurring", "upcoming", *span),
    }

before = snapshot(b2)
assert before["categories"] == [category]
assert len(before["all_bills"]) == 3
assert before["bills"][0] == manual
assert (manual["amount"], manual["currency"], manual["due_date"], manual["period_start"], manual["period_end"]) == (
    "125.375", "BHD", "2027-01-10", "2027-01-01", "2027-01-31"
)
assert before["template"]["pauses"] == [{"start_date": "2027-02-01", "resume_date": "2027-03-01"}]
for occurrence, date, deleted in zip(before["bills"][1:], ("2027-01-31", "2027-03-31"), (False, True), strict=True):
    assert (occurrence["template_id"], occurrence["occurrence_date"], occurrence["due_date"],
            occurrence["amount"], occurrence["currency"], bool(occurrence["deleted_at"])) == (
        template_id, date, date, "40.125", "BHD", deleted
    ), occurrence
assert (before["occurrences"]["missing"], before["occurrences"]["existing"],
        before["occurrences"]["skipped"]) == (0, 2, 1), before["occurrences"]
record({"checkpoint": "before_migration", "status": old_status, "snapshot": before})

bills(b3, "payments", "list", manual["id"], error="bills_upgrade_required")
assert bills(b2, "status") == old_status
assert install(b3) == {"from": 2, "to": 3, "applied": True}
check_module(b3, "1.2.0")
new_status = bills(b3, "status")
assert (new_status["schema_version"], new_status["integrity"]) == (3, "ok"), new_status
for field in ("database_id", "profile_id", "database"):
    assert new_status[field] == old_status[field], (field, old_status, new_status)
after = snapshot(b3)
assert after == before, (before, after)
record({"checkpoint": "after_migration", "status": new_status, "snapshot": after})
assert install(b3) == {"from": 3, "to": 3, "applied": False}
bills(b2, "status", error="bills_schema_unsupported")

manual_id = manual["id"]
assert bills(b3, "payments", "list", manual_id)["items"] == []
payment = bills(b3, "payments", "add", manual_id, "--amount", "25.125", "--date", "2027-01-12",
                "--note", "TEST 16 receipt")
assert (payment["bill_id"], payment["amount"], payment["currency"], payment["payment_date"], payment["deleted_at"]) == (
    manual_id, "25.125", "BHD", "2027-01-12", None
), payment
assert bills(b3, "payments", "list", manual_id)["items"] == [payment]
summary = bills(b3, "payments", "summary", manual_id)
assert summary == {"bill_id": manual_id, "currency": "BHD", "amount_kind": "confirmed",
                   "bill_amount": "125.375", "total_paid": "25.125", "remaining_amount": "100.250",
                   "payment_status": "partially_paid"}, summary
again = bills(b3, "recurring", "generate", *span)
assert (again["created"], again["existing"], again["skipped"]) == (0, 2, 1), again
assert [item["bill"]["id"] for item in again["items"] if item["status"] == "existing"] == list(bill_ids[1:]), again
assert snapshot(b3) == before
record({"result": "PASS", "workspace": str(work), "database_id": new_status["database_id"],
        "profile_id": new_status["profile_id"], "category_id": category["id"], "template_id": template_id,
        "manual_bill_id": manual_id, "active_generated_bill_id": bill_ids[1],
        "soft_deleted_generated_bill_id": bill_ids[2], "payment_id": payment["id"], "summary": summary})
evidence.close()
print(f"PASS TEST 16. Evidence: {evidence_path}")
PY
```

For acceptance, inspect the checksum logs and both JSON checkpoints. Expect
schema 2 before migration and schema 3 after it in the same database and
profile. The confirmed manual bill stays at `125.375 BHD`. The two generated
bills stay at `40.125 BHD` and retain their original UUIDs, template UUID,
scheduled dates and March deletion timestamp. February stays skipped and
the pause interval stays recorded. The new `25.125 BHD` payment is linked
to the same manual bill and leaves `100.250 BHD` outstanding.

Report PASS for TEST 16 only after independently running the public CLI fixture
and confirming these observations. Attach both checksum logs and
`test16-evidence.jsonl`. Report a tooling or artifact blocker separately from
a migration failure. The overall B3 result remains pending TEST 16.
