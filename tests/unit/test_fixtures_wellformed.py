"""Committed synthetic fixtures are well formed and sit on the boundaries the spec names (task T013).

These checks are independent of src/ logic except the column and ID constants in fwa_agent.schemas (T010).
Thresholds are read from config/thresholds.json.
"""

from __future__ import annotations

import csv
import json
import statistics
from datetime import date, timedelta
from pathlib import Path

import pytest

from fwa_agent import schemas

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures"
REF = FIX / "reference"

CLAIM_FILES = [
    "claims_r1_exact_hit.csv", "claims_r1_exact_near_miss.csv",
    "claims_r1_altered_hit.csv", "claims_r1_altered_near_miss.csv",
    "claims_r2_hit.csv", "claims_r2_near_miss.csv",
    "claims_r4_hit.csv", "claims_r4_near_miss.csv",
    "claims_r5_hit.csv", "claims_r5_near_miss.csv",
    "claims_r6_hit.csv", "claims_r6_near_miss.csv",
    "claims_r8_hit.csv", "claims_r8_near_miss.csv",
    "claims_r3_r7_hit.csv", "claims_p1_hit.csv",
]


def read_csv(path: Path) -> tuple[list[str], list[dict]]:
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def rows(name: str) -> list[dict]:
    return read_csv(FIX / name)[1]


def ref(table: str) -> list[dict]:
    return read_csv(REF / f"{table}.csv")[1]


def d(s: str) -> date:
    return date.fromisoformat(s)


def age_on(birth: date, on: date) -> int:
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def loo_z(values: dict, key) -> float | None:
    others = [v for k, v in values.items() if k != key]
    sd = statistics.pstdev(others)
    return None if sd == 0 else (values[key] - statistics.fmean(others)) / sd


def key(r: dict, fields: list[str]) -> tuple:
    return tuple(r[f] for f in fields)


def later_matches(lines: list[dict], fields: list[str]) -> list[tuple[dict, dict]]:
    """(original, later) pairs from different claims that are equal on fields, in file order."""
    out = []
    for i, later in enumerate(lines):
        for orig in lines[:i]:
            if orig["claim_id"] != later["claim_id"] and key(orig, fields) == key(later, fields):
                out.append((orig, later))
    return out


@pytest.fixture(scope="module")
def members() -> dict[str, dict]:
    return {m["member_id"]: m for m in ref("members")}


@pytest.fixture(scope="module")
def providers() -> dict[str, str]:
    return {p["provider_id"]: p["specialty"] for p in ref("providers")}


# ---------------------------------------------------------------------------- drift and structure

def test_t013_fixtures_match_builder_output(config):
    """T013: committed fixtures equal build_fixtures.build_all(config); rerun the script after a config change."""
    import build_fixtures

    for rel, content in build_fixtures.build_all(config).items():
        path = FIX / rel
        assert path.exists(), f"missing fixture {rel}"
        with open(path, encoding="utf-8", newline="") as f:
            assert f.read() == content, f"{rel} is stale: run python tests/fixtures/build_fixtures.py"


@pytest.mark.parametrize("table", list(schemas.REFERENCE_TABLES))
def test_t013_reference_header(table):
    """T013 / data-model 1.2: each reference fixture has exactly the data-model columns."""
    header, data = read_csv(REF / f"{table}.csv")
    assert tuple(header) == schemas.REFERENCE_TABLES[table]
    assert data, f"{table} fixture is empty"


def test_t013_reference_values_wellformed(members, providers):
    """T013 / data-model 1.2: reference fixture IDs and enumerations are valid and synthetic."""
    assert all(schemas.MEMBER_ID_PATTERN.match(m) for m in members)
    assert all(schemas.PROVIDER_ID_PATTERN.match(p) for p in providers)
    for m in members.values():
        assert m["sex"] in schemas.SEX_VALUES
        if m["date_of_death"]:
            assert d(m["date_of_death"]) > d(m["birth_date"])
    assert any(m["date_of_death"] for m in members.values()), "need a deceased member for R6"
    for e in ref("exclusions"):
        assert e["provider_id"] in providers
        if e["reinstatement_date"]:
            assert d(e["reinstatement_date"]) > d(e["exclusion_date"])
    for p in ref("unbundling_pairs"):
        assert schemas.CPT_PATTERN.match(p["comprehensive_cpt"]) and schemas.CPT_PATTERN.match(p["component_cpt"])
        assert p["modifier_allowed"] in {"0", "1"}
    for p in ref("procedure_age_sex"):
        assert schemas.CPT_PATTERN.match(p["cpt"])
        assert p["allowed_sex"] in {"F", "M", ""}
        assert all(v == "" or v.isdigit() for v in (p["min_age"], p["max_age"]))


