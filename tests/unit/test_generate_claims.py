"""Synthetic claim generator with planted schemes and ground truth (task T011; NFR-006, QG-001, AC-002-4, AC-002-6).

Ground-truth checks are written independently of the generator and read every threshold from config.
Expected to FAIL until fwa_agent.generate is implemented.
"""

from __future__ import annotations

import dataclasses
import statistics
from collections import defaultdict
from datetime import date, timedelta

import pytest

from fwa_agent import generate, schemas

SMALL = generate.GeneratorSettings(providers_per_specialty=6, members=200, claims_per_provider=30,
                                   planted_claims_per_scheme=3)


# ---------------------------------------------------------------------------- module data (generated once)

@pytest.fixture(scope="module")
def gen(config):
    reference = generate.build_reference(SMALL)
    lines, labels = generate.generate_claims(reference, config, SMALL)
    return reference, lines, labels


@pytest.fixture(scope="module")
def reference(gen):
    return gen[0]


@pytest.fixture(scope="module")
def lines(gen):
    return gen[1]


@pytest.fixture(scope="module")
def labels(gen):
    return gen[2]


@pytest.fixture(scope="module")
def scheme_of(labels) -> dict[tuple[str, int], str]:
    return {(lab["claim_id"], lab["line_no"]): lab["scheme"] for lab in labels}


def lkey(line: dict) -> tuple[str, int]:
    return (line["claim_id"], line["line_no"])


def planted(lines, scheme_of, rule_id):
    return [ln for ln in lines if scheme_of.get(lkey(ln)) == rule_id]


def clean(lines, scheme_of):
    return [ln for ln in lines if scheme_of.get(lkey(ln)) == ""]


def d(s: str) -> date:
    return date.fromisoformat(s)


def specialty_of(reference) -> dict[str, str]:
    return {p["provider_id"]: p["specialty"] for p in reference["providers"]}


def members_of(reference) -> dict[str, dict]:
    return {m["member_id"]: m for m in reference["members"]}


def loo_z(values: dict, key) -> float | None:
    """Leave-one-out z with population std (ddof=0)."""
    others = [v for k, v in values.items() if k != key]
    if not others:
        return None
    sd = statistics.pstdev(others)
    return None if sd == 0 else (values[key] - statistics.fmean(others)) / sd


# ---------------------------------------------------------------------------- shape and types

def test_t011_claim_line_keys_exact(lines):
    """T011 / data-model 1.1: every claim line has exactly CLAIM_LINE_COLUMNS."""
    assert lines
    for ln in lines:
        assert set(ln) == set(schemas.CLAIM_LINE_COLUMNS)


def test_nfr_006_no_eval_fields_in_claim_lines(lines):
    """NFR-006: fraud_label and scheme never appear on a claim line."""
    for ln in lines:
        assert not set(schemas.EVAL_ONLY_COLUMNS) & set(ln)


def test_t011_claim_line_types(lines):
    """T011: str IDs and dates, int line_no/units/minutes, float billed_amount with <= 2 decimals."""
    for ln in lines:
        for k in ("claim_id", "member_id", "provider_id", "dos", "cpt", "modifier"):
            assert isinstance(ln[k], str), (k, ln)
        for k in ("line_no", "units", "minutes"):
            assert isinstance(ln[k], int) and not isinstance(ln[k], bool), (k, ln)
        assert isinstance(ln["billed_amount"], float)
        assert ln["billed_amount"] >= 0
        assert round(ln["billed_amount"], 2) == ln["billed_amount"]
        assert ln["units"] >= 1 and ln["minutes"] >= 0 and ln["line_no"] >= 1


def test_t011_claim_line_patterns_and_references(lines, reference):
    """T011 / AC-002-3: IDs match synthetic patterns; member and provider exist in reference."""
    member_ids = {m["member_id"] for m in reference["members"]}
    provider_ids = {p["provider_id"] for p in reference["providers"]}
    for ln in lines:
        assert schemas.CLAIM_ID_PATTERN.match(ln["claim_id"])
        assert schemas.MEMBER_ID_PATTERN.match(ln["member_id"]) and ln["member_id"] in member_ids
        assert schemas.PROVIDER_ID_PATTERN.match(ln["provider_id"]) and ln["provider_id"] in provider_ids
        assert schemas.CPT_PATTERN.match(ln["cpt"])
        assert schemas.MODIFIER_PATTERN.match(ln["modifier"])


