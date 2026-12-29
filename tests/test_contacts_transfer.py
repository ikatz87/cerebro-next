"""Contact data round trips, transaction rollback, hostile paths and isolation."""

import csv
import json
import os

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.modules import install_module
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules import contacts as c
from cerebro.modules import contacts_relations as roles
from cerebro.modules.contacts_transfer import FIELDS, export_contacts, import_contacts


@pytest.fixture
def roots(tmp_path, monkeypatch):
    result = []
    for name in ("one", "two"):
        root = tmp_path / name
        root.mkdir(mode=0o700)
        register_profile(root)
        install_module(root, "contacts")
        result.append(root)
    monkeypatch.chdir(result[0])
    return result


@pytest.mark.parametrize("suffix", [".json", ".csv"])
def test_all_portable_fields_unicode_and_relations_round_trip(roots, tmp_path, suffix):
    first = c.create_contact(roots[0], "Đorđe", surname="Čačić", phone="+381 123", email="a@example.test",
                             fixed_phone="234", additional_phone="345", business_phone="456",
                             notes='=SUM(1,2)\nŠđž; comma, and "quotes"', tags=["porodica"], groups=["Kuća"],
                             is_favorite=True, social_profiles='{"test":"url"}')
    second = c.create_contact(roots[0], "Ana", middle_name="Ž", nickname="A", notes="",
                              relations=[{"type": "friend", "target_id": first["id"]}])
    deleted = c.create_contact(roots[0], "Deleted")
    c.change_trash_state(roots[0], deleted["id"], delete=True, expected=c.deletion_preview(roots[0], deleted["id"]))
    c.create_contact(roots[1], "Existing")
    path = tmp_path / ("contacts" + suffix)
    assert export_contacts(roots[0], path)["exported"] == 2
    result = import_contacts(roots[1], path)
    assert result["imported"] == 2
    imported = c.list_contacts(roots[1])[1:]
    for old, new in zip([first, second], imported):
        for field in FIELDS:
            if field != "relations":
                assert new[field] == old[field], field
    assert imported[1]["relations"] == [{"type": "friend", "target_id": imported[0]["id"]}]
    assert len(c.list_contacts(roots[0])) == 2
    assert not c.contacts_audit(roots[1])
    if suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert rows[0]["phone"].startswith('"') and rows[0]["notes"].startswith('"')


