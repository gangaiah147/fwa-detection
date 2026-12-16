"""Steps 6 to 8: risk score, classify, explain (spec 001 T053 to T055: AC-006-1 to AC-006-4, AC-007-1 to
AC-007-5, AC-CAT-1 to AC-CAT-3, AC-008-1 to AC-008-3, AC-003-1).

Bands, weights and anomaly settings are read from config. Where a formula needs an exact probe (half-up
rounding), a config copy changes only the anomaly scale, never a band. Expected to FAIL until scoring.py,
classify.py and explain.py exist.
"""

from __future__ import annotations

import copy
import itertools
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from fwa_agent.models import AnomalyResult, Category, Decision, RuleHit, ScoreBreakdown

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "thresholds.json"
RULE_IDS = sorted(json.loads(CONFIG_FILE.read_text(encoding="utf-8"))["risk_score"]["rule_weights"])
BANNED_SUMMARY_WORDS = ("approved", "clean claim", "valid claim")
NO_ANOMALY = AnomalyResult(percentile=0.0, is_outlier=False)


def score(rules_fired, anomaly, config):
    from fwa_agent.scoring import score as fn

    return fn(rules_fired, anomaly, config)


def classify(risk_score, rules_fired, config):
    from fwa_agent.classify import classify as fn

    return fn(risk_score, rules_fired, config)


def half_up(x: float) -> int:
    return int(Decimal(str(x)).quantize(Decimal(0), rounding=ROUND_HALF_UP))


def weights(config) -> dict[str, int]:
    return config["risk_score"]["rule_weights"]


def anomaly_points(config, p: float) -> float:
    a = config["anomaly"]
    return config["risk_score"]["anomaly_weight"] * (p - a["min_signal"]) / (1 - a["min_signal"])


def p_for_points(config, points: float) -> float:
    a = config["anomaly"]
    return a["min_signal"] + points / config["risk_score"]["anomaly_weight"] * (1 - a["min_signal"])


def category_of(config, rule_id) -> str:
    return next(c for c, ids in config["category_map"].items() if rule_id in ids)


# ---------------------------------------------------------------------------- AC-006 score


@pytest.mark.parametrize("p, outlier", [(0.0, False), (1.0, False), (0.5, True), (1.0, True)])
def test_ac_006_1_integer_in_range_no_rules(config, p, outlier):
    """AC-006-1: risk score is an int in [0, 100] with no rules fired."""
    s, bd = score([], AnomalyResult(p, outlier), config)
    assert type(s) is int and 0 <= s <= 100
    assert isinstance(bd, ScoreBreakdown)


@pytest.mark.parametrize("rule_id", RULE_IDS)
def test_ac_006_3_single_rule_score(config, rule_id):
    """AC-006-3: one rule fired, no anomaly: score = max(weight, bands.medium) capped at 100; rule_points = weight."""
    w = weights(config)[rule_id]
    medium = config["bands"]["medium"]
    s, bd = score([rule_id], NO_ANOMALY, config)
    assert s == min(100, max(half_up(w), medium))
    assert bd.rule_points == w
    assert bd.anomaly_points == 0
    assert bd.floor_applied is (w < medium)


def test_ac_006_3_rule_floor_applied(config):
    """AC-006-3 / AC-006-4: a rule below bands.medium is raised to bands.medium and floor_applied is true."""
    medium = config["bands"]["medium"]
    low = [r for r, w in weights(config).items() if w < medium]
    if not low:
        pytest.skip("no rule weight below bands.medium in config")
    s, bd = score([low[0]], NO_ANOMALY, config)
    assert s == medium and bd.floor_applied is True


def test_ac_006_3_no_floor_at_or_above_medium(config):
    """AC-006-3: a rule at or above bands.medium keeps its weight and floor_applied is false."""
    medium = config["bands"]["medium"]
    hi = [r for r, w in weights(config).items() if w >= medium]
    if not hi:
        pytest.skip("no rule weight at or above bands.medium")
    s, bd = score([hi[0]], NO_ANOMALY, config)
    assert s == min(100, weights(config)[hi[0]]) and bd.floor_applied is False


def test_ac_006_3_distinct_rules_counted_once(config):
    """AC-006-3: rule_points sums weights of distinct rules; a repeated rule ID counts once."""
    r = min(weights(config))
    assert score([r, r], NO_ANOMALY, config) == score([r], NO_ANOMALY, config)