def test_t011_dos_iso_and_in_range(lines):
    """T011 / AC-002-2: DOS is ISO YYYY-MM-DD and start_date <= dos <= end_date."""
    for ln in lines:
        assert len(ln["dos"]) == 10
        assert SMALL.start_date <= d(ln["dos"]) <= SMALL.end_date


def test_ac_002_4_line_keys_unique_and_sequential(lines):
    """AC-002-4: (claim_id, line_no) unique; line_no runs 1..n per claim."""
    keys = [lkey(ln) for ln in lines]
    assert len(keys) == len(set(keys))
    by_claim: dict[str, list[int]] = defaultdict(list)
    for c, n in keys:
        by_claim[c].append(n)
    for c, nos in by_claim.items():
        assert sorted(nos) == list(range(1, len(nos) + 1)), c


def test_ac_002_6_one_member_one_provider_per_claim(lines):
    """AC-002-6: a claim has one member_id and one provider_id across its lines."""
    parties: dict[str, set] = defaultdict(set)
    for ln in lines:
        parties[ln["claim_id"]].add((ln["member_id"], ln["provider_id"]))
    assert all(len(v) == 1 for v in parties.values())


# ---------------------------------------------------------------------------- labels

def test_t011_eval_label_keys_and_types(labels):
    """T011 / NFR-006: labels have EVAL_LABEL_COLUMNS; fraud_label bool, scheme str."""
    for lab in labels:
        assert set(lab) == set(schemas.EVAL_LABEL_COLUMNS)
        assert isinstance(lab["fraud_label"], bool)
        assert isinstance(lab["scheme"], str)


def test_t011_one_label_per_line(lines, labels):
    """T011: exactly one eval label per claim line, same key set."""
    label_keys = [(lab["claim_id"], lab["line_no"]) for lab in labels]
    assert len(label_keys) == len(set(label_keys))
    assert set(label_keys) == {lkey(ln) for ln in lines}


def test_t011_label_values_consistent(labels, config):
    """T011: clean lines are (False, ""); planted lines are (True, <rule ID from config>)."""
    rule_ids = set(config["risk_score"]["rule_weights"])
    for lab in labels:
        if lab["fraud_label"]:
            assert lab["scheme"] in rule_ids
        else:
            assert lab["scheme"] == ""
    assert any(not lab["fraud_label"] for lab in labels), "need clean lines"


def test_t011_every_scheme_planted(labels, config):
    """T011 / QG-001: every rule in risk_score.rule_weights is planted in >= planted_claims_per_scheme claims."""
    claims: dict[str, set[str]] = defaultdict(set)
    for lab in labels:
        if lab["scheme"]:
            claims[lab["scheme"]].add(lab["claim_id"])
    for rule_id in config["risk_score"]["rule_weights"]:
        assert len(claims[rule_id]) >= SMALL.planted_claims_per_scheme, rule_id


# ---------------------------------------------------------------------------- determinism and settings checks

def test_t011_same_seed_same_output(gen, config):
    """T011 / AC-010-2: same settings and seed give identical claims and labels."""
    _reference, lines, labels = gen
    again = generate.generate_claims(generate.build_reference(SMALL), config, SMALL)
    assert again == (lines, labels)


def test_t011_different_seed_different_output(gen, config):
    """T011: a different seed gives different claims."""
    other = dataclasses.replace(SMALL, seed=SMALL.seed + 1)
    lines2, _ = generate.generate_claims(generate.build_reference(other), config, other)
    assert lines2 != gen[1]


def test_t011_rejects_providers_at_min_group_size(config):
    """T011 / AC-004-1: providers_per_specialty == peer.min_group_size (no room for min_group_size peers) raises."""
    s = dataclasses.replace(SMALL, providers_per_specialty=config["peer"]["min_group_size"])
    with pytest.raises(ValueError):
        generate.generate_claims(generate.build_reference(s), config, s)


def test_t011_rejects_providers_below_min_group_size(config):
    """T011: providers_per_specialty below peer.min_group_size raises."""
    s = dataclasses.replace(SMALL, providers_per_specialty=max(1, config["peer"]["min_group_size"] - 1))
    with pytest.raises(ValueError):
        generate.generate_claims(generate.build_reference(s), config, s)


def _min_claims(config) -> int:
    return max(config["rules"]["R3_EM_UPCODING"]["min_em_lines"], config["rules"]["R7_MODIFIER_OVERUSE"]["min_lines"])


def test_t011_rejects_claims_per_provider_just_below_minimum(config):
    """T011 / AC-R3-3, AC-R7-1: claims_per_provider < max(min_em_lines, min_lines) raises."""
    s = dataclasses.replace(SMALL, claims_per_provider=_min_claims(config) - 1)
    with pytest.raises(ValueError):
        generate.generate_claims(generate.build_reference(s), config, s)