def document(path, records):
    path.write_text(json.dumps({"format_version": 1, "contacts": records}, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("suffix", [".csv", ".json"])
def test_qualified_roles_remap_without_alias_substitution_or_history(roots, tmp_path, suffix):
    source, target = roots
    for name in ("Child", "Parent"):
        c.create_contact(source, name)
    c.create_contact(target, "Existing")
    roles.register_type(source, "coach", "Team coach", inverse="Trainee")
    roles.add_relation(source, 2, 1, "parent")
    roles.add_relation(source, 1, 2, "Trainee")
    original = roles.add_relation(source, 2, 1, "friend")
    roles.replace_relation(source, 1, 2, "friend", "spouse", original["id"])
    path = tmp_path / ("portable" + suffix)
    assert export_contacts(source, path)["omitted_relations"] == 0
    roles.add_alias(target, "neighbor", "coach")
    db = target / ".cerebro/contacts/contacts.sqlite3"
    before = db.read_bytes()
    with pytest.raises(ProfileError, match="Unknown relationship"):
        import_contacts(target, path)
    assert db.read_bytes() == before
    # A same-ID type with the wrong symmetry cannot substitute either.
    third = tmp_path / "independent"
    third.mkdir(mode=0o700)
    register_profile(third)
    install_module(third, "contacts")
    roles.register_type(third, "coach", "Coach")
    with pytest.raises(ProfileError, match="Unknown relationship"):
        import_contacts(third, path)
    assert not c.list_contacts(third)
    fourth = tmp_path / "compatible"
    fourth.mkdir(mode=0o700)
    register_profile(fourth)
    install_module(fourth, "contacts")
    c.create_contact(fourth, "Unrelated")
    roles.register_type(fourth, "coach", "Trainer", inverse="Athlete")
    assert import_contacts(fourth, path)["id_map"] == {1: 2, 2: 3}
    links = roles.relationships(fourth, 2, 3, history=True)["relationships"]
    assert len(links) == 3 and all(row["active"] for row in links)
    assert {row["type"] for row in links} == {"inverse:parent", "inverse:coach", "spouse"}
    assert {row["type"] for row in c.get_contact(fourth, 3)["relations"]} == {"parent", "coach", "spouse"}


@pytest.mark.parametrize("initial,invalid", [
    *(pytest.param("good friends", kind, id=kind)
      for kind in ("unknown", "partner", "student", "spouse", "romantic_partner", "retired")),
    ("symmetric:spouse", "romantični partner"),
    ("symmetric:romantic_partner", "supružnik"),
])
def test_import_rolls_back_previous_rows_groups_roles_and_outbox(roots, tmp_path, initial, invalid):
    root = roots[0]
    roles.register_type(root, "retired", "Inactive")
    roles.retire_type(root, "retired")
    path = tmp_path / "invalid.json"
    document(path, [
        {"name": "One", "id": 10, "groups": ["Rollback"],
         "relations": [{"type": initial, "target_id": 20}]},
        {"name": "Two", "id": 20, "relations": [
            {"type": "colleague", "target_id": 10}, {"type": invalid, "target_id": 10},
        ]},
    ])
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    with pytest.raises(ProfileError) as caught:
        import_contacts(root, path)
    assert caught.value.code == ("ambiguous_relation" if invalid in {"student", "partner"} else "invalid_relation")
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("problem", ["duplicate", "trash_duplicate", "invalid_last", "missing_relation", "self_relation", "duplicate_id"])
def test_failed_batch_is_fully_rolled_back(roots, tmp_path, problem):
    original = c.create_contact(roots[0], "Original", phone="123")
    if problem == "trash_duplicate":
        c.change_trash_state(roots[0], original["id"], delete=True, expected=c.deletion_preview(roots[0], original["id"]))
    records = [{"id": 10, "name": "Good", "phone": "234"}]
    records.append({
        "duplicate": {"name": "Original", "phone": "123"},
        "trash_duplicate": {"name": "Original", "phone": "123"},
        "invalid_last": {"name": "Bad", "phone": "oops"},
        "missing_relation": {"name": "Bad", "relations": [{"type": "friend", "target_id": original["id"]}]},
        "self_relation": {"id": 11, "name": "Bad", "relations": [{"type": "friend", "target_id": 11}]},
        "duplicate_id": {"id": 10, "name": "Bad"},
    }[problem])
    path = tmp_path / "input.json"
    document(path, records)
    database = roots[0] / ".cerebro/contacts/contacts.sqlite3"
    before = database.read_bytes()
    with pytest.raises(ProfileError):
        import_contacts(roots[0], path)
    assert database.read_bytes() == before


def test_same_names_are_not_merged_and_internal_duplicates_fail(roots, tmp_path):
    path = tmp_path / "input.json"
    document(path, [{"name": "Ana", "phone": "123"}, {"name": "Ana", "phone": "234"}])
    assert import_contacts(roots[0], path)["imported"] == 2
    document(path, [{"name": "Bob", "phone": "456"}, {"name": "Bob", "phone": "456"}])
    with pytest.raises(ProfileError):
        import_contacts(roots[0], path)
    assert len(c.list_contacts(roots[0])) == 2


@pytest.mark.parametrize("data", [b'{}', b'{"format_version":1,"contacts":[],"contacts":[]}', b'\xff',
                                  b'{"format_version":1,"contacts":[{"name":"X","unknown":1}]}',
                                  b'{"format_version":1,"contacts":[{"name":"X","is_favorite":1}]}'])
def test_invalid_json_rejected_without_data_changes(roots, tmp_path, data):
    path = tmp_path / "input.json"
    path.write_bytes(data)
    with pytest.raises(ProfileError):
        import_contacts(roots[0], path)
    assert c.list_contacts(roots[0]) == []


def test_csv_optional_columns_and_invalid_rows(roots, tmp_path):
    path = tmp_path / "input.csv"
    path.write_text('name,phone,tags\nŽeljko,+381123,"[""porodica""]"\n', encoding="utf-8")
    assert import_contacts(roots[0], path)["imported"] == 1
    assert c.list_contacts(roots[0])[0]["tags"] == ["porodica"]
    for text in ('name,name\na,b\n', 'name,is_favorite\nAna,yes\n', 'name\nAna,extra\n', 'name,phone\nAna\n'):
        path.write_text(text)
        with pytest.raises(ProfileError):
            import_contacts(roots[0], path)
    assert len(c.list_contacts(roots[0])) == 1


def test_export_omits_deleted_relations_with_explicit_count(roots, tmp_path):
    first = c.create_contact(roots[0], "One")
    c.create_contact(roots[0], "Two", relations=[{"type": "friend", "target_id": first["id"]}])
    c.change_trash_state(roots[0], first["id"], delete=True, expected=c.deletion_preview(roots[0], first["id"]))
    path = tmp_path / "export.json"
    assert export_contacts(roots[0], path)["omitted_relations"] == 1
    assert import_contacts(roots[1], path)["imported"] == 1


def test_no_overwrite_and_unsafe_paths_or_special_files(roots, tmp_path):
    path = tmp_path / "existing.json"
    path.write_bytes(b"Keep")
    with pytest.raises(ProfileError, match="Destination exists"):
        export_contacts(roots[0], path)
    assert path.read_bytes() == b"Keep"
    link = tmp_path / "link.json"
    link.symlink_to(path)
    fifo = tmp_path / "fifo.json"
    os.mkfifo(fifo)
    directory_link = tmp_path / "dirlink"
    directory_link.symlink_to(roots[1], target_is_directory=True)
    for target in (link, fifo, directory_link / "file.json", roots[0] / "../traversal.json"):
        for operation in (import_contacts, export_contacts):
            with pytest.raises((ProfileError, OSError)):
                operation(roots[0], target)
    assert path.read_bytes() == b"Keep"
    assert not (roots[1] / "file.json").exists()


def test_cli_exports_and_imports_actual_contact_data(roots, tmp_path, monkeypatch):
    c.create_contact(roots[0], "Čćšđž", phone="123")
    path = tmp_path / "data.json"
    runner = CliRunner()
    exported = runner.invoke(app, ["contacts", "export", str(path)])
    assert exported.exit_code == 0, exported.output
    monkeypatch.chdir(roots[1])
    imported = runner.invoke(app, ["contacts", "import", str(path)])
    assert imported.exit_code == 0, imported.output
    assert c.list_contacts(roots[1])[0]["name"] == "Čćšđž"
