"""Synthetic reference tables, CSV round trip, CLI and committed data/reference (tasks T011, T012).

Expected to FAIL until fwa_agent.generate is implemented.
"""

from __future__ import annotations

import csv
import dataclasses
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from fwa_agent import generate, schemas

ROOT = Path(__file__).resolve().parents[2]
SMALL = generate.GeneratorSettings(providers_per_specialty=6, members=200, claims_per_provider=30,
                                   planted_claims_per_scheme=3)
ID_PATTERNS = {"member_id": schemas.MEMBER_ID_PATTERN, "provider_id": schemas.PROVIDER_ID_PATTERN,
               "cpt": schemas.CPT_PATTERN, "comprehensive_cpt": schemas.CPT_PATTERN,
               "component_cpt": schemas.CPT_PATTERN}


@pytest.fixture(scope="module")
def reference() -> dict[str, list[dict]]:
    return generate.build_reference(SMALL)


def read_header(path: Path) -> list[str]:
    with open(path, encoding="utf-8", newline="") as f:
        return next(csv.reader(f))


def test_t011_settings_frozen_with_defaults():
    """T011: GeneratorSettings is a frozen dataclass with the agreed defaults."""
    s = generate.GeneratorSettings()
    assert (s.seed, s.start_date, s.end_date) == (42, date(2025, 1, 1), date(2025, 12, 31))
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.seed = 1  # type: ignore[misc]


def test_t011_reference_has_five_tables_with_columns(reference):
    """T011 / data-model 1.2: exactly the five tables; every row's keys are that table's columns."""
    assert set(reference) == set(schemas.REFERENCE_TABLES)
    for table, columns in schemas.REFERENCE_TABLES.items():
        assert reference[table], f"{table} is empty"
        for row in reference[table]:
            assert set(row) == set(columns)


def test_t011_reference_values_are_strings(reference):
    """T011: values are the strings written to CSV (blank = "")."""
    for table, rows in reference.items():
        for row in rows:
            assert all(isinstance(v, str) for v in row.values()), (table, row)


def test_t011_reference_ids_match_patterns(reference):
    """T011 / Article VI: every ID and CPT matches the synthetic patterns."""
    for rows in reference.values():
        for row in rows:
            for col, pat in ID_PATTERNS.items():
                if col in row:
                    assert pat.match(row[col]), (col, row[col])


def test_t011_providers_count_and_peer_groups(reference, config):
    """T011 / AC-004-1: providers = per_specialty x specialties; every specialty has >= min_group_size + 1."""
    counts = Counter(p["specialty"] for p in reference["providers"])
    assert len(reference["providers"]) == SMALL.providers_per_specialty * len(counts)
    assert min(counts.values()) >= config["peer"]["min_group_size"] + 1
    assert len({p["provider_id"] for p in reference["providers"]}) == len(reference["providers"])


def test_t011_members_valid(reference):
    """T011 / FR-R6, FR-R8: member count, sex values, ISO dates, death after birth, at least one deceased."""
    members = reference["members"]
    assert len(members) == SMALL.members
    assert len({m["member_id"] for m in members}) == len(members)
    for m in members:
        assert m["sex"] in schemas.SEX_VALUES
        birth = date.fromisoformat(m["birth_date"])
        if m["date_of_death"]:
            assert date.fromisoformat(m["date_of_death"]) > birth
    assert any(m["date_of_death"] for m in members)


def test_t011_exclusions_valid(reference):
    """T011 / FR-R5: at least one exclusion of a known provider; reinstatement blank or after exclusion."""
    provider_ids = {p["provider_id"] for p in reference["providers"]}
    assert reference["exclusions"]
    for e in reference["exclusions"]:
        assert e["provider_id"] in provider_ids
        excl = date.fromisoformat(e["exclusion_date"])
        assert e["reinstatement_date"] == "" or date.fromisoformat(e["reinstatement_date"]) > excl


def test_t011_unbundling_pairs_valid(reference):
    """T011 / FR-R2: at least one pair; modifier_allowed is "0" or "1"."""
    assert reference["unbundling_pairs"]
    for p in reference["unbundling_pairs"]:
        assert p["modifier_allowed"] in {"0", "1"}
        assert p["comprehensive_cpt"] != p["component_cpt"]


def test_t011_procedure_age_sex_valid(reference):
    """T011 / FR-R8: at least one row; allowed_sex F, M or blank; ages blank or digits."""
    assert reference["procedure_age_sex"]
    for p in reference["procedure_age_sex"]:
        assert p["allowed_sex"] in {"F", "M", ""}
        for k in ("min_age", "max_age"):
            assert p[k] == "" or p[k].isdigit()
        if p["min_age"] and p["max_age"]:
            assert int(p["min_age"]) <= int(p["max_age"])


def test_t011_reference_deterministic(reference):
    """T011: same settings and seed give the same reference tables."""
    assert generate.build_reference(SMALL) == reference


