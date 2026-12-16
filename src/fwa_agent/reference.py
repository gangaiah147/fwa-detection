"""In-memory reference data the rules read (spec 001 data-model.md 1.2; task T028; spec 006).

The values come from the database only (`reference_repo.load`). The CSVs in `data/reference/` are read
once, by `reference_repo.seed_from_csv`, to fill an empty database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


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
    providers: dict[str, str]                 # provider_id -> specialty
    exclusions: dict[str, Exclusion]          # provider_id -> exclusion
    pairs: dict[tuple[str, str], bool]        # (comprehensive_cpt, component_cpt) -> modifier allowed
    procedures: dict[str, ProcedureRule]      # cpt -> age and sex limits


def age_on(birth: date, on: date) -> int:
    """Age in whole years on a date (AC-R8-4)."""
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))
