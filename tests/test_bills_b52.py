"""Exercise keyed requests and migration of a workspace written by Engine 0.4.11."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import file_digest
import io
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tarfile
import threading
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest

from cerebro.core.graph.relationships import get_relationship
from cerebro.core.graph.storage import upgrade_graph
from cerebro.core.modules import install_module, install_new_workspace_module
from cerebro.module_sdk import ModuleError
from cerebro.modules.bills import migrations, payments, service, storage


PROJECT = Path(__file__).resolve().parents[1]
RELEASE_V4 = "5e493cafd43c894edb2c540aa1cb42a22d3e92ac"
RELEASE_WHEEL_SHA256 = "d8245268cf891d37676f1271d41f0e5c9b5fa604d27284cb9490c82a7bc20c96"
V4_MIGRATION_CHECKSUM = "5d1957a03e9d1fa9af882a218093cb0244a6407be9262719b34f616b87415ff3"
PAYMENT_DATE = "2027-01-10"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    assert install_new_workspace_module(tmp_path, "bills")["schema_upgrade"] == {
        "from": 0, "to": 5, "applied": True,
    }
    return tmp_path


def run_process(root, command, *arguments, package=PROJECT):
    env = {**os.environ, "PYTHONPATH": str(package)}
    env.pop("HERMES_SKILLS_DIR", None)
    env.pop("CEREBRO_SKILLS_DIR", None)
    return subprocess.run(
        [sys.executable, *command, *(str(arg) for arg in arguments)],
        cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
    )


def cli_payment(root, bill_id, key, *options, amount="30"):
    return run_process(
        root, ("-m", "cerebro"), "bills", "-d", root, "payments", "add", bill_id,
        "--amount", amount, "--date", PAYMENT_DATE, "--idempotency-key", key, *options,
    )


def payload(result, error=None):
    assert result.returncode == (1 if error else 0), result.stdout + result.stderr
    if error:
        body = json.loads(result.stderr)
        assert (body["status"], body["code"]) == ("error", error)
        return body
    body = json.loads(result.stdout)
    assert body["status"] == "success"
    return body["data"]


def bill(root, *, amount="100", currency="EUR"):
    return service.create_bill(root, "Utility", amount=amount, currency=currency, amount_kind="confirmed")["id"]


def add(root, bill_id, key=None, *, amount="30", **metadata):
    return payments.add_payment(root, bill_id, amount=amount, payment_date=PAYMENT_DATE, idempotency_key=key,
                                **metadata)


def test_public_key_normalization_conflicts_and_equivalent_new_payment(root):
    bill_id, other_bill = bill(root), bill(root, currency="JPY")
    original = payload(cli_payment(root, bill_id.upper(), "invoice-A:1", "--reference", "  wire  ", amount="030"))
    assert original["replayed"] is False
    assert original["idempotency_key"] == "invoice-A:1" and UUID(original["id"]).version == 4
    assert original["reference"] == "wire" and original["amount"] == "30.00"
    database = Path(service.status(root)["database"])
    before = database.read_bytes()
    replay = payload(cli_payment(root, bill_id, "invoice-A:1", "--note", "", "--reference", "wire", amount="30.00"))
    assert replay == {**original, "replayed": True}
    for selected_bill, amount, reference in ((bill_id, "31", "wire"), (other_bill, "30", "wire"),
                                             (bill_id, "30", "changed")):
        conflict = payload(cli_payment(root, selected_bill, "invoice-A:1", "--reference", reference, amount=amount),
                           "idempotency_conflict")
        assert conflict["payment_id"] == original["id"]
    assert database.read_bytes() == before
    identical = payload(cli_payment(root, bill_id, "invoice-a:1", "--reference", "wire"))
    assert identical["id"] != original["id"] and identical["replayed"] is False
    assert payments.payment_summary(root, bill_id)["total_paid"] == "60.00"
    assert payments.list_payments(root, other_bill)["items"] == []
    assert not (root / ".cerebro/graph.sqlite3").exists()


@pytest.mark.parametrize("key", ("", "key with space", "é", "a" * 129))
def test_invalid_key_never_creates_payment(root, key):
    bill_id = bill(root)
    payload(cli_payment(root, bill_id, key), "invalid_idempotency_key")
    assert payments.list_payments(root, bill_id)["items"] == []


def test_legacy_duplicate_protection_and_workspace_key_scope(root):
    bill_id = bill(root)
    legacy = add(root, bill_id)
    assert "idempotency_key" not in legacy and "replayed" not in legacy
    with pytest.raises(ModuleError) as error:
        add(root, bill_id, amount="30.00", note="")
    assert error.value.code == "duplicate_payment" and error.value.details["payment_id"] == legacy["id"]
    keyed = add(root, bill_id, "same")
    assert keyed["id"] != legacy["id"]
    other = root / "other"
    other.mkdir(mode=0o700)
    install_new_workspace_module(other, "bills")
    assert add(other, bill(other), "same")["id"] != keyed["id"]


def test_each_creation_parameter_is_preserved_in_the_original_request(root):
    bill_id = bill(root)
    fields = {"note": "exact  note", "method": "cash", "channel": "atm", "reference": "same"}
    original = add(root, bill_id, "param-identity", **fields)
    for name, value in (("note", "exact note"), ("method", "card"), ("channel", "bank_branch"),
                        ("reference", "different")):
        with pytest.raises(ModuleError) as error:
            add(root, bill_id, "param-identity", **{**fields, name: value})
        assert error.value.code == "idempotency_conflict"
    with pytest.raises(ModuleError) as error:
        payments.add_payment(root, bill_id, amount="30", payment_date="2027-01-11",
                             idempotency_key="param-identity", **fields)
    assert error.value.code == "idempotency_conflict"
    with storage.transaction(root) as (db, *_):
        request = db.execute("SELECT idempotency_request FROM payments WHERE id=?", (original["id"],)).fetchone()[0]
    assert json.loads(request) == {
        **fields, "bill_id": bill_id, "payment_date": PAYMENT_DATE, "amount": 300_000, "currency": "EUR",
    }


def test_inactive_restore_and_retry_after_billing_changes(root, monkeypatch):
    bill_id = bill(root)
    original = add(root, bill_id, "restore")
    deleted = payments.change_payment_lifecycle(root, original["id"], deleted=True)
    # A currency change while the payment is inactive does not change its original request identity.
    service.update_bill(root, bill_id, amount="100", currency="JPY")
    with pytest.raises(ModuleError) as error:
        add(root, bill_id, "restore", amount="30.00")
    assert error.value.code == "payment_inactive"
    assert error.value.details["payment_id"] == original["id"]
    assert error.value.details["deleted_at"] == deleted["deleted_at"]
    with pytest.raises(ModuleError) as error:
        payments.change_payment_lifecycle(root, original["id"], deleted=False)
    assert error.value.code == "payment_currency_conflict"

    service.update_bill(root, bill_id, amount="100", currency="EUR")
    replacement = add(root, bill_id, "replacement", amount="80")
    with pytest.raises(ModuleError) as error:
        payments.change_payment_lifecycle(root, original["id"], deleted=False)
    assert error.value.code == "payment_exceeds_balance"
    assert payments.get_payment(root, original["id"]) == deleted
    payments.change_payment_lifecycle(root, replacement["id"], deleted=True)
    monkeypatch.setattr(payments.validate, "utc_now", lambda: "2027-02-01T00:00:00.000000Z")
    restored = payments.change_payment_lifecycle(root, original["id"], deleted=False)
    assert restored["id"] == original["id"] and restored["idempotency_key"] == "restore"
    assert restored["updated_at"] != original["updated_at"]
    assert add(root, bill_id, "restore", amount="30.00") == {**restored, "replayed": True}
    assert payments.payment_summary(root, bill_id)["total_paid"] == "30.00"


@pytest.mark.parametrize(("keys", "capacity", "returncodes", "unique_payments"), (
    (("first", "first"), "50", [0, 0], 1),
    (("first", "second"), "50", [0, 1], 1),
    (("first", "second"), "60", [0, 0], 2),
))
def test_simultaneous_cli_writers_respect_uniqueness_and_capacity(root, keys, capacity, returncodes, unique_payments):
    bill_id = bill(root, amount=capacity)
    barrier = threading.Barrier(2)

    def submit(key):
        barrier.wait(timeout=10)
        return cli_payment(root, bill_id, key)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, keys))
    assert sorted(result.returncode for result in results) == returncodes
    successful = [payload(result) for result in results if result.returncode == 0]
    assert len({row["id"] for row in successful}) == unique_payments
    if keys[0] == keys[1]:
        assert sorted(row["replayed"] for row in successful) == [False, True]
    else:
        assert all(row["replayed"] is False for row in successful)
        if 1 in returncodes:
            payload(next(result for result in results if result.returncode), "payment_exceeds_balance")
    assert payments.payment_summary(root, bill_id)["total_paid"] == f"{30 * unique_payments}.00"


INTERRUPT_PAYMENT = """
import os
from pathlib import Path
import signal
import sys
from cerebro.modules.bills import payments

