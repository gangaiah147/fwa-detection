"""Synthetic reference tables (data-model.md 1.2; task T028)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fwa_agent.config import ROOT, get
from fwa_agent.schemas import REFERENCE_TABLES


@dataclass(frozen=True)
class Member:
    birth_date: date
    sex: str
    date_of_death: date | None


@dataclass(frozen=True)
class Exclusion:
    exclusion_date: date
    reinstatement_date: date | None


@dataclass(frozen=True)
class ProcedureRule:
    allowed_sex: str | None
    min_age: int | None
    max_age: int | None


@dataclass(frozen=True)
class Reference:
    members: dict[str, Member]
    providers: dict[str, str]
    exclusions: dict[str, Exclusion]
    pairs: dict[tuple[str, str], bool]
    procedures: dict[str, ProcedureRule]


def age_on(birth: date, on: date) -> int:
    """Age in whole years on a date (AC-R8-4)."""
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def _read(path: Path, table: str) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != REFERENCE_TABLES[table]:
            raise ValueError(f"{path.name}: header must be {','.join(REFERENCE_TABLES[table])}")
        return list(reader)


def _date(value: str) -> date | None:
    return date.fromisoformat(value) if value else None


def _int(value: str) -> int | None:
    return int(value) if value else None


def load_reference(config: dict, root: Path = ROOT) -> Reference:
    root = Path(root)
    members = {
        r["member_id"]: Member(date.fromisoformat(r["birth_date"]), r["sex"], _date(r["date_of_death"]))
        for r in _read(root / get(config, "population.members"), "members")
    }
    providers = {r["provider_id"]: r["specialty"]
                 for r in _read(root / get(config, "population.providers"), "providers")}
    exclusions = {
        r["provider_id"]: Exclusion(date.fromisoformat(r["exclusion_date"]), _date(r["reinstatement_date"]))
        for r in _read(root / get(config, "rules.R5_EXCLUDED_PROVIDER.exclusion_list"), "exclusions")
    }
    pairs = {(r["comprehensive_cpt"], r["component_cpt"]): r["modifier_allowed"] == "1"
             for r in _read(root / get(config, "rules.R2_UNBUNDLING.pair_table"), "unbundling_pairs")}
    procedures = {
        r["cpt"]: ProcedureRule(r["allowed_sex"] or None, _int(r["min_age"]), _int(r["max_age"]))
        for r in _read(root / get(config, "rules.R8_AGE_SEX_MISMATCH.procedure_table"), "procedure_age_sex")
    }
    return Reference(members, providers, exclusions, pairs, procedures)
