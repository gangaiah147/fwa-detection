"""Reference table loaders (spec 001 T028: FR-002, FR-R2, FR-R5, FR-R8, AC-R8-4).

Expected values are read from the fixture CSVs with the csv module, so nothing is copied into the test.
Expected to FAIL until src/fwa_agent/reference.py exists.
"""

from __future__ import annotations

import dataclasses
import shutil
from datetime import date
from pathlib import Path

import pytest
from fwa_test_support import FIXTURE_REFERENCE_REL, read_rows, with_reference_dir

ROOT = Path(__file__).resolve().parents[2]
REF_DIR = ROOT / FIXTURE_REFERENCE_REL


def opt_date(s: str) -> date | None:
    return date.fromisoformat(s) if s else None


def opt_int(s: str) -> int | None:
    return int(s) if s else None


def test_fr_002_reference_is_frozen_dataclass(fixture_reference):
    """FR-002: Reference is a frozen dataclass (module-interfaces.md, reference.py)."""
    assert dataclasses.is_dataclass(fixture_reference)
    with pytest.raises(dataclasses.FrozenInstanceError):
        fixture_reference.members = {}  # type: ignore[misc]


def test_fr_002_members_loaded_with_types(fixture_reference):
    """FR-002 / AC-002-3: every member row loads with birth_date as date, sex str, date_of_death date or None."""
    rows = read_rows(REF_DIR / "members.csv")
    assert set(fixture_reference.members) == {r["member_id"] for r in rows}
    for r in rows:
        mem = fixture_reference.members[r["member_id"]]
        assert mem.birth_date == date.fromisoformat(r["birth_date"])
        assert isinstance(mem.birth_date, date)
        assert mem.sex == r["sex"]
        assert mem.date_of_death == opt_date(r["date_of_death"])


def test_fr_002_member_blank_death_is_none(fixture_reference):
    """FR-002 / AC-R6-3 edge: a blank date_of_death (missing field) loads as None, not ''."""
    rows = read_rows(REF_DIR / "members.csv")
    alive = next(r["member_id"] for r in rows if not r["date_of_death"])
    dead = next(r["member_id"] for r in rows if r["date_of_death"])
    assert fixture_reference.members[alive].date_of_death is None
    assert isinstance(fixture_reference.members[dead].date_of_death, date)


def test_fr_002_providers_map_to_specialty(fixture_reference):
    """FR-002 / AC-002-3: providers is a map from provider_id to specialty string."""
    rows = read_rows(REF_DIR / "providers.csv")
    assert fixture_reference.providers == {r["provider_id"]: r["specialty"] for r in rows}


def test_fr_r5_exclusions_loaded(fixture_reference):
    """FR-R5: exclusions load with exclusion_date date and reinstatement_date date or None."""
    rows = read_rows(REF_DIR / "exclusions.csv")
    assert set(fixture_reference.exclusions) == {r["provider_id"] for r in rows}
    for r in rows:
        exc = fixture_reference.exclusions[r["provider_id"]]
        assert exc.exclusion_date == date.fromisoformat(r["exclusion_date"])
        assert exc.reinstatement_date == opt_date(r["reinstatement_date"])
    assert any(e.reinstatement_date is None for e in fixture_reference.exclusions.values())
    assert any(e.reinstatement_date is not None for e in fixture_reference.exclusions.values())


def test_fr_r2_pairs_keyed_by_codes_with_bool(fixture_reference):
    """FR-R2: pairs map (comprehensive, component) to a bool modifier_allowed."""
    rows = read_rows(REF_DIR / "unbundling_pairs.csv")
    expected = {(r["comprehensive_cpt"], r["component_cpt"]): r["modifier_allowed"] == "1" for r in rows}
    assert fixture_reference.pairs == expected
    assert all(isinstance(v, bool) for v in fixture_reference.pairs.values())
    assert set(fixture_reference.pairs.values()) == {True, False}  # both kinds present in the fixture