def test_ac_006_3_two_rules_sum(config):
    """AC-006-3: two rules give the sum of their weights (capped at 100, floored at medium)."""
    a, b = sorted(weights(config), key=lambda r: weights(config)[r])[:2]
    total = weights(config)[a] + weights(config)[b]
    s, bd = score([a, b], NO_ANOMALY, config)
    assert bd.rule_points == total
    assert s == min(100, max(total, config["bands"]["medium"]))


def test_ac_006_3_cap_at_100(config):
    """AC-006-3 / AC-006-1: all rules plus maximum anomaly is capped at 100."""
    assert sum(weights(config).values()) > 100, "precondition"
    s, bd = score(list(weights(config)), AnomalyResult(1.0, True), config)
    assert s == 100
    assert bd.rule_points == sum(weights(config).values())


def test_ac_006_3_anomaly_full_weight_at_top(config):
    """AC-006-3: percentile 1.0 with is_outlier gives anomaly_points == anomaly_weight."""
    r = min(weights(config), key=lambda x: weights(config)[x])
    s, bd = score([r], AnomalyResult(1.0, True), config)
    assert bd.anomaly_points == pytest.approx(config["risk_score"]["anomaly_weight"])
    assert s == min(100, half_up(weights(config)[r] + config["risk_score"]["anomaly_weight"]))


def test_ac_006_3_anomaly_exactly_at_min_signal_zero_points(config):
    """AC-006-3 boundary: percentile exactly anomaly.min_signal gives 0 anomaly points."""
    r = min(weights(config))
    _, bd = score([r], AnomalyResult(config["anomaly"]["min_signal"], True), config)
    assert bd.anomaly_points == pytest.approx(0.0)


def test_ac_006_3_anomaly_below_min_signal_zero_points(config):
    """AC-006-3: percentile just below min_signal gives 0 points (no negative points)."""
    r = min(weights(config))
    _, bd = score([r], AnomalyResult(config["anomaly"]["min_signal"] - 0.01, True), config)
    assert bd.anomaly_points == 0


def test_ac_006_3_anomaly_needs_is_outlier(config):
    """AC-006-3: a top percentile without is_outlier gives 0 anomaly points."""
    r = min(weights(config))
    _, bd = score([r], AnomalyResult(1.0, False), config)
    assert bd.anomaly_points == 0


def test_ac_006_3_anomaly_linear_scale(config):
    """AC-006-3: anomaly points scale linearly above min_signal (midpoint gives half the weight)."""
    r = max(weights(config), key=lambda x: weights(config)[x])
    p = (config["anomaly"]["min_signal"] + 1.0) / 2
    _, bd = score([r], AnomalyResult(p, True), config)
    assert bd.anomaly_points == pytest.approx(anomaly_points(config, p))


def test_ac_006_3_half_up_rounding(config):
    """AC-006-3: x.5 rounds up (plan.md: not banker's rounding). Probe config: anomaly scale 1 point, no min."""
    medium, high = config["bands"]["medium"], config["bands"]["high"]
    even = [r for r, w in weights(config).items() if w % 2 == 0 and medium <= w < 99]
    if not even:
        pytest.skip("no even rule weight between bands.medium and 99")
    cfg = copy.deepcopy(config)
    cfg["anomaly"]["min_signal"] = 0.0
    cfg["risk_score"]["anomaly_weight"] = 1
    assert cfg["risk_score"]["anomaly_weight"] < high
    w = weights(cfg)[even[0]]
    s, _ = score([even[0]], AnomalyResult(0.5, True), cfg)
    assert s == w + 1  # round(w + 0.5) would give w for even w


def test_ac_006_2_no_rule_low_anomaly_suppressed(config):
    """AC-006-2: no rule and anomaly points just below bands.medium: score 0, anomaly_suppressed true."""
    medium = config["bands"]["medium"]
    if config["risk_score"]["anomaly_weight"] < medium:
        pytest.skip("anomaly alone can never reach medium")
    p = p_for_points(config, medium - 1)
    s, bd = score([], AnomalyResult(p, True), config)
    assert s == 0
    assert bd.anomaly_suppressed is True
    assert bd.anomaly_points == 0