def test_t011_accepts_settings_exactly_at_minimums(config):
    """T011: providers_per_specialty = min_group_size + 1 and claims_per_provider = minimum are accepted."""
    s = dataclasses.replace(SMALL, providers_per_specialty=config["peer"]["min_group_size"] + 1,
                            claims_per_provider=_min_claims(config))
    lines, labels = generate.generate_claims(generate.build_reference(s), config, s)
    assert lines and len(lines) == len(labels)


# ---------------------------------------------------------------------------- ground truth: claim-level rules

def test_ac_r1_1_planted_exact_duplicates(lines, scheme_of, config):
    """AC-R1-1: each planted R1_DUPLICATE_EXACT line equals an earlier line of another claim on match_fields."""
    fields = config["rules"]["R1_DUPLICATE_EXACT"]["match_fields"]
    seen: dict[tuple, set[str]] = defaultdict(set)
    hits = 0
    for ln in lines:
        k = tuple(ln[f] for f in fields)
        if scheme_of[lkey(ln)] == "R1_DUPLICATE_EXACT":
            assert seen[k] - {ln["claim_id"]}, ln
            hits += 1
        seen[k].add(ln["claim_id"])
    assert hits


def test_ac_r1_2_planted_altered_duplicates(lines, scheme_of, config):
    """AC-R1-2: each planted R1_DUPLICATE_ALTERED line matches an earlier line of another claim and differs on a changed field."""
    cfg = config["rules"]["R1_DUPLICATE_ALTERED"]
    earlier: dict[tuple, list[dict]] = defaultdict(list)
    hits = 0
    for ln in lines:
        k = tuple(ln[f] for f in cfg["match_fields"])
        if scheme_of[lkey(ln)] == "R1_DUPLICATE_ALTERED":
            assert any(o["claim_id"] != ln["claim_id"] and any(o[f] != ln[f] for f in cfg["changed_fields"])
                       for o in earlier[k]), ln
            hits += 1
        earlier[k].append(ln)
    assert hits


def test_ac_r1_4_clean_lines_unique_on_r1_key(lines, scheme_of, config):
    """AC-R1-1, AC-R1-2 negative: clean lines are unique on R1_DUPLICATE_ALTERED.match_fields."""
    fields = config["rules"]["R1_DUPLICATE_ALTERED"]["match_fields"]
    keys = [tuple(ln[f] for f in fields) for ln in clean(lines, scheme_of)]
    assert len(keys) == len(set(keys))


def test_ac_r1_clean_line_never_repeats_earlier_line(lines, scheme_of, config):
    """FR-R1 negative: no clean line repeats any earlier line on the R1 key (R1 would fire on it, a false positive)."""
    fields = config["rules"]["R1_DUPLICATE_ALTERED"]["match_fields"]
    seen: set[tuple] = set()
    for ln in lines:
        k = tuple(ln[f] for f in fields)
        if scheme_of[lkey(ln)] == "":
            assert k not in seen, ln
        seen.add(k)


def _pairs_by_component(reference) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for p in reference["unbundling_pairs"]:
        out[p["component_cpt"]].append((p["comprehensive_cpt"], p["modifier_allowed"]))
    return out


def test_ac_r2_1_planted_unbundling(lines, scheme_of, reference, config):
    """AC-R2-1: planted R2 lines are component codes with the comprehensive code on the same member/provider/DOS."""
    bypass = config["rules"]["R2_UNBUNDLING"]["bypass_modifiers"]
    pairs = _pairs_by_component(reference)
    day_cpts: dict[tuple, set[str]] = defaultdict(set)
    for ln in lines:
        day_cpts[(ln["member_id"], ln["provider_id"], ln["dos"])].add(ln["cpt"])
    hits = planted(lines, scheme_of, "R2_UNBUNDLING")
    assert hits
    for ln in hits:
        assert ln["cpt"] in pairs, ln
        same_day = day_cpts[(ln["member_id"], ln["provider_id"], ln["dos"])]
        assert any(comp in same_day for comp, _ in pairs[ln["cpt"]]), ln
        assert ln["modifier"] not in bypass, ln