@pytest.mark.parametrize("name", CLAIM_FILES)
def test_t013_claim_fixture_wellformed(name, members, providers):
    """T013 / AC-002-1 to AC-002-4, AC-002-6: header, ID patterns, known references, DOS in 2025, unique keys."""
    header, data = read_csv(FIX / name)
    assert tuple(header) == schemas.CLAIM_LINE_COLUMNS
    assert data
    seen = set()
    claim_parties: dict[str, tuple[str, str]] = {}
    for r in data:
        assert schemas.CLAIM_ID_PATTERN.match(r["claim_id"])
        assert schemas.MEMBER_ID_PATTERN.match(r["member_id"]) and r["member_id"] in members
        assert schemas.PROVIDER_ID_PATTERN.match(r["provider_id"]) and r["provider_id"] in providers
        assert schemas.CPT_PATTERN.match(r["cpt"]) and schemas.MODIFIER_PATTERN.match(r["modifier"])
        assert d(r["dos"]).year == 2025
        assert float(r["billed_amount"]) >= 0 and int(r["units"]) >= 1 and int(r["minutes"]) >= 0
        k = (r["claim_id"], r["line_no"])
        assert k not in seen
        seen.add(k)
        parties = (r["member_id"], r["provider_id"])
        assert claim_parties.setdefault(r["claim_id"], parties) == parties


# ---------------------------------------------------------------------------- R1

def test_ac_r1_1_exact_hit_fixture_repeats_line(config):
    """AC-R1-1: the hit file has a later line equal to an earlier one on every exact match field."""
    fields = config["rules"]["R1_DUPLICATE_EXACT"]["match_fields"]
    assert later_matches(rows("claims_r1_exact_hit.csv"), fields)


def test_ac_r1_4_exact_near_miss_differs_only_by_dos(config):
    """AC-R1-4: the near-miss pair matches on member, provider, CPT but DOS is one day apart; no R1 key match."""
    data = rows("claims_r1_exact_near_miss.csv")
    assert not later_matches(data, config["rules"]["R1_DUPLICATE_ALTERED"]["match_fields"])
    pairs = later_matches(data, ["member_id", "provider_id", "cpt"])
    assert any(d(b["dos"]) - d(a["dos"]) == timedelta(days=1) for a, b in pairs)


def test_ac_r1_2_altered_hit_fixture(config):
    """AC-R1-2, AC-R1-3: altered hit lines match on match_fields, differ on a changed field, and are not exact."""
    alt = config["rules"]["R1_DUPLICATE_ALTERED"]
    exact = config["rules"]["R1_DUPLICATE_EXACT"]["match_fields"]
    pairs = later_matches(rows("claims_r1_altered_hit.csv"), alt["match_fields"])
    assert pairs
    for a, b in pairs:
        assert any(a[f] != b[f] for f in alt["changed_fields"])
        assert key(a, exact) != key(b, exact)


def test_ac_r1_4_altered_near_miss_differs_by_dos(config):
    """AC-R1-4: altered near miss shares member, provider and CPT on DOS one day apart."""
    data = rows("claims_r1_altered_near_miss.csv")
    assert not later_matches(data, config["rules"]["R1_DUPLICATE_ALTERED"]["match_fields"])
    pairs = later_matches(data, ["member_id", "provider_id", "cpt"])
    assert any(d(b["dos"]) - d(a["dos"]) == timedelta(days=1) for a, b in pairs)


# ---------------------------------------------------------------------------- R2

def _pair_map() -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    for p in ref("unbundling_pairs"):
        out.setdefault(p["component_cpt"], []).append((p["comprehensive_cpt"], p["modifier_allowed"]))
    return out