def test_ac_006_2_no_rule_no_anomaly_zero(config):
    """AC-006-2: no rule and no anomaly gives score 0 and no floor."""
    s, bd = score([], NO_ANOMALY, config)
    assert s == 0 and bd.floor_applied is False and bd.rule_points == 0 and bd.anomaly_points == 0


def test_ac_006_2_no_rule_anomaly_at_medium_kept(config):
    """AC-006-2 / AC-006-3: no rule and anomaly points at or above bands.medium are kept, not suppressed."""
    if config["risk_score"]["anomaly_weight"] < config["bands"]["medium"]:
        pytest.skip("anomaly alone can never reach medium")
    s, bd = score([], AnomalyResult(1.0, True), config)
    assert s == half_up(config["risk_score"]["anomaly_weight"])
    assert bd.anomaly_suppressed is False
    assert bd.anomaly_points == pytest.approx(config["risk_score"]["anomaly_weight"])


def test_ac_006_4_breakdown_fields(config):
    """AC-006-4: breakdown has rule_points, anomaly_points, floor_applied and anomaly_suppressed."""
    _, bd = score([min(weights(config))], AnomalyResult(1.0, True), config)
    d = bd.to_dict()
    assert set(d) == {"rule_points", "anomaly_points", "floor_applied", "anomaly_suppressed"}
    assert isinstance(d["floor_applied"], bool) and isinstance(d["anomaly_suppressed"], bool)


def test_ac_006_2_rules_fired_never_suppress(config):
    """AC-006-2: suppression applies only when no rule fires; with a rule, small anomaly points are kept."""
    r = min(weights(config))
    p = p_for_points(config, 1)
    _, bd = score([r], AnomalyResult(p, True), config)
    assert bd.anomaly_suppressed is False
    assert bd.anomaly_points == pytest.approx(1, abs=1e-6)


# ---------------------------------------------------------------------------- AC-007 bands


def any_rule(config) -> str:
    return min(weights(config))


def test_ac_007_1_high_band_at_threshold(config):
    """AC-007-1: risk_score exactly bands.high is HIGH_RISK_INVESTIGATE."""
    d, _ = classify(config["bands"]["high"], [any_rule(config)], config)
    assert d == Decision.HIGH_RISK_INVESTIGATE


def test_ac_007_1_high_band_above(config):
    """AC-007-1: bands.high + 1 and 100 are HIGH."""
    for s in (config["bands"]["high"] + 1, 100):
        assert classify(s, [any_rule(config)], config)[0] == Decision.HIGH_RISK_INVESTIGATE


def test_ac_007_2_just_below_high_is_medium(config):
    """AC-007-2: bands.high - 1 is MEDIUM_RISK_REVIEW."""
    assert classify(config["bands"]["high"] - 1, [any_rule(config)], config)[0] == Decision.MEDIUM_RISK_REVIEW


def test_ac_007_2_medium_at_threshold(config):
    """AC-007-2: exactly bands.medium is MEDIUM_RISK_REVIEW."""
    assert classify(config["bands"]["medium"], [any_rule(config)], config)[0] == Decision.MEDIUM_RISK_REVIEW


def test_ac_007_3_below_medium_is_low(config):
    """AC-007-3: bands.medium - 1 and 0 with no rule are LOW_RISK_CLEAN."""
    for s in (config["bands"]["medium"] - 1, 0):
        assert classify(s, [], config)[0] == Decision.LOW_RISK_CLEAN


@pytest.mark.parametrize("p", [0.0, 0.5, 0.95, 1.0])
def test_ac_007_4_any_rule_never_low(config, p):
    """AC-007-4: with any single rule fired, score then classify never gives LOW."""
    for r in weights(config):
        s, _ = score([r], AnomalyResult(p, True), config)
        assert classify(s, [r], config)[0] != Decision.LOW_RISK_CLEAN, r


def test_ac_007_5_anomaly_alone_never_high(config):
    """AC-007-5: no rule fired, any percentile with is_outlier: never HIGH_RISK_INVESTIGATE."""
    for i in range(101):
        s, _ = score([], AnomalyResult(i / 100, True), config)
        assert classify(s, [], config)[0] != Decision.HIGH_RISK_INVESTIGATE


def test_ac_007_low_score_zero(config):
    """Article I / AC-006-2: every LOW result from score() has risk score 0."""
    for i in range(101):
        s, _ = score([], AnomalyResult(i / 100, True), config)
        if classify(s, [], config)[0] == Decision.LOW_RISK_CLEAN:
            assert s == 0


