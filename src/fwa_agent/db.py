"""The one SQLite connection layer (spec 006 FR-601, FR-602).

Every other module (store, reference_repo, config_repo) reads and writes through a `Database`.
Nothing else calls `sqlite3.connect`. The tables, checks and triggers are in `sql/schema.sql`.

Use:
    db = Database("data/runtime/fwa.db")
    rows = db.fetch_all("SELECT provider_id, specialty FROM providers WHERE specialty = ?", ("CARDIOLOGY",))
    with db.transaction() as conn:          # commit on success, roll back on error
        conn.execute("INSERT INTO ...", (...))
"""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).with_name("sql") / "schema.sql"
MEMORY = ":memory:"
BUSY_TIMEOUT_MS = 5000  # the console sidecar may hold a write lock briefly


class Database:
    """One connection shared by the API's threads, guarded by a re-entrant lock."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != MEMORY:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None: we open and close transactions ourselves in transaction().
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._lock = threading.RLock()
        self._depth = 0  # nesting level of transaction(); only the outermost one commits
        self._configure()
        self.apply_schema()

    # ---- setup

    def _configure(self) -> None:
        self._conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        self._conn.execute("PRAGMA foreign_keys = ON")
        if self.path != MEMORY:
            # WAL lets the console read while the agent writes, and the other way round.
            self._conn.execute("PRAGMA journal_mode = WAL")

    def apply_schema(self) -> None:
        """Create any missing table, index or trigger. Safe to call any number of times."""
        with self._lock:
            self._conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    # ---- transactions

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run the block in one transaction. Nested blocks join the outer one."""
        with self._lock:
            outermost = self._depth == 0
            if outermost:
                self._conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self._conn
            except BaseException:
                self._depth -= 1
                if outermost:
                    self._conn.execute("ROLLBACK")
                raise
            self._depth -= 1
            if outermost:
                self._conn.execute("COMMIT")

    # ---- reads

    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[tuple]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> tuple | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    def fetch_dicts(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        """Rows as {column: value} dicts."""
        with self._lock:
            cur = self._conn.execute(sql, params)
            names = [c[0] for c in cur.description]
            return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]

    def count(self, table: str) -> int:
        """Row count of one of our own tables."""
        row = self.fetch_one(f"SELECT COUNT(*) FROM {_name(table)}")  # safe: checked identifier
        return int(row[0]) if row else 0

    # ---- writes

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run one statement in its own transaction. Returns the number of rows changed."""
        with self.transaction() as conn:
            return conn.execute(sql, params).rowcount

    def execute_many(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        with self.transaction() as conn:
            conn.executemany(sql, rows)

    def insert_rows(self, table: str, columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> None:
        """INSERT many rows into one of our tables, columns in the given order."""
        self.execute_many(_insert_sql(table, columns), rows)

    def replace_rows(self, table: str, columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> None:
        """Delete every row of the table and insert these, in one transaction."""
        with self.transaction() as conn:
            conn.execute(f"DELETE FROM {_name(table)}")  # safe: checked identifier
            conn.executemany(_insert_sql(table, columns), rows)

    def close(self) -> None:
        with self._lock:
            self._conn.close()


_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


def _name(identifier: str) -> str:
    """Table and column names come from our own constants; refuse anything else before it reaches SQL."""
    if not _IDENTIFIER.match(identifier):
        raise ValueError(f"not a valid table or column name: {identifier!r}")
    return identifier


def _insert_sql(table: str, columns: Sequence[str]) -> str:
    names = ", ".join(_name(c) for c in columns)
    marks = ", ".join("?" for _ in columns)
    return f"INSERT INTO {_name(table)} ({names}) VALUES ({marks})"  # safe: checked identifiers
