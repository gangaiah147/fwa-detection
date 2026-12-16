"""Reference tables in the database (spec 006 FR-605).

- `seed_from_csv`: fill empty reference tables from `population.reference_dir` (default `data/reference/`).
  This is the only code in the agent that reads the reference CSVs.
- `import_csv`: replace the reference tables with the CSVs (used by `POST /reference/reload?source=files`).
- `load`: read the tables into the `Reference` value the rules use.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from fwa_agent.config import ROOT, get
from fwa_agent.db import Database
from fwa_agent.reference import Exclusion, Member, ProcedureRule, Reference
from fwa_agent.schemas import REFERENCE_TABLES

TABLES: tuple[str, ...] = tuple(REFERENCE_TABLES)  # members, providers, exclusions, unbundling_pairs, procedure_age_sex


# ---- CSV to database

def reference_dir(config: dict, root: Path = ROOT) -> Path:
    return Path(root) / get(config, "population.reference_dir")


def read_csv(path: Path, table: str) -> list[tuple]:
    """Rows of one reference CSV as tuples in table column order. Empty cells become None (SQL NULL)."""
    columns = REFERENCE_TABLES[table]
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != columns:
            raise ValueError(f"{path.name}: header must be {','.join(columns)}")
        return [tuple(row[c] or None for c in columns) for row in reader]


def is_seeded(db: Database) -> bool:
    return any(db.count(table) for table in TABLES)


def seed_from_csv(db: Database, config: dict, root: Path = ROOT) -> dict[str, int]:
    """Load the CSVs into empty reference tables. Returns rows per table, or {} if already seeded."""
    if is_seeded(db):
        return {}
    return import_csv(db, reference_dir(config, root))


def import_csv(db: Database, directory: Path) -> dict[str, int]:
    """Replace every reference table with `<directory>/<table>.csv`, all in one transaction."""
    data = {table: read_csv(Path(directory) / f"{table}.csv", table) for table in TABLES}
    with db.transaction():
        for table, rows in data.items():
            db.replace_rows(table, REFERENCE_TABLES[table], rows)
    return {table: len(rows) for table, rows in data.items()}


def counts(db: Database) -> dict[str, int]:
    return {table: db.count(table) for table in TABLES}


# ---- database to Reference

def load(db: Database) -> Reference:
    return Reference(
        members={r["member_id"]: Member(_date(r["birth_date"]), r["sex"], _date(r["date_of_death"]))
                 for r in _rows(db, "members")},
        providers={r["provider_id"]: r["specialty"] for r in _rows(db, "providers")},
        exclusions={r["provider_id"]: Exclusion(_date(r["exclusion_date"]), _date(r["reinstatement_date"]))
                    for r in _rows(db, "exclusions")},
        pairs={(r["comprehensive_cpt"], r["component_cpt"]): int(r["modifier_allowed"]) == 1
               for r in _rows(db, "unbundling_pairs")},
        procedures={r["cpt"]: ProcedureRule(r["allowed_sex"], _int(r["min_age"]), _int(r["max_age"]))
                    for r in _rows(db, "procedure_age_sex")},
    )


def _rows(db: Database, table: str) -> list[dict]:
    columns = ", ".join(REFERENCE_TABLES[table])
    return db.fetch_dicts(f"SELECT {columns} FROM {table}")  # safe: fixed names from schemas.py


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _int(value: int | str | None) -> int | None:
    return int(value) if value not in (None, "") else None