def test_ac_r2_2_no_pair_on_clean_lines(lines, scheme_of, reference, config):
    """AC-R2-1 negative, AC-R2-2: no clean component line has its comprehensive code the same day, unless bypassed on an allowed pair."""
    bypass = config["rules"]["R2_UNBUNDLING"]["bypass_modifiers"]
    pairs = _pairs_by_component(reference)
    day_cpts: dict[tuple, set[str]] = defaultdict(set)
    for ln in lines:
        day_cpts[(ln["member_id"], ln["provider_id"], ln["dos"])].add(ln["cpt"])
    for ln in clean(lines, scheme_of):
        for comp, allowed in pairs.get(ln["cpt"], []):
            if comp in day_cpts[(ln["member_id"], ln["provider_id"], ln["dos"])]:
                assert allowed == "1" and ln["modifier"] in bypass, ln


def test_ac_r4_1_planted_impossible_days(lines, scheme_of, config):
    """AC-R4-1, AC-R4-2: planted R4 lines sit on provider-days over max_minutes_per_day; every such day has a planted line."""
    limit = config["rules"]["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"]
    totals: dict[tuple, int] = defaultdict(int)
    for ln in lines:
        totals[(ln["provider_id"], ln["dos"])] += ln["minutes"]
    hits = planted(lines, scheme_of, "R4_IMPOSSIBLE_DAY")
    assert hits
    for ln in hits:
        assert totals[(ln["provider_id"], ln["dos"])] > limit, ln
    planted_days = {(ln["provider_id"], ln["dos"]) for ln in hits}
    for day, total in totals.items():
        if total > limit:
            assert day in planted_days, (day, total)


def _excluded(reference, provider_id: str, dos: str) -> bool:
    for e in reference["exclusions"]:
        started = e["provider_id"] == provider_id and d(dos) >= d(e["exclusion_date"])
        if started and (e["reinstatement_date"] == "" or d(dos) < d(e["reinstatement_date"])):
            return True
    return False


def test_ac_r5_1_planted_excluded_provider(lines, scheme_of, reference):
    """AC-R5-1: planted R5 lines have an excluded provider on or after exclusion and before reinstatement."""
    hits = planted(lines, scheme_of, "R5_EXCLUDED_PROVIDER")
    assert hits
    for ln in hits:
        assert _excluded(reference, ln["provider_id"], ln["dos"]), ln


def test_ac_r5_2_clean_lines_not_excluded(lines, scheme_of, reference):
    """AC-R5-2, AC-R5-3: no clean line falls inside an exclusion window."""
    for ln in clean(lines, scheme_of):
        assert not _excluded(reference, ln["provider_id"], ln["dos"]), ln


def test_ac_r6_1_planted_after_death(lines, scheme_of, reference, config):
    """AC-R6-1: planted R6 lines are more than grace_days after the member's date of death."""
    grace = config["rules"]["R6_SERVICE_AFTER_DEATH"]["grace_days"]
    members = members_of(reference)
    hits = planted(lines, scheme_of, "R6_SERVICE_AFTER_DEATH")
    assert hits
    for ln in hits:
        death = members[ln["member_id"]]["date_of_death"]
        assert death and d(ln["dos"]) > d(death) + timedelta(days=grace), ln


def test_ac_r6_2_clean_lines_on_or_before_death(lines, scheme_of, reference):
    """AC-R6-2: clean lines of deceased members are on or before the date of death."""
    members = members_of(reference)
    for ln in clean(lines, scheme_of):
        death = members[ln["member_id"]]["date_of_death"]
        if death:
            assert d(ln["dos"]) <= d(death), ln


def _age(birth: date, on: date) -> int:
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def _violates_r8(ln: dict, table: dict, members: dict) -> bool:
    p = table[ln["cpt"]]
    m = members[ln["member_id"]]
    if p["allowed_sex"] and m["sex"] != p["allowed_sex"]:
        return True
    age = _age(d(m["birth_date"]), d(ln["dos"]))  # AC-R8-4: age on the DOS
    return bool((p["min_age"] and age < int(p["min_age"])) or (p["max_age"] and age > int(p["max_age"])))


def test_ac_r8_1_planted_age_sex_mismatch(lines, scheme_of, reference):
    """AC-R8-1, AC-R8-2, AC-R8-4: planted R8 lines violate the procedure table on sex or age in whole years on DOS."""
    table = {p["cpt"]: p for p in reference["procedure_age_sex"]}
    members = members_of(reference)
    hits = planted(lines, scheme_of, "R8_AGE_SEX_MISMATCH")
    assert hits
    for ln in hits:
        assert ln["cpt"] in table and _violates_r8(ln, table, members), ln