# ---------------------------------------------------------------------------- AC-CAT


@pytest.mark.parametrize("rule_id", RULE_IDS)
def test_ac_cat_1_single_rule_category(config, rule_id):
    """AC-CAT-1: one rule fired gives that rule's category from config category_map."""
    s, _ = score([rule_id], NO_ANOMALY, config)
    _, cat = classify(s, [rule_id], config)
    assert cat == Category(category_of(config, rule_id))


def test_ac_cat_1_precedence_across_categories(config):
    """AC-CAT-1: rules from several categories give the first category in category_precedence."""
    prec = config["category_precedence"]
    cmap = config["category_map"]
    for a, b in itertools.combinations(prec, 2):
        rules = [cmap[a][0], cmap[b][0]]
        for order in (rules, rules[::-1]):
            s, _ = score(order, NO_ANOMALY, config)
            assert classify(s, order, config)[1] == Category(a)


def test_ac_cat_1_precedence_read_from_config(config):
    """AC-CAT-1 / AC-NFR-003-1: reversing category_precedence in config reverses the winner."""
    cfg = copy.deepcopy(config)
    cfg["category_precedence"] = list(reversed(config["category_precedence"]))
    first, last = config["category_precedence"][0], config["category_precedence"][-1]
    rules = [config["category_map"][first][0], config["category_map"][last][0]]
    s, _ = score(rules, NO_ANOMALY, cfg)
    assert classify(s, rules, cfg)[1] == Category(last)


def test_ac_cat_2_anomaly_only_medium(config):
    """AC-CAT-2: no rule fired, anomaly raises to MEDIUM: UNCLASSIFIED_ANOMALY."""
    if config["risk_score"]["anomaly_weight"] < config["bands"]["medium"]:
        pytest.skip("anomaly alone can never reach medium")
    s, _ = score([], AnomalyResult(1.0, True), config)
    d, cat = classify(s, [], config)
    assert d == Decision.MEDIUM_RISK_REVIEW
    assert cat == Category.UNCLASSIFIED_ANOMALY


def test_ac_cat_3_low_is_none(config):
    """AC-CAT-3: LOW_RISK_CLEAN gives likely_category NONE."""
    d, cat = classify(0, [], config)
    assert d == Decision.LOW_RISK_CLEAN and cat == Category.NONE


# ---------------------------------------------------------------------------- AC-008 explain


def r3_hit(config) -> RuleHit:
    thr = config["rules"]["R3_EM_UPCODING"]["z_threshold"]
    return RuleHit(rule_id="R3_EM_UPCODING", requirement_id="FR-R3", rule_version="1.0.0", claim_id="C-010423",
                   line_nos=(1,), figures={"provider_share": 0.62, "peer_mean_share": 0.18, "z": 4.1},
                   threshold_key="rules.R3_EM_UPCODING.z_threshold", threshold_value=thr, amount_at_risk=287.5)


def r5_hit(config) -> RuleHit:
    # Since spec 006 exclusion_list names the database table, not a CSV path.
    table = config["rules"]["R5_EXCLUDED_PROVIDER"]["exclusion_list"]
    return RuleHit(rule_id="R5_EXCLUDED_PROVIDER", requirement_id="FR-R5", rule_version="1.0.0",
                   claim_id="C-010423", line_nos=(2,), figures={"exclusion_date": "2025-03-01", "dos": "2025-03-31"},
                   threshold_key="rules.R5_EXCLUDED_PROVIDER.exclusion_list",
                   threshold_value=table, amount_at_risk=125.0)


def number_forms(x: float) -> set[str]:
    forms = {f"{x}", f"{x:g}", f"{x:.1f}", f"{x:.2f}"}
    if 0 < abs(x) <= 1:
        forms |= {f"{x * 100:.0f}%", f"{x * 100:g}%"}
    return forms


def reason_for(hit):
    from fwa_agent.explain import reason_for as fn

    return fn(hit)


def summary(hits, anomaly, breakdown, amount, decision):
    from fwa_agent.explain import summary as fn

    return fn(hits, anomaly, breakdown, amount, decision)


