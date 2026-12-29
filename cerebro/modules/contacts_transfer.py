"""Bounded, atomic UTF-8 contact data transfer using existing validation rules."""

from contextlib import contextmanager
import csv
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
from uuid import uuid4

from cerebro.mutation import protect
from cerebro.core.profiles import ProfileError
from cerebro.modules import contacts as c
from cerebro.modules import contacts_relations as roles
from cerebro.modules.contacts_relations_schema import Vocabulary

MAX_SIZE = 10 * 1024 * 1024
MAX_CONTACTS = 10000
FIELDS = ["name", *sorted(c.EDITABLE_FIELDS - {"name"})]
CSV_FIELDS = ["id", *FIELDS, "_json_cells"]


def invalid(message):
    raise ProfileError(message, "invalid_import")


@contextmanager
def portable_path(path):
    """Pin the parent directory and reject symlinks/traversal in all components."""
    path = Path(path)
    if ".." in path.parts or not path.name or any(ch in str(path) for ch in "\x00\n\r"):
        raise ProfileError("Contact file path contains traversal or invalid characters.", "invalid_transfer_path")
    path = path.absolute()
    descriptor = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor, path.name
    finally:
        os.close(descriptor)


def file_format(path):
    suffix = Path(path).suffix.lower()
    if suffix not in {".csv", ".json"}:
        raise ProfileError("Use a .csv or .json file.", "unsupported_format")
    return suffix


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def decode_json(text):
    return json.loads(text, object_pairs_hook=unique_object, parse_constant=c._reject_constant)


def read_records(path):
    kind = file_format(path)
    with portable_path(path) as (parent, name):
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SIZE:
                invalid("Import must be a regular file of at most 10 MiB.")
            data = stream.read(MAX_SIZE + 1)
            if len(data) > MAX_SIZE:
                invalid("Import exceeds 10 MiB.")
    try:
        text = data.decode("utf-8-sig")
        if kind == ".json":
            document = decode_json(text)
            if (not isinstance(document, dict) or set(document) != {"format_version", "contacts"}
                    or type(document["format_version"]) is not int or document["format_version"] != 1):
                invalid("Expected format_version=1 and a contacts array.")
            records = document["contacts"]
        else:
            reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
            headers = reader.fieldnames
            if (not headers or "name" not in headers or len(set(headers)) != len(headers)
                    or set(headers) - set(CSV_FIELDS)):
                invalid("CSV requires a unique name header and supported contact columns only.")
            records = []
            for record in reader:
                if None in record or any(value is None for value in record.values()):
                    invalid("CSV row does not match its headers.")
                encoded = decode_json(record.pop("_json_cells", "") or "[]")
                if (not isinstance(encoded, list) or any(not isinstance(key, str) or key not in FIELDS for key in encoded)):
                    invalid("Invalid CSV encoding column.")
                for key in encoded:
                    record[key] = decode_json(record[key])
                    if not isinstance(record[key], str):
                        invalid("Encoded CSV text must be a JSON string.")
                for key in record:
                    value = record[key]
                    if key == "id":
                        record[key] = int(value) if value else None
                    elif key in c.JSON_FIELDS:
                        record[key] = decode_json(value or "[]")
                    elif key == "is_favorite":
                        if value.lower() not in {"", "true", "false"}:
                            invalid("CSV is_favorite must be true or false.")
                        record[key] = value.lower() == "true"
                    elif value == "" and key != "name" and key not in encoded:
                        record[key] = None
                records.append(record)
                if len(records) > MAX_CONTACTS:
                    invalid("Import exceeds 10000 contacts.")
    except (ValueError, UnicodeError, csv.Error, RecursionError, KeyError, TypeError) as exc:
        raise ProfileError("Invalid UTF-8 CSV/JSON contact data.", "invalid_import") from exc
    if not isinstance(records, list) or len(records) > MAX_CONTACTS:
        invalid("contacts must be an array with at most 10000 records.")
    return records


