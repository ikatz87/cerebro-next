"""Upravljanje registrovanim grupama; contacts.groups je jedini izvor članstava."""

import json
import sqlite3
from uuid import uuid4

from cerebro.mutation import protect
from cerebro.core.profiles import ProfileError
from cerebro.modules import contacts as c


def _group(connection, name):
    row = connection.execute("SELECT * FROM contact_groups WHERE key = ?", (c._group_key(name),)).fetchone()
    if row is None:
        raise ProfileError("Group does not exist.", "group_not_found")
    return dict(row)


@protect
def list_groups(root):
    with c._database(root) as connection, connection:
        connection.execute("BEGIN")
        rows = connection.execute(
            'SELECT g.name, g.key, COUNT(m.contact_id) AS members_count FROM contact_groups AS g '
            'LEFT JOIN (SELECT c.id AS contact_id, j.value AS name FROM contacts AS c, '
            'json_each(c."groups") AS j WHERE c.deleted_at IS NULL) AS m ON m.name = g.name '
            'GROUP BY g.key ORDER BY g.key, g.name'
        )
        return [{"name": row["name"], "members_count": row["members_count"]} for row in rows]


@protect
def create_group(root, name):
    name = c.group_name(name)
    with c._database(root) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute("INSERT INTO contact_groups VALUES (?, ?, ?)",
                               (c._group_key(name), name, str(uuid4())))
        except sqlite3.IntegrityError as exc:
            raise ProfileError("Group already exists.", "group_already_exists") from exc
        return {"name": name, "members_count": 0}


@protect
def change_membership(root, name, contact_id, *, remove=False):
    name = c.group_name(name)
    c._identifier(contact_id)
    with c._database(root) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        group = _group(connection, name)
        row = c._row(connection, contact_id)
        members = c._stored_array(row["groups"], "groups")
        present = group["name"] in members
        changed = present if remove else not present
        if changed:
            if remove:
                members.remove(group["name"])
            else:
                members.append(group["name"])
            encoded = c._array(members, "groups")
            connection.execute('UPDATE contacts SET "groups" = ? WHERE id = ?', (encoded, contact_id))
        return {"group": group["name"], "contact_id": contact_id,
                "removed" if remove else "added": changed}


@protect
def group_members(root, name):
    name = c.group_name(name)
    with c._database(root) as connection, connection:
        connection.execute("BEGIN")
        group = _group(connection, name)
        members = [dict(row) for row in connection.execute(
            'SELECT id, name, surname FROM contacts WHERE deleted_at IS NULL '
            'AND EXISTS (SELECT 1 FROM json_each(contacts."groups") WHERE value = ?) ORDER BY id',
            (group["name"],),
        )]
        return {"group": group["name"], "members": members, "total": len(members)}


def _deletion_snapshot(connection, name):
    group = _group(connection, name)
    # Uključuje Trash, da restauracija ne oživi izbrisanu grupu.
    rows = [dict(row) for row in connection.execute(
        'SELECT id, "groups" FROM contacts '
        'WHERE EXISTS (SELECT 1 FROM json_each(contacts."groups") WHERE value = ?) ORDER BY id',
        (group["name"],),
    )]
    return {"group": group, "contacts": rows, "affected_contacts": len(rows)}


@protect
def group_deletion_preview(root, name):
    name = c.group_name(name)
    with c._database(root) as connection, connection:
        connection.execute("BEGIN")
        return _deletion_snapshot(connection, name)


@protect
def delete_group(root, name, *, expected):
    name = c.group_name(name)
    with c._database(root) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        current = _deletion_snapshot(connection, name)
        if current != expected:
            raise ProfileError("Group changed after preview; inspect it and request approval again.", "group_changed")
        display = current["group"]["name"]
        for row in current["contacts"]:
            remaining = [value for value in c._stored_array(row["groups"], "groups") if value != display]
            connection.execute('UPDATE contacts SET "groups" = ? WHERE id = ?',
                               (json.dumps(remaining, ensure_ascii=False), row["id"]))
        connection.execute("DELETE FROM contact_groups WHERE key = ?", (current["group"]["key"],))
        return {"deleted_group": display, "affected_contacts": current["affected_contacts"]}