def terminate(*_):
    os.kill(os.getpid(), signal.SIGKILL)

if sys.argv[3] == "before":
    # Serializing the inserted row still runs inside the transaction.
    payments._payment = terminate
payments.add_payment(Path(sys.argv[1]), sys.argv[2], amount="30", payment_date="2027-01-10",
                     idempotency_key="response-lost")
# add_payment exits the transaction context before the caller can emit JSON.
terminate()
"""


@pytest.mark.parametrize("committed", (True, False))
def test_retry_after_process_dies_around_commit(root, committed):
    bill_id = bill(root)
    lost = run_process(root, ("-c", INTERRUPT_PAYMENT), root, bill_id, "after" if committed else "before")
    assert lost.returncode == -signal.SIGKILL and not lost.stdout and not lost.stderr
    if not committed:
        from cerebro.core.profiles import require_registration
        from recovery_support import restore_latest
        restore_latest(require_registration(root)["profile_id"])
    rows = payments.list_payments(root, bill_id)["items"]
    assert len(rows) == int(committed)
    retried = payload(cli_payment(root, bill_id, "response-lost"))
    assert retried["replayed"] is committed
    if committed:
        assert retried["id"] == rows[0]["id"]
    assert payments.payment_summary(root, bill_id)["total_paid"] == "30.00"


def test_database_enforces_immutable_unique_request_identity(root):
    payment = add(root, bill(root), "one")
    with storage.transaction(root, write=True) as (db, *_):
        with pytest.raises(sqlite3.IntegrityError, match="Payment request identity is immutable"):
            db.execute("UPDATE payments SET idempotency_key='two' WHERE id=?", (payment["id"],))
        with pytest.raises(sqlite3.IntegrityError, match="payments.idempotency_key"):
            db.execute(
                "INSERT INTO payments (id, bill_id, amount, currency, payment_date, created_at, updated_at, "
                "idempotency_key, idempotency_request) "
                "SELECT ?, bill_id, amount, currency, payment_date, created_at, updated_at, "
                "idempotency_key, idempotency_request FROM payments WHERE id=?",
                (str(uuid4()), payment["id"]),
            )


BUILD_HISTORICAL_WORKSPACE = """
import json
from pathlib import Path
import sys
from cerebro import __version__
from cerebro.core.graph.registry import list_entities
from cerebro.core.graph.relationships import create_relationship
from cerebro.core.modules import install_module, install_new_workspace_module
from cerebro.modules.contacts import create_contact
from cerebro.modules.bills import payments, providers, service

