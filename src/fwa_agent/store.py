"""Claim lines, results, queue and decisions (spec 001 data-model.md section 2; task T050b; spec 006 FR-603).

All SQL goes through the shared `Database` (db.py); the tables are defined in `sql/schema.sql`.
Parameterized SQL only (NFR-007). `claim_lines` rows are never updated or deleted (AC-002-7), and the
schema's triggers enforce that. There is no payment-status column anywhere (Constitution Article I).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fwa_agent.db import Database
from fwa_agent.models import ClaimLine
from fwa_agent.schemas import CLAIM_LINE_COLUMNS

_LINE_COLS = ", ".join(CLAIM_LINE_COLUMNS)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _row_to_line(row: tuple) -> ClaimLine:
    return ClaimLine(row[0], row[1], row[2], row[3], date.fromisoformat(row[4]), row[5], row[6], row[7], row[8], row[9])


class Store:
    def __init__(self, db: Database | Path | str) -> None:
        self.db = db if isinstance(db, Database) else Database(db)

    def init_schema(self) -> None:
        self.db.apply_schema()

    # ---- claim lines

    def count_lines(self) -> int:
        return self.db.count("claim_lines")

    def seed_history(self, lines: list[ClaimLine]) -> int:
        if self.count_lines():
            return 0
        self.insert_lines(lines, "HISTORY")
        return len(lines)

    def insert_lines(self, lines: list[ClaimLine], source: str) -> None:
        rows = [(ln.claim_id, ln.line_no, ln.member_id, ln.provider_id, ln.dos.isoformat(), ln.cpt,
                 ln.billed_amount, ln.modifier, ln.units, ln.minutes, source) for ln in lines]
        self.db.insert_rows("claim_lines", (*CLAIM_LINE_COLUMNS, "source"), rows)

    def get_line(self, claim_id: str, line_no: int) -> ClaimLine | None:
        row = self.db.fetch_one(
            f"SELECT {_LINE_COLS} FROM claim_lines WHERE claim_id = ? AND line_no = ?", (claim_id, line_no))
        return _row_to_line(row) if row else None

    def claim_lines(self, claim_id: str) -> list[ClaimLine]:
        rows = self.db.fetch_all(
            f"SELECT {_LINE_COLS} FROM claim_lines WHERE claim_id = ? ORDER BY line_no", (claim_id,))
        return [_row_to_line(r) for r in rows]

    def all_lines(self) -> list[ClaimLine]:
        return [_row_to_line(r) for r in self.db.fetch_all(f"SELECT {_LINE_COLS} FROM claim_lines ORDER BY ingested_seq")]

    # ---- results and queue

    def save_result(self, result: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO results (run_id, claim_id, risk_score, decision, likely_category, result_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (result["run_id"], result["claim_id"], result["risk_score"], result["decision"],
             result["likely_category"], json.dumps(result), _now()))

    def latest_result(self, claim_id: str) -> dict[str, Any] | None:
        row = self.db.fetch_one(
            "SELECT result_json FROM results WHERE claim_id = ? ORDER BY id DESC LIMIT 1", (claim_id,))
        return json.loads(row[0]) if row else None

    def queue_entry(self, claim_id: str) -> dict[str, Any] | None:
        rows = self.db.fetch_dicts("SELECT * FROM queue WHERE claim_id = ?", (claim_id,))
        return _queue_entry(rows[0]) if rows else None

    def upsert_queue(self, result: dict[str, Any]) -> None:
        """AC-009-4: update an existing open entry with any new result (it stays open).
        AC-009-5: reopen a closed entry, or open a new one, only for HIGH or MEDIUM."""
        flagged = result["decision"] != "LOW_RISK_CLEAN"
        now = _now()
        values = (result["run_id"], result["risk_score"], result["decision"], result["likely_category"],
                  result["amount_at_risk"], result["summary"], json.dumps(result["rules_fired"]))
        with self.db.transaction() as conn:  # read and write in one transaction (AC-009-5)
            entry = self.queue_entry(result["claim_id"])
            if not flagged and (entry is None or entry["status"] == "CLOSED"):
                return
            if entry is None:
                conn.execute(
                    "INSERT INTO queue (claim_id, run_id, risk_score, decision, likely_category, amount_at_risk,"
                    " summary, rules_fired, status, opened_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)",
                    (result["claim_id"], *values, now, now))
            else:
                conn.execute(
                    "UPDATE queue SET run_id = ?, risk_score = ?, decision = ?, likely_category = ?, amount_at_risk = ?,"
                    " summary = ?, rules_fired = ?, status = 'OPEN', updated_at = ? WHERE claim_id = ?",
                    (*values, now, result["claim_id"]))

    def queue(self, status: str = "OPEN", limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.fetch_dicts(
            "SELECT * FROM queue WHERE status = ? ORDER BY risk_score DESC, amount_at_risk DESC, claim_id ASC LIMIT ?",
            (status, limit))
        return [_queue_entry(r) for r in rows]

    def record_decision(self, claim_id: str, run_id: str, investigator_id: str, decision: str, note: str,
                        close: bool) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO decisions (claim_id, run_id, investigator_id, decision, note, decided_at)"
                " VALUES (?, ?, ?, ?, ?, ?)", (claim_id, run_id, investigator_id, decision, note, _now()))
            if close:
                conn.execute("UPDATE queue SET status = 'CLOSED', updated_at = ? WHERE claim_id = ?",
                             (_now(), claim_id))


def _queue_entry(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "rules_fired": json.loads(row["rules_fired"])}