def _r2_firing(data: list[dict], bypass: list[str]) -> list[dict]:
    pairs = _pair_map()
    day_cpts: dict[tuple, set[str]] = {}
    for r in data:
        day_cpts.setdefault((r["member_id"], r["provider_id"], r["dos"]), set()).add(r["cpt"])
    out = []
    for r in data:
        for comp, allowed in pairs.get(r["cpt"], []):
            same_day = comp in day_cpts[(r["member_id"], r["provider_id"], r["dos"])]
            if same_day and not (allowed == "1" and r["modifier"] in bypass):
                out.append(r)
    return out


def test_ac_r2_1_hit_fixture_has_same_day_pair(config):
    """AC-R2-1: every component line in the hit file has its comprehensive code on the same member/provider/DOS."""
    bypass = config["rules"]["R2_UNBUNDLING"]["bypass_modifiers"]
    data = rows("claims_r2_hit.csv")
    components = [r for r in data if r["cpt"] in _pair_map()]
    assert components
    assert _r2_firing(data, bypass) == components
    assert all(r["modifier"] not in bypass for r in components)


def test_ac_r2_2_r2_3_near_miss_fixture(config):
    """AC-R2-2, AC-R2-3: near misses are a different DOS, a different provider, or a bypass modifier on an allowed pair."""
    bypass = config["rules"]["R2_UNBUNDLING"]["bypass_modifiers"]
    data = rows("claims_r2_near_miss.csv")
    assert _r2_firing(data, bypass) == []
    pairs = _pair_map()
    allowed_bypass = [r for r in data if r["modifier"] in bypass
                      and any(a == "1" for _, a in pairs.get(r["cpt"], []))]
    assert allowed_bypass, "near-miss file needs a bypass modifier on a modifier-allowed pair"
    variants = set()
    for part in (r for r in data if r["cpt"] in pairs):
        for full in (r for r in data if r["cpt"] in {c for c, _ in pairs[part["cpt"]]}):
            if full["member_id"] != part["member_id"]:
                continue
            if full["provider_id"] == part["provider_id"] and full["dos"] != part["dos"]:
                variants.add("different_dos")
            if full["provider_id"] != part["provider_id"] and full["dos"] == part["dos"]:
                variants.add("different_provider")
    assert variants == {"different_dos", "different_provider"}


# ---------------------------------------------------------------------------- R4

def _day_totals(data: list[dict]) -> dict[tuple, int]:
    totals: dict[tuple, int] = {}
    for r in data:
        k = (r["provider_id"], r["dos"])
        totals[k] = totals.get(k, 0) + int(r["minutes"] or 0)
    return totals


def test_ac_r4_1_hit_fixture_just_above_max(config):
    """AC-R4-1: the hit file has one provider-day at max_minutes_per_day + 1."""
    limit = config["rules"]["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"]
    assert max(_day_totals(rows("claims_r4_hit.csv")).values()) == limit + 1


def test_ac_r4_2_near_miss_fixture_exactly_at_max(config):
    """AC-R4-2, AC-R4-3: the near-miss provider-day totals exactly max_minutes_per_day and includes a 0-minute line."""
    limit = config["rules"]["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"]
    data = rows("claims_r4_near_miss.csv")
    assert max(_day_totals(data).values()) == limit
    assert any(int(r["minutes"]) == 0 for r in data)


# ---------------------------------------------------------------------------- R5

def _excluded(r: dict) -> bool:
    for e in ref("exclusions"):
        started = e["provider_id"] == r["provider_id"] and d(r["dos"]) >= d(e["exclusion_date"])
        if started and (not e["reinstatement_date"] or d(r["dos"]) < d(e["reinstatement_date"])):
            return True
    return False


def test_ac_r5_1_hit_fixture_on_or_after_exclusion():
    """AC-R5-1: every hit line is on or after exclusion and before reinstatement; one is on the exclusion date."""
    data = rows("claims_r5_hit.csv")
    assert all(_excluded(r) for r in data)
    excl = {e["provider_id"]: e["exclusion_date"] for e in ref("exclusions")}
    assert any(r["dos"] == excl[r["provider_id"]] for r in data)


