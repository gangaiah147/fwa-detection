"""Shared test helpers for spec 001 tests (synthetic data only, Constitution Article VI).

Reads fixture CSVs into `ClaimLine` objects, points a config copy at a reference directory, loads mock
reference data into an in-memory database, and builds
synthetic `AgentResult` dicts. Every threshold stays in config/thresholds.json (Article V); helpers here
only move paths and parse files.
"""

from __future__ import annotations

import copy
import csv
import io
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

from fwa_agent import models as m
from fwa_agent.schemas import CLAIM_LINE_COLUMNS

FIXTURE_REFERENCE_REL = "tests/fixtures/reference"
FIXTURE_REFERENCE_DIR = ROOT / FIXTURE_REFERENCE_REL


def with_reference_dir(config: dict, rel_dir: str) -> dict:
    """Deep copy of config whose population.reference_dir is `rel_dir` (relative to root).

    Since spec 006 the CSVs are read only by the seed loader, from `<reference_dir>/<table>.csv`. The rule keys
    (pair_table, exclusion_list, procedure_table) name database tables and stay as in thresholds.json.
    """
    cfg = copy.deepcopy(config)
    cfg["population"]["reference_dir"] = rel_dir
    return cfg


def fixture_reference_config(config: dict) -> dict:
    """Config copy whose population.reference_dir is tests/fixtures/reference (relative to the repo root)."""
    return with_reference_dir(config, FIXTURE_REFERENCE_REL)


def reference_db(rows_by_table: dict[str, list[dict[str, Any]]] | None = None, directory: Path | None = None):
    """A `Database(":memory:")` holding mock reference data, for tests (spec 006: rules read only the DB).

    Pass `rows_by_table` ({table: [row dict, ...]}, missing columns become NULL) for a hand-built set, or
    `directory` for a folder of `<table>.csv` files loaded through reference_repo.import_csv.
    With neither, the small synthetic set in tests/fixtures/reference is loaded.
    """
    from fwa_agent import reference_repo
    from fwa_agent.db import Database
    from fwa_agent.schemas import REFERENCE_TABLES

    db = Database(":memory:")
    if rows_by_table is None:
        reference_repo.import_csv(db, directory or FIXTURE_REFERENCE_DIR)
        return db
    for table, rows in rows_by_table.items():
        columns = REFERENCE_TABLES[table]
        db.insert_rows(table, columns, [tuple(_null_if_blank(r.get(c)) for c in columns) for r in rows])
    return db


def fixture_reference_db():
    """The mock reference set in tests/fixtures/reference, loaded into a fresh in-memory Database."""
    return reference_db()


def _null_if_blank(value: Any) -> Any:
    return None if value == "" else value


def read_rows(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return [dict(r) for r in csv.DictReader(f)]


def to_claim_line(row: dict[str, Any]) -> m.ClaimLine:
    """Build a ClaimLine from a CSV row (strings) or a generator row (typed values)."""
    dos = row["dos"] if isinstance(row["dos"], date) else date.fromisoformat(str(row["dos"]))
    return m.ClaimLine(
        claim_id=str(row["claim_id"]),
        line_no=int(row["line_no"]),
        member_id=str(row["member_id"]),
        provider_id=str(row["provider_id"]),
        dos=dos,
        cpt=str(row["cpt"]),
        billed_amount=float(row["billed_amount"]),
        modifier=str(row.get("modifier") or ""),
        units=int(row.get("units") or 1),
        minutes=int(row.get("minutes") or 0),
    )


def read_claim_lines(path: Path) -> list[m.ClaimLine]:
    return [to_claim_line(r) for r in read_rows(path)]


def group_by_claim(lines: Iterable[m.ClaimLine]) -> dict[str, list[m.ClaimLine]]:
    out: dict[str, list[m.ClaimLine]] = {}
    for ln in lines:
        out.setdefault(ln.claim_id, []).append(ln)
    return out


def line_to_row(line: m.ClaimLine) -> dict[str, str]:
    return {
        "claim_id": line.claim_id, "line_no": str(line.line_no), "member_id": line.member_id,
        "provider_id": line.provider_id, "dos": line.dos.isoformat(), "cpt": line.cpt,
        "billed_amount": f"{line.billed_amount:.2f}", "modifier": line.modifier, "units": str(line.units),
        "minutes": str(line.minutes),
    }


def rows_to_csv_bytes(rows: list[dict[str, Any]], columns: Iterable[str] = CLAIM_LINE_COLUMNS) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return buf.getvalue().encode("utf-8")


def make_result(
    claim_id: str,
    risk_score: int,
    decision: m.Decision,
    category: m.Category,
    amount_at_risk: float,
    run_id: str = "RUN-TEST-0001",
    config_version: str = "0.0.0",
    population_id: str = "sha256:" + "0" * 64,
) -> m.AgentResult:
    """A synthetic AgentResult with no rule hits (enough for store and queue tests)."""
    return m.AgentResult(
        claim_id=claim_id,
        risk_score=risk_score,
        decision=decision,
        likely_category=category,
        rules_fired=[],
        rule_hits=[],
        peer_comparison=m.PeerComparison(provider_id="P-2001", specialty="INTERNAL_MEDICINE", peer_group_size=0,
                                         status=m.PeerStatus.INSUFFICIENT_PEERS),
        anomaly=m.AnomalyResult(percentile=0.0, is_outlier=False),
        score_breakdown=m.ScoreBreakdown(rule_points=0, anomaly_points=0, floor_applied=False,
                                         anomaly_suppressed=False),
        summary="Synthetic test result.",
        amount_at_risk=amount_at_risk,
        rule_versions={},
        config_version=config_version,
        population_id=population_id,
        as_of_date=date(2026, 12, 10),
        run_id=run_id,
    )


BANNED_STATUS_TOKENS = frozenset({
    "payment", "pay", "paid", "deny", "denied", "denial", "hold", "held", "approve", "approved", "approval",
    "adjust", "adjusted", "adjustment",
})


def banned_keys(obj: Any, path: str = "") -> list[str]:
    """Every dict key (recursively) with a payment-action token, e.g. `payment_status` (Article I)."""
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if set(str(k).lower().split("_")) & BANNED_STATUS_TOKENS:
                found.append(f"{path}.{k}")
            found += banned_keys(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found += banned_keys(v, f"{path}[{i}]")
    return found