@protect
def import_contacts(root, path):
    records = read_records(path)
    validated = []
    identities = set()
    for record in records:
        if not isinstance(record, dict) or "name" not in record or set(record) - {"id", *FIELDS}:
            invalid("Each contact requires name and supported portable fields only.")
        source_id = record.get("id")
        if source_id is not None:
            c._identifier(source_id)
            if source_id in identities:
                invalid("Duplicate source contact ID.")
            identities.add(source_id)
        values = c._values({key: value for key, value in record.items() if key not in {"id", "relations"}})
        # Veličina datoteke ograničava graf; zajednički kontakt može imati mnogo veza.
        values["relations"] = c._array(record.get("relations"), "relations", max_items=None, max_length=None)
        validated.append((source_id, values))
    with c._database(root, migrate=False) as connection:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            catalog = Vocabulary(connection)
            mapping = {}
            pending = []
            for source_id, values in validated:
                if "groups" in values:
                    values["groups"] = c._registered_groups(connection, values["groups"])
                relations = values.pop("relations", "[]")
                c._duplicate(connection, values)
                try:
                    cursor = connection.execute(
                        f"INSERT INTO contacts ({', '.join(c._column(field) for field in values)}) "
                        f"VALUES ({', '.join('?' for _ in values)})", tuple(values.values()),
                    )
                except sqlite3.IntegrityError as exc:
                    raise ProfileError("An exact contact already exists; the entire import was rolled back.", "duplicate_contact") from exc
                new_id = cursor.lastrowid
                if source_id is not None:
                    mapping[source_id] = new_id
                pending.append((new_id, c._stored_array(relations, "relations")))
            for new_id, relations in pending:
                if not relations:
                    continue
                for relation in relations:
                    if relation["target_id"] not in mapping:
                        invalid("Relation target must reference a contact ID inside this import.")
                    relation["target_id"] = mapping[relation["target_id"]]
                encoded = json.dumps(relations, ensure_ascii=False)
                c._check_relations(connection, encoded, new_id)
                roles.set_relations(connection, new_id, relations, catalog=catalog, replace=False)
    return {"operation": "import", "imported": len(validated), "id_map": mapping}


@protect
def export_contacts(root, path):
    kind = file_format(path)
    with c._read_database(root) as connection:
        catalog = Vocabulary(connection)
        contacts = [c._contact(row, connection) for row in connection.execute(
            "SELECT * FROM contacts WHERE deleted_at IS NULL ORDER BY id")]
    if len(contacts) > MAX_CONTACTS:
        raise ProfileError("Export exceeds 10000 contacts.", "export_too_large")
    ids = {contact["id"] for contact in contacts}
    omitted = 0
    records = []
    for contact in contacts:
        record = {key: contact[key] for key in ["id", *FIELDS]}
        record["relations"] = []
        for relation in contact["relations"]:
            if relation["target_id"] not in ids:
                continue
            # An unrelated target alias must never substitute for a missing
            # technical ID, or silently change the source's symmetry.
            type_id, inverse = catalog.resolve(relation["type"])
            direction = "symmetric" if catalog.types[type_id]["symmetric"] else "inverse" if inverse else "forward"
            record["relations"].append({**relation, "type": f"{direction}:{type_id}"})
        omitted += len(contact["relations"]) - len(record["relations"])
        records.append(record)
    if kind == ".json":
        content = (json.dumps({"format_version": 1, "contacts": records}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    else:
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for record in records:
            row = dict(record)
            encoded = []
            for key in FIELDS:
                value = row[key]
                if key in c.JSON_FIELDS:
                    row[key] = json.dumps(value, ensure_ascii=False)
                elif isinstance(value, bool):
                    row[key] = str(value).lower()
                elif isinstance(value, str) and (value == "" or value.lstrip().startswith(("=", "+", "-", "@"))
                                               or value.startswith(("\t", "\r", "\n"))):
                    row[key] = json.dumps(value, ensure_ascii=False)
                    encoded.append(key)
            row["_json_cells"] = json.dumps(encoded)
            writer.writerow(row)
        content = output.getvalue().encode("utf-8-sig")
    if len(content) > MAX_SIZE:
        raise ProfileError("Export exceeds 10 MiB.", "export_too_large")
    with portable_path(path) as (parent, name):
        temporary = f".contacts-export-{uuid4()}.tmp"
        from cerebro.core.modules import _write_file

        _write_file(parent, temporary, content)
        try:
            try:
                os.link(temporary, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            except FileExistsError as exc:
                raise ProfileError("Destination exists; nothing was overwritten.", "destination_exists") from exc
            os.fsync(parent)
        finally:
            os.unlink(temporary, dir_fd=parent)
    return {"operation": "export", "exported": len(records), "omitted_relations": omitted}
