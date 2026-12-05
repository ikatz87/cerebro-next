"""SQLite preparation hook for supported workspace connections."""

import os
import sqlite3

from cerebro.mutation import before_change


_WRITE_ACTIONS = frozenset(getattr(sqlite3, name) for name in (
    "SQLITE_INSERT", "SQLITE_UPDATE", "SQLITE_DELETE", "SQLITE_CREATE_INDEX",
    "SQLITE_CREATE_TABLE", "SQLITE_CREATE_TRIGGER", "SQLITE_CREATE_VIEW",
    "SQLITE_DROP_INDEX", "SQLITE_DROP_TABLE", "SQLITE_DROP_TRIGGER", "SQLITE_DROP_VIEW",
    "SQLITE_ALTER_TABLE", "SQLITE_REINDEX", "SQLITE_ANALYZE", "SQLITE_CREATE_VTABLE",
    "SQLITE_DROP_VTABLE",
))
_PERSISTENT_PRAGMAS = frozenset(("user_version", "application_id", "journal_mode",
                               "page_size", "auto_vacuum", "incremental_vacuum"))


class _Cursor(sqlite3.Cursor):
    def execute(self, *args, **kwargs):
        return self.connection._run(super().execute, *args, **kwargs)

    def executemany(self, *args, **kwargs):
        return self.connection._run(super().executemany, *args, **kwargs)

    def executescript(self, *args, **kwargs):
        return self.connection._run(super().executescript, *args, **kwargs)


class Connection(sqlite3.Connection):
    """Authorize persistent writes only after durable recovery preparation."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._preparation_error = None
        self._readonly = False
        self.set_authorizer(self._authorize)

    def _authorize(self, action, first, second, database, trigger):
        persistent = database != "temp" and (
            action in _WRITE_ACTIONS
            or action == sqlite3.SQLITE_PRAGMA and second is not None
            and first.lower() in _PERSISTENT_PRAGMAS)
        if persistent:
            if self._readonly:
                self._preparation_error = sqlite3.OperationalError("attempt to write a readonly database")
                return sqlite3.SQLITE_DENY
            try:
                before_change()
            except BaseException as error:
                self._preparation_error = error
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def _run(self, method, *args, **kwargs):
        self._preparation_error = None
        try:
            return method(*args, **kwargs)
        except sqlite3.Error:
            if self._preparation_error is not None:
                error, self._preparation_error = self._preparation_error, None
                raise error
            raise

    def execute(self, *args, **kwargs):
        return self._run(super().execute, *args, **kwargs)

    def executemany(self, *args, **kwargs):
        return self._run(super().executemany, *args, **kwargs)

    def executescript(self, *args, **kwargs):
        return self._run(super().executescript, *args, **kwargs)

    def cursor(self, factory=_Cursor):
        return super().cursor(factory)


def connect(database, *, sidecar_code="database_error", **kwargs):
    # Opening a hot journal can change the database before SQL authorization.
    if os.fspath(database).startswith("file:/proc/self/fd/"):
        path = os.fspath(database).removeprefix("file:").split("?", 1)[0]
        if any(os.path.lexists(path + suffix) for suffix in ("-journal", "-wal", "-shm")):
            from cerebro.core.profiles import ProfileError
            raise ProfileError("SQLite sidecar requires investigation before opening workspace storage.", sidecar_code)
    # Cached statements bypass authorizer preparation after their first use.
    kwargs["cached_statements"] = 0
    kwargs["factory"] = Connection
    connection = sqlite3.connect(database, **kwargs)
    connection._readonly = kwargs.get("uri", False) and os.fspath(database).partition("?")[2] == "mode=ro"
    return connection