assert __version__ == "0.4.11"
root = Path(sys.argv[1])
install_new_workspace_module(root, "bills")
install_module(root, "contacts")
create_contact(root, "First")
create_contact(root, "Second")
first, second = list_entities(root)
relation = create_relationship(root, first["node_uid"], second["node_uid"], "KNOWS")
category = service.create_category(root, "Utility")
provider = providers.create_provider(root, "Water company")
bill = service.create_bill(root, "Water", amount="100", currency="EUR", amount_kind="confirmed",
                           category_id=category["id"], provider_id=provider["id"])
active = payments.add_payment(root, bill["id"], amount="30", payment_date="2027-01-10",
                              method="bank_transfer", channel="mobile_banking", reference="retained-1")
inactive = payments.add_payment(root, bill["id"], amount="50", payment_date="2027-01-11", note="original note")
inactive = payments.change_payment_lifecycle(root, inactive["id"], deleted=True)
print(json.dumps({"bill": bill, "active": active, "inactive": inactive, "relationship": relation}))
"""


@pytest.fixture
def released_source(tmp_path):
    package = tmp_path / "released"
    package.mkdir()
    wheel = os.environ.get("CEREBRO_BILLS_V4_WHEEL")
    if wheel:
        with Path(wheel).open("rb") as stream:
            assert file_digest(stream, "sha256").hexdigest() == RELEASE_WHEEL_SHA256
            stream.seek(0)
            with ZipFile(stream) as archive:
                archive.extractall(package)
        return package
    if not (PROJECT / ".git").exists():
        pytest.skip("Historical release test requires a Git checkout")
    available = subprocess.run(["git", "cat-file", "-e", RELEASE_V4], cwd=PROJECT, capture_output=True, timeout=10)
    if available.returncode != 0:
        pytest.skip("Historical Engine 0.4.11 source is absent from this Git checkout")
    result = subprocess.run(["git", "archive", RELEASE_V4, "cerebro"], cwd=PROJECT, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr.decode()
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        archive.extractall(package, filter="data")
    return package


def test_v4_upgrade_is_atomic_and_preserves_historical_rows_and_graph(tmp_path, released_source, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    seeded = run_process(root, ("-c", BUILD_HISTORICAL_WORKSPACE), root, package=released_source)
    assert seeded.returncode == 0, seeded.stdout + seeded.stderr
    expected = json.loads(seeded.stdout)
    bills_db = root / ".cerebro/bills/bills.sqlite3"
    graph_db = root / ".cerebro/graph.sqlite3"
    before, graph_before = bills_db.read_bytes(), graph_db.read_bytes()

    def graph_snapshot():
        with closing(sqlite3.connect(graph_db)) as db:
            return [db.execute(query).fetchall() for query in (
                "SELECT * FROM graph_meta",
                "SELECT * FROM graph_modules ORDER BY module_name",
                "SELECT * FROM graph_nodes ORDER BY node_id",
                "SELECT * FROM graph_relationships ORDER BY relationship_uid",
                "SELECT name, symmetric, builtin, created_at FROM graph_relationship_types ORDER BY name",
                "SELECT * FROM schema_migrations WHERE version <= 3 ORDER BY version",
            )]

    historical_graph = graph_snapshot()
    with closing(sqlite3.connect(bills_db)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        assert db.execute("SELECT checksum FROM schema_migrations WHERE version=4").fetchone() == (
            V4_MIGRATION_CHECKSUM,
        )
        historical_ledger = db.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall()
    with pytest.raises(ModuleError) as error:
        service.status(root)
    assert error.value.code == "bills_upgrade_required"
    assert error.value.details["integrity"] == "incomplete"
    assert bills_db.read_bytes() == before

    steps = migrations.MIGRATIONS
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", (*steps[:-1], (*steps[-1], "INVALID SQL")))
        with pytest.raises(ModuleError) as error:
            install_module(root, "bills")
        assert error.value.code == "bills_database_error"
    assert bills_db.read_bytes() == before and graph_db.read_bytes() == graph_before

    assert install_module(root, "bills")["schema_upgrade"] == {"from": 4, "to": 5, "applied": True}
    with closing(sqlite3.connect(bills_db)) as db:
        assert migrations.validate_schema(db) == 5
        assert db.execute("SELECT * FROM schema_migrations WHERE version <= 4 ORDER BY version").fetchall() == (
            historical_ledger
        )
        assert db.execute("SELECT idempotency_key, idempotency_request FROM payments").fetchall() == [(None, None)] * 2
    bill_id = expected["bill"]["id"]
    assert service.get_bill(root, bill_id) == expected["bill"]
    assert payments.list_payments(root, bill_id, status="all")["items"] == [expected["active"], expected["inactive"]]
    assert graph_db.read_bytes() == graph_before

    upgrade_graph(root)
    assert get_relationship(root, expected["relationship"]["relationship_uid"]) == expected["relationship"]
    assert graph_snapshot() == historical_graph
    with closing(sqlite3.connect(graph_db)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        assert db.execute("SELECT count(description) FROM graph_relationship_types").fetchone() == (0,)
    updated, graph_updated = bills_db.read_bytes(), graph_db.read_bytes()
    assert install_module(root, "bills")["schema_upgrade"] == {"from": 5, "to": 5, "applied": False}
    assert bills_db.read_bytes() == updated and graph_db.read_bytes() == graph_updated