def test_ac_003_2_reason_names_rule_figures_threshold(config):
    """AC-003-2 / AC-008-1: a reason names the rule, its figures and the threshold crossed, in one sentence."""
    hit = r3_hit(config)
    text = reason_for(hit)
    assert "R3_EM_UPCODING" in text
    assert any(f in text for f in number_forms(hit.threshold_value)), text
    for v in hit.figures.values():
        assert any(f in text for f in number_forms(v)), (v, text)
    assert text.strip().endswith(".")
    assert ". " not in text.strip()[:-1], f"reason should be one sentence: {text!r}"


def test_ac_003_2_reason_for_date_rule(config):
    """AC-003-2: a date-based reason (R5) names the rule and both dates."""
    text = reason_for(r5_hit(config))
    assert "R5_EXCLUDED_PROVIDER" in text and "2025-03-01" in text and "2025-03-31" in text


def test_ac_003_2_reason_deterministic(config):
    """AC-010-2: the same hit always gives the same reason."""
    assert reason_for(r3_hit(config)) == reason_for(r3_hit(config))


def filled(hit):
    import dataclasses

    return dataclasses.replace(hit, reason=reason_for(hit))


def test_ac_008_1_summary_order(config):
    """AC-008-1 / AC-003-1: summary is each hit's reason in order, then the anomaly statement, then the amount."""
    hits = [filled(r3_hit(config)), filled(r5_hit(config))]
    bd = ScoreBreakdown(rule_points=95, anomaly_points=42.0, floor_applied=False, anomaly_suppressed=False)
    text = summary(hits, AnomalyResult(0.992, True), bd, 412.5, Decision.HIGH_RISK_INVESTIGATE)
    i1, i2 = text.index(hits[0].reason), text.index(hits[1].reason)
    i3 = text.index("0.992")
    i4 = text.index("412.50")
    assert i1 < i2 < i3 < i4


def test_ac_008_3_anomaly_statement(config):
    """AC-008-3: when anomaly points contribute, the summary states the percentile and the points added."""
    bd = ScoreBreakdown(rule_points=25, anomaly_points=42.0, floor_applied=False, anomaly_suppressed=False)
    text = summary([filled(r3_hit(config))], AnomalyResult(0.992, True), bd, 287.5, Decision.MEDIUM_RISK_REVIEW)
    assert "0.992" in text and "42" in text


def test_ac_008_3_no_anomaly_statement_without_points(config):
    """AC-008-3 negative: with 0 anomaly points the percentile is not stated."""
    bd = ScoreBreakdown(rule_points=25, anomaly_points=0, floor_applied=True, anomaly_suppressed=False)
    text = summary([filled(r3_hit(config))], AnomalyResult(0.731, False), bd, 287.5, Decision.MEDIUM_RISK_REVIEW)
    assert "0.731" not in text


def test_ac_008_2_low_summary_no_signal():
    """AC-008-2: no rule and LOW: summary says no signal was found."""
    bd = ScoreBreakdown(rule_points=0, anomaly_points=0, floor_applied=False, anomaly_suppressed=True)
    text = summary([], NO_ANOMALY, bd, 0.0, Decision.LOW_RISK_CLEAN)
    assert "no signal" in text.lower()


@pytest.mark.parametrize("decision", list(Decision))
def test_ac_008_2_summary_never_uses_banned_words(config, decision):
    """AC-008-2 / Article I: no summary says "approved", "clean claim" or "valid claim"."""
    hits = [] if decision == Decision.LOW_RISK_CLEAN else [filled(r3_hit(config))]
    bd = ScoreBreakdown(rule_points=0 if not hits else 25, anomaly_points=0, floor_applied=bool(hits),
                        anomaly_suppressed=not hits)
    text = summary(hits, NO_ANOMALY, bd, 0.0 if not hits else 287.5, decision).lower()
    assert text
    for w in BANNED_SUMMARY_WORDS:
        assert w not in text


def test_ac_008_2_anomaly_only_summary_banned_words(config):
    """AC-008-2: an anomaly-only MEDIUM summary also avoids the banned words and states the percentile."""
    bd = ScoreBreakdown(rule_points=0, anomaly_points=50.0, floor_applied=False, anomaly_suppressed=False)
    text = summary([], AnomalyResult(1.0, True), bd, 0.0, Decision.MEDIUM_RISK_REVIEW)
    assert not any(w in text.lower() for w in BANNED_SUMMARY_WORDS)
    assert "1.0" in text or "1.00" in text or "100%" in text