def test_ac_r8_3_clean_lines_satisfy_table(lines, scheme_of, reference):
    """AC-R8-1, AC-R8-2 negative: clean lines with a CPT in the table satisfy its sex and age limits."""
    table = {p["cpt"]: p for p in reference["procedure_age_sex"]}
    members = members_of(reference)
    for ln in clean(lines, scheme_of):
        if ln["cpt"] in table:
            assert not _violates_r8(ln, table, members), ln


# ---------------------------------------------------------------------------- ground truth: peer rules

def _by_provider(lines) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for ln in lines:
        out[ln["provider_id"]].append(ln)
    return out


def test_ac_r3_1_planted_em_upcoding_providers_are_outliers(lines, scheme_of, reference, config):
    """AC-R3-1, AC-004-1: providers with planted R3 lines have high-level E/M share z >= z_threshold vs eligible peers."""
    r3 = config["rules"]["R3_EM_UPCODING"]
    spec = specialty_of(reference)
    by_p = _by_provider(lines)
    em = {p: sum(ln["cpt"] in r3["em_codes"] for ln in ls) for p, ls in by_p.items()}
    high = {p: sum(ln["cpt"] in r3["high_level_codes"] for ln in ls) for p, ls in by_p.items()}
    outliers = {ln["provider_id"] for ln in planted(lines, scheme_of, "R3_EM_UPCODING")}
    assert outliers
    for p in outliers:
        assert em[p] >= r3["min_em_lines"], p
        group = {q: high[q] / em[q] for q in by_p if spec[q] == spec[p] and em[q] >= r3["min_em_lines"]}
        assert sum(1 for q in spec if spec[q] == spec[p] and q != p) >= config["peer"]["min_group_size"]
        z = loo_z(group, p)
        assert z is not None and z >= r3["z_threshold"], (p, z)


def test_ac_r7_1_planted_modifier_overuse_providers_are_outliers(lines, scheme_of, reference, config):
    """AC-R7-1: providers with planted R7 lines have a modifier rate z >= z_threshold for some configured modifier."""
    r7 = config["rules"]["R7_MODIFIER_OVERUSE"]
    spec = specialty_of(reference)
    by_p = _by_provider(lines)
    outliers = {ln["provider_id"] for ln in planted(lines, scheme_of, "R7_MODIFIER_OVERUSE")}
    assert outliers
    for p in outliers:
        assert len(by_p[p]) >= r7["min_lines"], p
        zs = []
        for m in r7["modifiers"]:
            group = {q: sum(ln["modifier"] == m for ln in ls) / len(ls) for q, ls in by_p.items()
                     if spec[q] == spec[p] and len(ls) >= r7["min_lines"]}
            zs.append(loo_z(group, p))
        assert any(z is not None and z >= r7["z_threshold"] for z in zs), (p, zs)


def _visits_in_window(dates: list[date], window: int) -> int:
    ds = sorted(set(dates))
    return max((sum(1 for x in ds if dd - timedelta(days=window - 1) <= x <= dd) for dd in ds), default=0)


def test_ac_p1_1_planted_excess_units_or_frequency(lines, scheme_of, reference, config):
    """AC-P1-1, AC-P1-2: each planted P1 line has units above every clean line of its CPT and specialty, or a pair with more visits in window than any clean pair."""
    window = config["rules"]["P1_EXCESS_UNITS"]["frequency_window_days"]
    spec = specialty_of(reference)
    hits = planted(lines, scheme_of, "P1_EXCESS_UNITS")
    assert hits
    clean_lines = clean(lines, scheme_of)
    max_clean_units: dict[tuple, int] = defaultdict(int)
    clean_pairs: dict[tuple, list[date]] = defaultdict(list)
    for ln in clean_lines:
        k = (ln["cpt"], spec[ln["provider_id"]])
        max_clean_units[k] = max(max_clean_units[k], ln["units"])
        clean_pairs[(ln["member_id"], ln["provider_id"])].append(d(ln["dos"]))
    max_clean_visits: dict[str, int] = defaultdict(int)
    for (m, p), ds in clean_pairs.items():
        max_clean_visits[spec[p]] = max(max_clean_visits[spec[p]], _visits_in_window(ds, window))
    all_pairs: dict[tuple, list[date]] = defaultdict(list)
    for ln in lines:
        all_pairs[(ln["member_id"], ln["provider_id"])].append(d(ln["dos"]))
    for ln in hits:
        s = spec[ln["provider_id"]]
        units_outlier = ln["units"] > max_clean_units[(ln["cpt"], s)]
        visits = _visits_in_window(all_pairs[(ln["member_id"], ln["provider_id"])], window)
        assert units_outlier or visits > max_clean_visits[s], ln
