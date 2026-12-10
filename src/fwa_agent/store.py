"""SQLite store for claim lines, results, queue and decisions (data-model.md section 2; task T050b).

Parameterized SQL only (NFR-007). `claim_lines` rows are never updated or deleted (AC-002-7).
There is no payment-status column anywhere (Constitution Article I).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fwa_agent.models import ClaimLine

_SCHEMA = """
CREATE TABLE IF NOT EXISTS claim_lines (
    ingested_seq INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL, line_no INTEGER NOT NULL, member_id TEXT NOT NULL, provider_id TEXT NOT NULL,
    dos TEXT NOT NULL, cpt TEXT NOT NULL, billed_amount REAL NOT NULL, modifier TEXT NOT NULL,
    units INTEGER NOT NULL, minutes INTEGER NOT NULL, source TEXT NOT NULL,
    UNIQUE (claim_id, line_no)
);
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL, claim_id TEXT NOT NULL, risk_score INTEGER NOT NULL, decision TEXT NOT NULL,
    likely_category TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS results_claim ON results (claim_id, id);
CREATE TABLE IF NOT EXISTS queue (
    claim_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, risk_score INTEGER NOT NULL, decision TEXT NOT NULL,
    likely_category TEXT NOT NULL, amount_at_risk REAL NOT NULL, summary TEXT NOT NULL,
    rules_fired TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('OPEN', 'CLOSED')),
    opened_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL, run_id TEXT NOT NULL, investigator_id TEXT NOT NULL, decision TEXT NOT NULL,
    note TEXT NOT NULL, decided_at TEXT NOT NULL
);
"""

_LINE_COLS = "claim_id, line_no, member_id, provider_id, dos, cpt, billed_amount, modifier, units, minutes"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _row_to_line(row: sqlite3.Row | tuple) -> ClaimLine:
    return ClaimLine(row[0], row[1], row[2], row[3], date.fromisoformat(row[4]), row[5], row[6], row[7], row[8], row[9])


class Store:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.RLock()  # one connection shared by API threads
        self.init_schema()

    def init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(_SCHEMA)

    # ---- claim lines
    def count_lines(self) -> int:
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM claim_lines").fetchone()[0]

    def seed_history(self, lines: list[ClaimLine]) -> int:
        if self.count_lines():
            return 0
        self.insert_lines(lines, "HISTORY")
        return len(lines)

    def insert_lines(self, lines: list[ClaimLine], source: str) -> None:
        rows = [(ln.claim_id, ln.line_no, ln.member_id, ln.provider_id, ln.dos.isoformat(), ln.cpt,
                 ln.billed_amount, ln.modifier, ln.units, ln.minutes, source) for ln in lines]
        with self._lock, self._conn:
            self._conn.executemany(
                f"INSERT INTO claim_lines ({_LINE_COLS}, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)

    def get_line(self, claim_id: str, line_no: int) -> ClaimLine | None:
        with self._lock:
            row = self._conn.execute(
                f"SELECT {_LINE_COLS} FROM claim_lines WHERE claim_id = ? AND line_no = ?", (claim_id, line_no)).fetchone()
            return _row_to_line(row) if row else None

    def claim_lines(self, claim_id: str) -> list[ClaimLine]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {_LINE_COLS} FROM claim_lines WHERE claim_id = ? ORDER BY line_no", (claim_id,)).fetchall()
            return [_row_to_line(r) for r in rows]

    def all_lines(self) -> list[ClaimLine]:
        with self._lock:
            rows = self._conn.execute(f"SELECT {_LINE_COLS} FROM claim_lines ORDER BY ingested_seq").fetchall()
            return [_row_to_line(r) for r in rows]

    # ---- results and queue
    def save_result(self, result: dict[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO results (run_id, claim_id, risk_score, decision, likely_category, result_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (result["run_id"], result["claim_id"], result["risk_score"], result["decision"],
                 result["likely_category"], json.dumps(result), _now()))

    def latest_result(self, claim_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT result_json FROM results WHERE claim_id = ? ORDER BY id DESC LIMIT 1", (claim_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def queue_entry(self, claim_id: str) -> dict[str, Any] | None:
        with self._lock:
            cur = self._conn.execute("SELECT * FROM queue WHERE claim_id = ?", (claim_id,))
            row = cur.fetchone()
            return self._queue_dict(cur, row) if row else None

    def upsert_queue(self, result: dict[str, Any]) -> None:
        """AC-009-4: update an existing open entry with any new result (it stays open).
        AC-009-5: reopen a closed entry, or open a new one, only for HIGH or MEDIUM."""
        flagged = result["decision"] != "LOW_RISK_CLEAN"
        now = _now()
        values = (result["run_id"], result["risk_score"], result["decision"], result["likely_category"],
                  result["amount_at_risk"], result["summary"], json.dumps(result["rules_fired"]))
        with self._lock, self._conn:  # read and write in one transaction (AC-009-5)
            entry = self.queue_entry(result["claim_id"])
            if entry is None and not flagged:
                return
            if entry is not None and entry["status"] == "CLOSED" and not flagged:
                return
            if entry is None:
                self._conn.execute(
                    "INSERT INTO queue (claim_id, run_id, risk_score, decision, likely_category, amount_at_risk,"
                    " summary, rules_fired, status, opened_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)",
                    (result["claim_id"], *values, now, now))
            else:
                self._conn.execute(
                    "UPDATE queue SET run_id = ?, risk_score = ?, decision = ?, likely_category = ?, amount_at_risk = ?,"
                    " summary = ?, rules_fired = ?, status = 'OPEN', updated_at = ? WHERE claim_id = ?",
                    (*values, now, result["claim_id"]))

    def queue(self, status: str = "OPEN", limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM queue WHERE status = ? ORDER BY risk_score DESC, amount_at_risk DESC, claim_id ASC LIMIT ?",
                (status, limit))
            return [self._queue_dict(cur, r) for r in cur.fetchall()]

    def record_decision(self, claim_id: str, run_id: str, investigator_id: str, decision: str, note: str,
                        close: bool) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO decisions (claim_id, run_id, investigator_id, decision, note, decided_at)"
                " VALUES (?, ?, ?, ?, ?, ?)", (claim_id, run_id, investigator_id, decision, note, _now()))
            if close:
                self._conn.execute("UPDATE queue SET status = 'CLOSED', updated_at = ? WHERE claim_id = ?",
                                   (_now(), claim_id))

    @staticmethod
    def _queue_dict(cur: sqlite3.Cursor, row: tuple) -> dict[str, Any]:
        entry = dict(zip([c[0] for c in cur.description], row))
        entry["rules_fired"] = json.loads(entry["rules_fired"])
        return entry