def test_ac_r5_2_near_miss_one_day_before_exclusion():
    """AC-R5-2, AC-R5-3: no near-miss line is excluded; one is the day before exclusion, one on reinstatement."""
    data = rows("claims_r5_near_miss.csv")
    assert not any(_excluded(r) for r in data)
    excl = {e["provider_id"]: e for e in ref("exclusions")}
    assert any(r["provider_id"] in excl and d(r["dos"]) == d(excl[r["provider_id"]]["exclusion_date"]) - timedelta(1)
               for r in data)
    assert any(r["provider_id"] in excl and r["dos"] == excl[r["provider_id"]]["reinstatement_date"] for r in data)


# ---------------------------------------------------------------------------- R6

def test_ac_r6_1_hit_fixture_after_grace(config, members):
    """AC-R6-1: every hit line is more than grace_days after the member's date of death."""
    grace = config["rules"]["R6_SERVICE_AFTER_DEATH"]["grace_days"]
    data = rows("claims_r6_hit.csv")
    for r in data:
        death = members[r["member_id"]]["date_of_death"]
        assert death and d(r["dos"]) > d(death) + timedelta(days=grace)
    assert any(d(r["dos"]) == d(members[r["member_id"]]["date_of_death"]) + timedelta(days=grace + 1) for r in data)


def test_ac_r6_2_near_miss_on_date_of_death(config, members):
    """AC-R6-2, AC-R6-3: no near-miss line is past grace; one is on the date of death; one member has no death date."""
    grace = config["rules"]["R6_SERVICE_AFTER_DEATH"]["grace_days"]
    data = rows("claims_r6_near_miss.csv")
    for r in data:
        death = members[r["member_id"]]["date_of_death"]
        assert not death or d(r["dos"]) <= d(death) + timedelta(days=grace)
    assert any(r["dos"] == members[r["member_id"]]["date_of_death"] for r in data)
    assert any(not members[r["member_id"]]["date_of_death"] for r in data)


# ---------------------------------------------------------------------------- R8

def _r8_violation(r: dict, members: dict) -> str | None:
    table = {p["cpt"]: p for p in ref("procedure_age_sex")}
    p = table.get(r["cpt"])
    if p is None:
        return None
    m = members[r["member_id"]]
    if p["allowed_sex"] and m["sex"] != p["allowed_sex"]:
        return "sex"
    age = age_on(d(m["birth_date"]), d(r["dos"]))
    if (p["min_age"] and age < int(p["min_age"])) or (p["max_age"] and age > int(p["max_age"])):
        return "age"
    return None


def test_ac_r8_1_r8_2_hit_fixture(members):
    """AC-R8-1, AC-R8-2: every hit line violates the table; both sex and age violations are present."""
    kinds = [_r8_violation(r, members) for r in rows("claims_r8_hit.csv")]
    assert None not in kinds
    assert {"sex", "age"} <= set(kinds)


def test_ac_r8_near_miss_fixture_on_age_boundary(members):
    """AC-R8-2, AC-R8-3, AC-R8-4: no near-miss line violates; ages exactly at min and max and a CPT not in the table."""
    table = {p["cpt"]: p for p in ref("procedure_age_sex")}
    data = rows("claims_r8_near_miss.csv")
    assert all(_r8_violation(r, members) is None for r in data)
    ages = [(table[r["cpt"]], age_on(d(members[r["member_id"]]["birth_date"]), d(r["dos"])))
            for r in data if r["cpt"] in table]
    assert any(p["max_age"] and a == int(p["max_age"]) for p, a in ages)
    assert any(p["min_age"] and a == int(p["min_age"]) for p, a in ages)
    assert any(r["cpt"] not in table for r in data)


# ---------------------------------------------------------------------------- R3 / R7 / P1 populations