def test_fr_r8_procedures_loaded_with_optional_fields(fixture_reference):
    """FR-R8: procedure rules load with allowed_sex str or None and min/max age int or None."""
    rows = read_rows(REF_DIR / "procedure_age_sex.csv")
    assert set(fixture_reference.procedures) == {r["cpt"] for r in rows}
    for r in rows:
        rule = fixture_reference.procedures[r["cpt"]]
        assert rule.allowed_sex == (r["allowed_sex"] or None)
        assert rule.min_age == opt_int(r["min_age"])
        assert rule.max_age == opt_int(r["max_age"])
    # The fixture has at least one blank allowed_sex and one blank max_age (missing-field edge).
    assert any(p.allowed_sex is None for p in fixture_reference.procedures.values())
    assert any(p.max_age is None for p in fixture_reference.procedures.values())


def test_fr_002_load_reference_from_other_root(config, fixture_reference, tmp_path):
    """FR-002: paths in config are resolved against `root`, so a copy under tmp loads identically."""
    from fwa_agent.reference import load_reference

    shutil.copytree(REF_DIR, tmp_path / "ref")
    cfg = with_reference_dir(config, "ref")
    assert load_reference(cfg, root=tmp_path) == fixture_reference


def test_fr_002_load_reference_reads_config_keys_not_fixed_names(config, fixture_reference, tmp_path):
    """FR-002 / Article V: file names come from config keys, not from hard-coded names."""
    from fwa_test_support import REFERENCE_CONFIG_KEYS

    from fwa_agent.reference import load_reference

    cfg = with_reference_dir(config, "ref")
    (tmp_path / "ref").mkdir()
    for table, keys in REFERENCE_CONFIG_KEYS.items():
        new_name = f"renamed_{table}.csv"
        shutil.copy(REF_DIR / f"{table}.csv", tmp_path / "ref" / new_name)
        node = cfg
        for k in keys[:-1]:
            node = node[k]
        node[keys[-1]] = f"ref/{new_name}"
    assert load_reference(cfg, root=tmp_path) == fixture_reference


# ---------------------------------------------------------------------------- age_on (AC-R8-4)


@pytest.mark.parametrize(
    "birth, on, expected",
    [
        (date(2007, 3, 1), date(2025, 3, 1), 18),    # exactly on the birthday
        (date(2007, 3, 1), date(2025, 2, 28), 17),   # one day before the birthday
        (date(2007, 3, 1), date(2025, 3, 2), 18),    # one day after
        (date(2024, 9, 1), date(2025, 8, 31), 0),    # infant, day before first birthday
        (date(2024, 9, 1), date(2025, 9, 1), 1),     # first birthday
        (date(2008, 2, 29), date(2025, 2, 28), 16),  # leap-day birth, non-leap year: not yet
        (date(2008, 2, 29), date(2025, 3, 1), 17),
        (date(2008, 2, 29), date(2024, 2, 29), 16),  # leap-day birth on a leap year birthday
        (date(1980, 12, 31), date(2025, 1, 1), 44),  # year boundary
        (date(2025, 6, 1), date(2025, 6, 1), 0),     # born on the DOS
    ],
)
def test_ac_r8_4_age_on_whole_years(birth, on, expected):
    """AC-R8-4: age_on returns whole years on the given date (birthday boundaries)."""
    from fwa_agent.reference import age_on

    assert age_on(birth, on) == expected


def test_ac_r8_4_age_on_matches_generator_definition():
    """AC-R8-4: reference.age_on agrees with the generator's age definition over many dates."""
    from fwa_agent.generate import age_on as gen_age_on
    from fwa_agent.reference import age_on

    births = [date(1950, 1, 10), date(2006, 3, 1), date(2008, 2, 29), date(2024, 9, 1)]
    days = [date(2025, 1, 1) + (date(2025, 1, 2) - date(2025, 1, 1)) * i for i in range(0, 365, 7)]
    for b in births:
        for d in days:
            assert age_on(b, d) == gen_age_on(b, d), (b, d)