def test_t011_write_read_reference_round_trip(tmp_path, reference):
    """T011: write_reference writes five CSVs with headers = columns; read_reference returns build_reference output."""
    generate.write_reference(tmp_path, SMALL)
    for table, columns in schemas.REFERENCE_TABLES.items():
        assert read_header(tmp_path / f"{table}.csv") == list(columns)
    assert generate.read_reference(tmp_path) == reference


def test_t011_write_claims_files(tmp_path, config):
    """T011 / NFR-006: claims_history.csv has claim columns only; eval_labels.csv holds the labels as true/false."""
    ref_dir, out_dir = tmp_path / "ref", tmp_path / "out"
    ref_dir.mkdir()
    out_dir.mkdir()
    generate.write_reference(ref_dir, SMALL)
    generate.write_claims(ref_dir, out_dir, config, SMALL)
    assert read_header(out_dir / "claims_history.csv") == list(schemas.CLAIM_LINE_COLUMNS)
    assert read_header(out_dir / "eval_labels.csv") == list(schemas.EVAL_LABEL_COLUMNS)
    with open(out_dir / "claims_history.csv", encoding="utf-8", newline="") as f:
        claims = list(csv.DictReader(f))
    with open(out_dir / "eval_labels.csv", encoding="utf-8", newline="") as f:
        labels = list(csv.DictReader(f))
    assert claims and len(claims) == len(labels)
    assert {lab["fraud_label"] for lab in labels} == {"true", "false"}
    assert {(c["claim_id"], c["line_no"]) for c in claims} == {(lab["claim_id"], lab["line_no"]) for lab in labels}


SIZE_ARGS = ["--providers-per-specialty", str(SMALL.providers_per_specialty), "--members", str(SMALL.members)]
CLAIM_SIZE_ARGS = SIZE_ARGS + ["--claims-per-provider", str(SMALL.claims_per_provider),
                               "--planted-per-scheme", str(SMALL.planted_claims_per_scheme)]


def test_t011_cli_reference_and_claims(tmp_path):
    """T011: main(["reference", ...]) and main(["claims", ...]) return 0 and write their files."""
    ref_dir, out_dir = tmp_path / "ref", tmp_path / "gen"
    assert generate.main(["reference", "--out", str(ref_dir), "--seed", "42"] + SIZE_ARGS) == 0
    for table in schemas.REFERENCE_TABLES:
        assert (ref_dir / f"{table}.csv").exists()
    cfg = ROOT / "config" / "thresholds.json"
    assert generate.main(["claims", "--reference", str(ref_dir), "--out", str(out_dir), "--seed", "42",
                          "--config", str(cfg)] + CLAIM_SIZE_ARGS) == 0
    assert (out_dir / "claims_history.csv").exists()
    assert (out_dir / "eval_labels.csv").exists()


def test_t011_cli_claims_default_config(tmp_path, monkeypatch):
    """T011: --config is optional and defaults to config/thresholds.json."""
    monkeypatch.chdir(ROOT)
    ref_dir, out_dir = tmp_path / "ref", tmp_path / "gen"
    assert generate.main(["reference", "--out", str(ref_dir), "--seed", "42"] + SIZE_ARGS) == 0
    assert generate.main(["claims", "--reference", str(ref_dir), "--out", str(out_dir), "--seed", "42"]
                         + CLAIM_SIZE_ARGS) == 0
    assert (out_dir / "claims_history.csv").exists()


# ---------------------------------------------------------------------------- T012 committed data

DATA_REF = ROOT / "data" / "reference"


@pytest.mark.parametrize("table", list(schemas.REFERENCE_TABLES))
def test_t012_committed_reference_csv_header(table):
    """T012: data/reference/<table>.csv exists with the data-model header."""
    path = DATA_REF / f"{table}.csv"
    assert path.exists(), f"missing {path.relative_to(ROOT).as_posix()}"
    assert read_header(path) == list(schemas.REFERENCE_TABLES[table])


def test_t012_committed_reference_equals_default_build():
    """T012: committed data/reference equals build_reference(GeneratorSettings()) (reproducible from seed 42)."""
    assert generate.read_reference(DATA_REF) == generate.build_reference(generate.GeneratorSettings())


def test_t012_reference_readme_says_synthetic():
    """T012 / Article VI: data/reference/README.md exists and states the data is synthetic."""
    readme = DATA_REF / "README.md"
    assert readme.exists()
    assert "synthetic" in readme.read_text(encoding="utf-8").lower()


def test_t012_config_paths_point_to_committed_reference(config):
    """T012 / FR-R2, FR-R5, FR-R8 / spec 006: population.reference_dir holds one CSV per reference table,
    and the rule keys name tables whose CSV is there."""
    ref_dir = ROOT / config["population"]["reference_dir"]
    for table in schemas.REFERENCE_TABLES:
        assert (ref_dir / f"{table}.csv").exists(), table
    for table in (config["rules"]["R2_UNBUNDLING"]["pair_table"],
                  config["rules"]["R5_EXCLUDED_PROVIDER"]["exclusion_list"],
                  config["rules"]["R8_AGE_SEX_MISMATCH"]["procedure_table"]):
        assert table in schemas.REFERENCE_TABLES, table
        assert (ref_dir / f"{table}.csv").exists(), table