def test_ac_r3_1_r7_1_peer_fixture_has_one_outlier(config, providers):
    """AC-R3-1, AC-R7-1, AC-004-1: >= min_group_size peers with enough volume; exactly one provider over both z thresholds."""
    r3 = config["rules"]["R3_EM_UPCODING"]
    r7 = config["rules"]["R7_MODIFIER_OVERUSE"]
    data = rows("claims_r3_r7_hit.csv")
    by_p: dict[str, list[dict]] = {}
    for r in data:
        by_p.setdefault(r["provider_id"], []).append(r)
    assert len({providers[p] for p in by_p}) == 1
    assert len(by_p) >= config["peer"]["min_group_size"] + 1
    for ls in by_p.values():
        assert sum(r["cpt"] in r3["em_codes"] for r in ls) >= r3["min_em_lines"]
        assert len(ls) >= r7["min_lines"]
    share = {p: sum(r["cpt"] in r3["high_level_codes"] for r in ls) / sum(r["cpt"] in r3["em_codes"] for r in ls)
             for p, ls in by_p.items()}
    over_r3 = [p for p in by_p if (loo_z(share, p) or 0) >= r3["z_threshold"]]
    assert len(over_r3) == 1
    over_r7 = set()
    for m in r7["modifiers"]:
        rate = {p: sum(r["modifier"] == m for r in ls) / len(ls) for p, ls in by_p.items()}
        over_r7 |= {p for p in by_p if (loo_z(rate, p) or 0) >= r7["z_threshold"]}
    assert over_r7 == set(over_r3), "the same provider should be the R3 and R7 outlier"
    outlier_lines = by_p[over_r3[0]]
    assert any(r["cpt"] not in r3["high_level_codes"] and r["modifier"] == "" for r in outlier_lines), \
        "need an outlier claim with no high-level code and no modifier (AC-R3-4)"


def _visits(dates: list[date], window: int) -> int:
    ds = sorted(set(dates))
    return max(sum(1 for x in ds if dd - timedelta(days=window - 1) <= x <= dd) for dd in ds)


def test_ac_p1_1_units_outlier_line(config, providers):
    """AC-P1-1: one line's units z vs other same-specialty, same-CPT lines >= units_z_threshold; peer group >= min_lines."""
    p1 = config["rules"]["P1_EXCESS_UNITS"]
    data = rows("claims_p1_hit.csv")
    top = max(data, key=lambda r: int(r["units"]))
    peers = [int(r["units"]) for r in data if r is not top and r["cpt"] == top["cpt"]
             and providers[r["provider_id"]] == providers[top["provider_id"]]]
    assert len(peers) >= p1["min_lines"]
    z = (int(top["units"]) - statistics.fmean(peers)) / statistics.pstdev(peers)
    assert z >= p1["units_z_threshold"]


def test_ac_p1_2_frequency_outlier_pair(config):
    """AC-P1-2: one member-provider pair's visits in frequency_window_days has z >= frequency_z_threshold vs peers."""
    p1 = config["rules"]["P1_EXCESS_UNITS"]
    window = p1["frequency_window_days"]
    pairs: dict[tuple, list[date]] = {}
    for r in rows("claims_p1_hit.csv"):
        pairs.setdefault((r["member_id"], r["provider_id"]), []).append(d(r["dos"]))
    visits = {k: _visits(v, window) for k, v in pairs.items()}
    top = max(visits, key=visits.get)
    peer = [v for k, v in visits.items() if k[1] != top[1]]
    z = (visits[top] - statistics.fmean(peer)) / statistics.pstdev(peer)
    assert z >= p1["frequency_z_threshold"]


# ---------------------------------------------------------------------------- invalid lines

@pytest.fixture(scope="module")
def invalid():
    header, data = read_csv(FIX / "invalid_lines.csv")
    with open(FIX / "invalid_lines.expected.json", encoding="utf-8") as f:
        expected = json.load(f)
    return header, data, expected


def test_t013_invalid_lines_expected_json_shape(invalid, contracts_dir):
    """T013 / AC-002-1 to AC-002-6: every reason code is a contract rejection reason and every key exists in the file."""
    header, data, expected = invalid
    assert tuple(header) == schemas.CLAIM_LINE_COLUMNS
    assert expected["as_of_date"] == "2026-12-10"
    with open(contracts_dir / "agent-result.schema.json", encoding="utf-8") as f:
        import re
        pattern = json.load(f)["properties"]["rejected_lines"]["items"]["properties"]["reason"]["pattern"]
    keys = {f"{r['claim_id']}:{r['line_no']}" for r in data}
    for k, reason in expected["rejections"].items():
        assert k in keys
        assert re.match(pattern, reason), reason
    assert set(expected["valid"]) <= keys


