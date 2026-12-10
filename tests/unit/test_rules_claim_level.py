"""Claim-level rules R1, R2, R4, R5, R6, R8 (spec 001 T027, T030 to T037).

Covers AC-R1-1 to AC-R1-5, AC-R2-1 to AC-R2-3, AC-R4-1 to AC-R4-3, AC-R5-1 to AC-R5-3, AC-R6-1 to AC-R6-3,
AC-R8-1 to AC-R8-4 plus the common AC-003-2 to AC-003-5 and AC-010-1. Each committed hit file must fire the
rule on the listed claims; each near-miss file must not fire it at all. Thresholds are read from config.
Expected to FAIL until src/fwa_agent/rules/ (and reference.py, peers.py) exist.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from fwa_test_support import group_by_claim, read_claim_lines, read_rows

from fwa_agent.models import ClaimLine, RuleHit

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")

SPEC_ORDER = [
    "R1_DUPLICATE_EXACT", "R1_DUPLICATE_ALTERED", "R2_UNBUNDLING", "R3_EM_UPCODING", "R4_IMPOSSIBLE_DAY",
    "R5_EXCLUDED_PROVIDER", "R6_SERVICE_AFTER_DEATH", "R7_MODIFIER_OVERUSE", "R8_AGE_SEX_MISMATCH",
    "P1_EXCESS_UNITS",
]
REQUIREMENT = {
    "R1_DUPLICATE_EXACT": "FR-R1", "R1_DUPLICATE_ALTERED": "FR-R1", "R2_UNBUNDLING": "FR-R2",
    "R3_EM_UPCODING": "FR-R3", "R4_IMPOSSIBLE_DAY": "FR-R4", "R5_EXCLUDED_PROVIDER": "FR-R5",
    "R6_SERVICE_AFTER_DEATH": "FR-R6", "R7_MODIFIER_OVERUSE": "FR-R7", "R8_AGE_SEX_MISMATCH": "FR-R8",
    "P1_EXCESS_UNITS": "FR-P1",
}
STEP3 = {"R1_DUPLICATE_EXACT", "R1_DUPLICATE_ALTERED", "R2_UNBUNDLING", "R4_IMPOSSIBLE_DAY",
         "R5_EXCLUDED_PROVIDER", "R6_SERVICE_AFTER_DEATH", "R8_AGE_SEX_MISMATCH"}

# Hit file -> {rule_id: {claim_id: expected line_nos}} (designed in tests/fixtures/build_fixtures.py).
HITS: dict[str, dict[str, dict[str, set[int]]]] = {
    "claims_r1_exact_hit.csv": {"R1_DUPLICATE_EXACT": {"C-110002": {1}}},
    "claims_r1_altered_hit.csv": {"R1_DUPLICATE_ALTERED": {"C-120002": {1}, "C-120004": {1}}},
    "claims_r2_hit.csv": {"R2_UNBUNDLING": {"C-130001": {2}, "C-130003": {1}}},
    "claims_r4_hit.csv": {"R4_IMPOSSIBLE_DAY": {f"C-14000{i}": {1} for i in range(1, 5)}},
    "claims_r5_hit.csv": {"R5_EXCLUDED_PROVIDER": {"C-150001": {1}, "C-150002": {1}, "C-150003": {1}}},
    "claims_r6_hit.csv": {"R6_SERVICE_AFTER_DEATH": {"C-160001": {1}, "C-160002": {1}}},
    "claims_r8_hit.csv": {"R8_AGE_SEX_MISMATCH": {f"C-18000{i}": {1} for i in range(1, 5)}},
}
NEAR_MISS: dict[str, list[str]] = {
    "claims_r1_exact_near_miss.csv": ["R1_DUPLICATE_EXACT", "R1_DUPLICATE_ALTERED"],
    "claims_r1_altered_near_miss.csv": ["R1_DUPLICATE_EXACT", "R1_DUPLICATE_ALTERED"],
    "claims_r2_near_miss.csv": ["R2_UNBUNDLING"],
    "claims_r4_near_miss.csv": ["R4_IMPOSSIBLE_DAY"],
    "claims_r5_near_miss.csv": ["R5_EXCLUDED_PROVIDER"],
    "claims_r6_near_miss.csv": ["R6_SERVICE_AFTER_DEATH"],
    "claims_r8_near_miss.csv": ["R8_AGE_SEX_MISMATCH"],
}


# ---------------------------------------------------------------------------- helpers


def rules_pkg():
    from fwa_agent import rules

    return rules


def make_env(config, reference, population: list[ClaimLine]):
    from fwa_agent.peers import PeerStats
    from fwa_agent.rules.base import RuleEnv

    peers = PeerStats.build(population, reference, config)
    return RuleEnv(config=config, reference=reference, population=population, peers=peers)


def rule_by_id(config, rule_id: str):
    for rule in rules_pkg().enabled_rules(config):
        if rule.RULE_ID == rule_id:
            return rule
    raise AssertionError(f"{rule_id} not enabled in config")


def evaluate_file(config, reference, file_name: str, rule_id: str) -> dict[str, RuleHit | None]:
    population = read_claim_lines(FIXTURES / file_name)
    env = make_env(config, reference, population)
    rule = rule_by_id(config, rule_id)
    return {cid: rule.evaluate(claim, env) for cid, claim in group_by_claim(population).items()}


def assert_common_hit(hit: RuleHit, config: dict, rule_id: str, line_nos: set[int]) -> None:
    """AC-003-2 / AC-003-3 / AC-010-1 shape of a rule hit."""
    assert isinstance(hit, RuleHit)
    assert hit.rule_id == rule_id
    assert hit.requirement_id == REQUIREMENT[rule_id]
    assert SEMVER.match(hit.rule_version)
    assert set(hit.line_nos) == line_nos
    assert hit.figures, "figures must not be empty (Article III)"
    prefix = f"rules.{rule_id}."
    assert hit.threshold_key.startswith(prefix), hit.threshold_key
    param = hit.threshold_key[len(prefix):]
    assert re.fullmatch(r"[a-z_]+", param)
    assert param in config["rules"][rule_id] and param != "enabled", hit.threshold_key
    assert hit.threshold_value == config["rules"][rule_id][param]


def figures_text(hit: RuleHit) -> str:
    return json.dumps(hit.figures, default=str)


def fig(hit: RuleHit, name: str):
    assert name in hit.figures, f"{hit.rule_id} figures missing {name!r}: {hit.figures}"
    return hit.figures[name]


def as_date(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


# ---------------------------------------------------------------------------- registry (T027)


def test_ac_003_4_registry_lists_all_rules_in_spec_order():
    """AC-003-4 / FR-003: registry() returns all ten rules in spec section 4 order."""
    ids = [cls.RULE_ID for cls in rules_pkg().registry()]
    assert ids == SPEC_ORDER


def test_ac_003_2_rule_class_attributes():
    """AC-003-2 / AC-010-1: every rule declares RULE_ID, REQUIREMENT_ID, semver VERSION and STEP."""
    for cls in rules_pkg().registry():
        assert cls.REQUIREMENT_ID == REQUIREMENT[cls.RULE_ID]
        assert SEMVER.match(cls.VERSION)
        assert cls.STEP == (3 if cls.RULE_ID in STEP3 else 4)


def test_ac_003_4_all_enabled_by_default(config):
    """AC-003-4: with the committed config every rule is enabled."""
    enabled = [r.RULE_ID for r in rules_pkg().enabled_rules(config)]
    expected = [r for r in SPEC_ORDER if config["rules"][r]["enabled"]]
    assert enabled == expected


@pytest.mark.parametrize("rule_id", SPEC_ORDER)
def test_ac_003_4_disabled_rule_not_run(config, rule_id):
    """AC-003-4: a rule with enabled: false is not in enabled_rules (so it neither runs nor appears in versions)."""
    cfg = copy.deepcopy(config)
    cfg["rules"][rule_id]["enabled"] = False
    enabled = [r.RULE_ID for r in rules_pkg().enabled_rules(cfg)]
    assert rule_id not in enabled
    assert len(enabled) == len([r for r in SPEC_ORDER if cfg["rules"][r]["enabled"]])


# ---------------------------------------------------------------------------- hit files


HIT_CASES = [(f, rid, cid, lns) for f, by_rule in HITS.items() for rid, by_claim in by_rule.items()
             for cid, lns in by_claim.items()]


@pytest.mark.parametrize("file_name, rule_id, claim_id, line_nos", HIT_CASES,
                         ids=[f"{c[1]}-{c[2]}" for c in HIT_CASES])
def test_ac_003_2_hit_file_fires(fixture_config, fixture_reference, file_name, rule_id, claim_id, line_nos):
    """AC-003-2 / AC-003-3 (and the rule's AC-Rx-1): the hit fixture fires with requirement, version, lines,
    figures and the config threshold key and value."""
    hits = evaluate_file(fixture_config, fixture_reference, file_name, rule_id)
    hit = hits[claim_id]
    assert hit is not None, f"{rule_id} should fire on {claim_id}"
    assert_common_hit(hit, fixture_config, rule_id, line_nos)
    assert hit.claim_id == claim_id


@pytest.mark.parametrize("file_name", list(HITS))
def test_ac_003_2_hit_file_fires_only_on_expected_claims(fixture_config, fixture_reference, file_name):
    """Negative half of each hit file: claims not listed (originals, comprehensive-only lines) do not fire."""
    for rule_id, expected in HITS[file_name].items():
        hits = evaluate_file(fixture_config, fixture_reference, file_name, rule_id)
        fired = {cid for cid, h in hits.items() if h is not None}
        assert fired == set(expected)


NEAR_CASES = [(f, rid) for f, ids in NEAR_MISS.items() for rid in ids]


@pytest.mark.parametrize("file_name, rule_id", NEAR_CASES, ids=[f"{c[1]}-{c[0]}" for c in NEAR_CASES])
def test_ac_003_near_miss_file_does_not_fire(fixture_config, fixture_reference, file_name, rule_id):
    """AC-R1-4, AC-R2-2, AC-R2-3, AC-R4-2, AC-R4-3, AC-R5-2, AC-R5-3, AC-R6-2, AC-R6-3, AC-R8-3, AC-R8-4:
    the near-miss fixture fires nothing for its rule."""
    hits = evaluate_file(fixture_config, fixture_reference, file_name, rule_id)
    assert {cid: h for cid, h in hits.items() if h is not None} == {}


@pytest.mark.parametrize("rule_id", sorted(STEP3))
def test_ac_003_empty_claim_no_hit(fixture_config, fixture_reference, rule_id):
    """Edge (empty input): evaluating an empty claim against an empty population returns None."""
    env = make_env(fixture_config, fixture_reference, [])
    assert rule_by_id(fixture_config, rule_id).evaluate([], env) is None


# ---------------------------------------------------------------------------- R1


def test_ac_r1_1_exact_figures_name_original(fixture_config, fixture_reference):
    """AC-R1-1: the exact duplicate's figures name the original claim_id and line_no."""
    hit = evaluate_file(fixture_config, fixture_reference, "claims_r1_exact_hit.csv", "R1_DUPLICATE_EXACT")["C-110002"]
    text = figures_text(hit)
    assert "C-110001" in text
    assert re.search(r"\b1\b", text), "figures should name the original line_no"


def test_ac_r1_2_altered_figures_name_changed_fields(fixture_config, fixture_reference):
    """AC-R1-2: the altered duplicate's figures name the original line and the fields that changed."""
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r1_altered_hit.csv", "R1_DUPLICATE_ALTERED")
    t2 = figures_text(hits["C-120002"])
    assert "C-120001" in t2 and "modifier" in t2
    t4 = figures_text(hits["C-120004"])
    assert "C-120003" in t4 and "billed_amount" in t4


def test_ac_r1_3_exact_duplicate_not_altered(fixture_config, fixture_reference):
    """AC-R1-3: an exact duplicate fires only R1_DUPLICATE_EXACT, never R1_DUPLICATE_ALTERED."""
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r1_exact_hit.csv", "R1_DUPLICATE_ALTERED")
    assert all(h is None for h in hits.values())


def test_ac_r1_2_altered_not_exact(fixture_config, fixture_reference):
    """AC-R1-2 negative: an altered duplicate does not fire R1_DUPLICATE_EXACT."""
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r1_altered_hit.csv", "R1_DUPLICATE_EXACT")
    assert all(h is None for h in hits.values())


def test_ac_r1_5_original_in_history_repeat_in_batch(fixture_config, fixture_reference):
    """AC-R1-5: original in the claims store (population first), repeat in the batch: the batch line fires."""
    original, repeat = read_claim_lines(FIXTURES / "claims_r1_exact_hit.csv")
    env = make_env(fixture_config, fixture_reference, [original, repeat])
    rule = rule_by_id(fixture_config, "R1_DUPLICATE_EXACT")
    assert rule.evaluate([repeat], env) is not None
    assert rule.evaluate([original], env) is None


def test_fr_r1_line_never_compared_with_itself(fixture_config, fixture_reference):
    """FR-R1: a line alone in the population (same claim_id and line_no) is never its own duplicate."""
    original = read_claim_lines(FIXTURES / "claims_r1_exact_hit.csv")[0]
    env = make_env(fixture_config, fixture_reference, [original])
    for rid in ("R1_DUPLICATE_EXACT", "R1_DUPLICATE_ALTERED"):
        assert rule_by_id(fixture_config, rid).evaluate([original], env) is None


def test_ac_r1_1_match_fields_from_config(fixture_config, fixture_reference):
    """AC-003-3 / AC-R1-1: match fields come from config; dropping billed_amount from match_fields makes an
    amount-only difference an exact duplicate."""
    cfg = copy.deepcopy(fixture_config)
    cfg["rules"]["R1_DUPLICATE_EXACT"]["match_fields"] = [
        f for f in cfg["rules"]["R1_DUPLICATE_EXACT"]["match_fields"] if f != "billed_amount"]
    lines = [ln for ln in read_claim_lines(FIXTURES / "claims_r1_altered_hit.csv") if ln.claim_id in
             ("C-120003", "C-120004")]
    env = make_env(cfg, fixture_reference, lines)
    assert rule_by_id(cfg, "R1_DUPLICATE_EXACT").evaluate([lines[1]], env) is not None


# ---------------------------------------------------------------------------- R2


def test_ac_r2_1_figures_name_both_codes(fixture_config, fixture_reference):
    """AC-R2-1: figures name both the comprehensive and the component code."""
    pairs = read_rows(FIXTURES / "reference" / "unbundling_pairs.csv")
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r2_hit.csv", "R2_UNBUNDLING")
    for cid, pair in (("C-130001", pairs[0]), ("C-130003", pairs[1])):
        text = figures_text(hits[cid])
        assert pair["comprehensive_cpt"] in text and pair["component_cpt"] in text


def test_ac_r2_2_bypass_modifier_on_not_allowed_pair_still_fires(fixture_config, fixture_reference):
    """AC-R2-2 negative: a bypass modifier does not help when the pair is not modifier-allowed."""
    bypass = fixture_config["rules"]["R2_UNBUNDLING"]["bypass_modifiers"][0]
    lines = [ln for ln in read_claim_lines(FIXTURES / "claims_r2_hit.csv") if ln.claim_id == "C-130001"]
    assert fixture_reference.pairs[(lines[0].cpt, lines[1].cpt)] is False
    lines[1] = dataclasses.replace(lines[1], modifier=bypass)
    env = make_env(fixture_config, fixture_reference, lines)
    hit = rule_by_id(fixture_config, "R2_UNBUNDLING").evaluate(lines, env)
    assert hit is not None and set(hit.line_nos) == {lines[1].line_no}


def test_ac_r2_2_non_bypass_modifier_on_allowed_pair_fires(fixture_config, fixture_reference):
    """AC-R2-2 edge: a modifier not in bypass_modifiers does not bypass a modifier-allowed pair."""
    bypass = set(fixture_config["rules"]["R2_UNBUNDLING"]["bypass_modifiers"])
    other = next(m for m in ("25", "76", "91", "LT") if m not in bypass)
    lines = [ln for ln in read_claim_lines(FIXTURES / "claims_r2_near_miss.csv") if ln.claim_id == "C-131003"]
    lines[1] = dataclasses.replace(lines[1], modifier=other)
    env = make_env(fixture_config, fixture_reference, lines)
    assert rule_by_id(fixture_config, "R2_UNBUNDLING").evaluate(lines, env) is not None


# ---------------------------------------------------------------------------- R4


def test_ac_r4_1_figures_total_minutes_and_line_count(fixture_config, fixture_reference):
    """AC-R4-1: figures total_minutes (max_minutes_per_day + 1, just above) and line_count of the provider-day."""
    limit = fixture_config["rules"]["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"]
    population = read_claim_lines(FIXTURES / "claims_r4_hit.csv")
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r4_hit.csv", "R4_IMPOSSIBLE_DAY")
    for hit in hits.values():
        assert fig(hit, "total_minutes") == limit + 1
        assert fig(hit, "line_count") == len(population)
        assert hit.threshold_key == "rules.R4_IMPOSSIBLE_DAY.max_minutes_per_day"


def test_ac_r4_2_exactly_at_max_does_not_fire(fixture_config, fixture_reference):
    """AC-R4-2: total minutes exactly equal to max_minutes_per_day does not fire (near-miss file sums to it)."""
    limit = fixture_config["rules"]["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"]
    population = read_claim_lines(FIXTURES / "claims_r4_near_miss.csv")
    assert sum(ln.minutes for ln in population) == limit
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r4_near_miss.csv", "R4_IMPOSSIBLE_DAY")
    assert all(h is None for h in hits.values())


def test_ac_r4_1_threshold_follows_config(fixture_config, fixture_reference):
    """AC-NFR-003-1 / AC-003-3: lowering max_minutes_per_day by one makes the at-max day fire."""
    cfg = copy.deepcopy(fixture_config)
    cfg["rules"]["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"] -= 1
    hits = evaluate_file(cfg, fixture_reference, "claims_r4_near_miss.csv", "R4_IMPOSSIBLE_DAY")
    timed = {ln.claim_id for ln in read_claim_lines(FIXTURES / "claims_r4_near_miss.csv") if ln.minutes > 0}
    assert timed <= {cid for cid, h in hits.items() if h is not None}


def test_ac_r4_1_counts_population_lines_of_other_claims(fixture_config, fixture_reference):
    """AC-R4-1: minutes of the provider's other claims that day (scoring population) count toward the total."""
    population = read_claim_lines(FIXTURES / "claims_r4_hit.csv")
    env = make_env(fixture_config, fixture_reference, population)
    rule = rule_by_id(fixture_config, "R4_IMPOSSIBLE_DAY")
    assert rule.evaluate([population[0]], env) is not None
    env_alone = make_env(fixture_config, fixture_reference, [population[0]])
    assert rule.evaluate([population[0]], env_alone) is None


def test_ac_r4_1_other_provider_same_day_not_counted(fixture_config, fixture_reference):
    """AC-R4-1 negative: minutes of a different provider on the same day are not added."""
    population = read_claim_lines(FIXTURES / "claims_r4_hit.csv")
    moved = [population[0]] + [dataclasses.replace(ln, provider_id="P-2002") for ln in population[1:]]
    env = make_env(fixture_config, fixture_reference, moved)
    assert rule_by_id(fixture_config, "R4_IMPOSSIBLE_DAY").evaluate([moved[0]], env) is None


# ---------------------------------------------------------------------------- R5


def test_ac_r5_1_figures_exclusion_date_and_dos(fixture_config, fixture_reference):
    """AC-R5-1: figures exclusion_date and dos (on the exclusion date and after it)."""
    population = {ln.claim_id: ln for ln in read_claim_lines(FIXTURES / "claims_r5_hit.csv")}
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r5_hit.csv", "R5_EXCLUDED_PROVIDER")
    for cid, hit in hits.items():
        ln = population[cid]
        assert as_date(fig(hit, "exclusion_date")) == fixture_reference.exclusions[ln.provider_id].exclusion_date
        assert as_date(fig(hit, "dos")) == ln.dos


def test_ac_r5_1_on_exclusion_date_fires(fixture_config, fixture_reference):
    """AC-R5-1 boundary: DOS exactly on the exclusion date fires; AC-R5-2: one day before does not."""
    provider, exc = next((p, e) for p, e in fixture_reference.exclusions.items() if e.reinstatement_date is None)
    base = read_claim_lines(FIXTURES / "claims_r5_hit.csv")[0]
    on_day = dataclasses.replace(base, provider_id=provider, dos=exc.exclusion_date, claim_id="C-159001")
    before = dataclasses.replace(on_day, dos=exc.exclusion_date - timedelta(days=1), claim_id="C-159002")
    env = make_env(fixture_config, fixture_reference, [on_day, before])
    rule = rule_by_id(fixture_config, "R5_EXCLUDED_PROVIDER")
    assert rule.evaluate([on_day], env) is not None
    assert rule.evaluate([before], env) is None


def test_ac_r5_3_reinstatement_boundary(fixture_config, fixture_reference):
    """AC-R5-3 boundary: day before reinstatement fires; on the reinstatement date does not."""
    provider, exc = next((p, e) for p, e in fixture_reference.exclusions.items() if e.reinstatement_date)
    base = read_claim_lines(FIXTURES / "claims_r5_hit.csv")[0]
    before = dataclasses.replace(base, provider_id=provider, dos=exc.reinstatement_date - timedelta(days=1),
                                 claim_id="C-159003")
    on_day = dataclasses.replace(before, dos=exc.reinstatement_date, claim_id="C-159004")
    env = make_env(fixture_config, fixture_reference, [before, on_day])
    rule = rule_by_id(fixture_config, "R5_EXCLUDED_PROVIDER")
    assert rule.evaluate([before], env) is not None
    assert rule.evaluate([on_day], env) is None


def test_ac_003_5_multiple_lines_one_hit(fixture_config, fixture_reference):
    """AC-003-5: a rule firing on several lines (same day) of one claim gives one hit naming all lines."""
    provider, exc = next((p, e) for p, e in fixture_reference.exclusions.items() if e.reinstatement_date is None)
    base = read_claim_lines(FIXTURES / "claims_r5_hit.csv")[0]
    claim = [dataclasses.replace(base, claim_id="C-159010", line_no=n, provider_id=provider,
                                 dos=exc.exclusion_date + timedelta(days=5), cpt=cpt)
             for n, cpt in ((1, "99213"), (2, "99212"), (3, "36415"))]
    env = make_env(fixture_config, fixture_reference, claim)
    hit = rule_by_id(fixture_config, "R5_EXCLUDED_PROVIDER").evaluate(claim, env)
    assert isinstance(hit, RuleHit)
    assert sorted(hit.line_nos) == [1, 2, 3]


# ---------------------------------------------------------------------------- R6


def test_ac_r6_1_figures(fixture_config, fixture_reference):
    """AC-R6-1: figures date_of_death, dos and days_after (> grace_days)."""
    grace = fixture_config["rules"]["R6_SERVICE_AFTER_DEATH"]["grace_days"]
    population = {ln.claim_id: ln for ln in read_claim_lines(FIXTURES / "claims_r6_hit.csv")}
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r6_hit.csv", "R6_SERVICE_AFTER_DEATH")
    for cid, hit in hits.items():
        ln = population[cid]
        death = fixture_reference.members[ln.member_id].date_of_death
        assert as_date(fig(hit, "date_of_death")) == death
        assert as_date(fig(hit, "dos")) == ln.dos
        assert fig(hit, "days_after") == (ln.dos - death).days
        assert fig(hit, "days_after") > grace
        assert hit.threshold_key == "rules.R6_SERVICE_AFTER_DEATH.grace_days"


def test_ac_r6_2_grace_days_from_config(fixture_config, fixture_reference):
    """AC-R6-2 / AC-003-3: raising grace_days to cover the first hit's gap stops it firing (just at grace)."""
    population = {ln.claim_id: ln for ln in read_claim_lines(FIXTURES / "claims_r6_hit.csv")}
    first = population["C-160001"]
    death = fixture_reference.members[first.member_id].date_of_death
    cfg = copy.deepcopy(fixture_config)
    cfg["rules"]["R6_SERVICE_AFTER_DEATH"]["grace_days"] = (first.dos - death).days
    hits = evaluate_file(cfg, fixture_reference, "claims_r6_hit.csv", "R6_SERVICE_AFTER_DEATH")
    assert hits["C-160001"] is None
    assert hits["C-160002"] is not None


# ---------------------------------------------------------------------------- R8


def test_ac_r8_1_sex_mismatch_figures(fixture_config, fixture_reference):
    """AC-R8-1: a sex mismatch has figures cpt, allowed_sex and member_sex."""
    population = {ln.claim_id: ln for ln in read_claim_lines(FIXTURES / "claims_r8_hit.csv")}
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r8_hit.csv", "R8_AGE_SEX_MISMATCH")
    for cid in ("C-180001", "C-180003"):
        ln, hit = population[cid], hits[cid]
        assert str(fig(hit, "cpt")) == ln.cpt
        assert fig(hit, "allowed_sex") == fixture_reference.procedures[ln.cpt].allowed_sex
        assert fig(hit, "member_sex") == fixture_reference.members[ln.member_id].sex


def test_ac_r8_2_age_mismatch_figures(fixture_config, fixture_reference):
    """AC-R8-2 / AC-R8-4: an age mismatch has figures cpt, min_age, max_age and member_age on the DOS."""
    from fwa_agent.reference import age_on

    population = {ln.claim_id: ln for ln in read_claim_lines(FIXTURES / "claims_r8_hit.csv")}
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r8_hit.csv", "R8_AGE_SEX_MISMATCH")
    for cid in ("C-180002", "C-180004"):
        ln, hit = population[cid], hits[cid]
        proc = fixture_reference.procedures[ln.cpt]
        assert str(fig(hit, "cpt")) == ln.cpt
        assert fig(hit, "min_age") == proc.min_age
        assert fig(hit, "max_age") == proc.max_age
        assert fig(hit, "member_age") == age_on(fixture_reference.members[ln.member_id].birth_date, ln.dos)


def test_ac_r8_4_age_on_dos_not_as_of(fixture_config, fixture_reference):
    """AC-R8-4: the near-miss member is at max age on the DOS though older today; R8 does not fire."""
    hits = evaluate_file(fixture_config, fixture_reference, "claims_r8_near_miss.csv", "R8_AGE_SEX_MISMATCH")
    assert hits["C-181006"] is None and hits["C-181002"] is None