def test_t013_invalid_lines_cover_every_reason(invalid):
    """T013: the invalid file covers MISSING_FIELD, INVALID_VALUE, FUTURE_DOS, UNKNOWN_REFERENCE, DUPLICATE_LINE_KEY, INCONSISTENT_CLAIM."""
    reasons = set(invalid[2]["rejections"].values())
    for prefix in ("MISSING_FIELD:", "INVALID_VALUE:billed_amount", "FUTURE_DOS", "UNKNOWN_REFERENCE:member_id",
                   "UNKNOWN_REFERENCE:provider_id", "DUPLICATE_LINE_KEY", "INCONSISTENT_CLAIM:member_id",
                   "INCONSISTENT_CLAIM:provider_id"):
        assert any(r.startswith(prefix) for r in reasons), prefix


def test_t013_invalid_lines_reasons_are_true(invalid, members, providers):
    """AC-002-1 to AC-002-4: each expected reason holds for its line (checked independently of the validator)."""
    _, data, expected = invalid
    as_of = d(expected["as_of_date"])
    occurrences: dict[str, list[dict]] = {}
    for r in data:
        occurrences.setdefault(f"{r['claim_id']}:{r['line_no']}", []).append(r)
    for k, reason in expected["rejections"].items():
        r = occurrences[k][-1]
        if reason.startswith("MISSING_FIELD:"):
            assert r[reason.split(":")[1]] == ""
        elif reason == "INVALID_VALUE:billed_amount":
            assert float(r["billed_amount"]) < 0
        elif reason == "FUTURE_DOS":
            assert d(r["dos"]) > as_of
        elif reason == "UNKNOWN_REFERENCE:member_id":
            assert r["member_id"] not in members
        elif reason == "UNKNOWN_REFERENCE:provider_id":
            assert r["provider_id"] not in providers
        elif reason == "DUPLICATE_LINE_KEY":
            assert len(occurrences[k]) >= 2
        elif reason.startswith("INCONSISTENT_CLAIM:"):
            field = reason.split(":")[1]
            claim_valid = [x for x in data if x["claim_id"] == r["claim_id"]
                           and f"{x['claim_id']}:{x['line_no']}" in expected["valid"]]
            first = min(claim_valid, key=lambda x: int(x["line_no"]))
            assert r[field] != first[field]
    for k in expected["valid"]:
        r = occurrences[k][0]
        assert all(r[c] != "" for c in schemas.CLAIM_LINE_REQUIRED)
        assert d(r["dos"]) <= as_of and float(r["billed_amount"]) >= 0


def test_ac_002_2_future_dos_edge_exactly_as_of_is_valid(invalid):
    """AC-002-2: a line with DOS exactly on as_of_date is valid; one day later is FUTURE_DOS."""
    _, data, expected = invalid
    as_of = expected["as_of_date"]
    on_day = [f"{r['claim_id']}:{r['line_no']}" for r in data if r["dos"] == as_of]
    assert on_day and all(k in expected["valid"] for k in on_day)
    next_day = (d(as_of) + timedelta(days=1)).isoformat()
    assert any(r["dos"] == next_day and expected["rejections"].get(f"{r['claim_id']}:{r['line_no']}") == "FUTURE_DOS"
               for r in data)


# ---------------------------------------------------------------------------- oversize

def test_ac_001_2_oversize_file_exceeds_max_file_mb(tmp_path, config):
    """AC-001-2: make_oversize_file writes a well-formed CSV larger than intake.max_file_mb."""
    import oversize

    path = oversize.make_oversize_file(tmp_path / "big.csv", config)
    assert path.stat().st_size > config["intake"]["max_file_mb"] * 1024 * 1024
    with open(path, encoding="utf-8", newline="") as f:
        assert f.readline().rstrip("\n").split(",") == list(schemas.CLAIM_LINE_COLUMNS)


def test_ac_001_2_too_many_lines_file(tmp_path, config):
    """AC-001-2: make_too_many_lines_file writes intake.max_lines + 1 data lines and stays under the size limit."""
    import oversize

    path = oversize.make_too_many_lines_file(tmp_path / "long.csv", config)
    with open(path, encoding="utf-8", newline="") as f:
        n = sum(1 for _ in f) - 1
    assert n == config["intake"]["max_lines"] + 1
    assert path.stat().st_size <= config["intake"]["max_file_mb"] * 1024 * 1024
