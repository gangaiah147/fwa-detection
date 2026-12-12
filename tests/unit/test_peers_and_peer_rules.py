"""Peer statistics and peer rules R3, R7, P1 (spec 001 T051, T051a to c: AC-004-1 to AC-004-3, AC-R3-1 to
AC-R3-4, AC-R7-1 to AC-R7-3, AC-P1-1 to AC-P1-3).

Populations are tests/fixtures/claims_r3_r7_hit.csv and claims_p1_hit.csv. The expected outlier provider and
the P1 oracle come from build_fixtures.py and generate.py (plan.md section 5 definitions), never copied numbers.
Expected to FAIL until src/fwa_agent/peers.py and the peer rules exist.
"""

from __future__ import annotations

import dataclasses
import statistics
from pathlib import Path

import build_fixtures as bf
import pytest
from fwa_test_support import group_by_claim, read_claim_lines, read_rows

from fwa_agent import generate as gen
from fwa_agent.models import FeatureStatus, PeerComparison, PeerStatus, RuleHit

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
R3 = "R3_EM_UPCODING"
R7 = "R7_MODIFIER_OVERUSE"
P1 = "P1_EXCESS_UNITS"


def peer_stats(population, reference, config):
    from fwa_agent.peers import PeerStats

    return PeerStats.build(population, reference, config)


def make_env(config, reference, population):
    from fwa_agent.rules.base import RuleEnv

    return RuleEnv(config=config, reference=reference, population=population,
                   peers=peer_stats(population, reference, config))


def rule_by_id(config, rule_id):
    from fwa_agent import rules

    return next(r for r in rules.enabled_rules(config) if r.RULE_ID == rule_id)


def run_rule(config, reference, population, rule_id) -> dict[str, RuleHit | None]:
    env = make_env(config, reference, population)
    rule = rule_by_id(config, rule_id)
    return {cid: rule.evaluate(claim, env) for cid, claim in group_by_claim(population).items()}


@pytest.fixture(scope="module")
def em_population():
    return read_claim_lines(FIXTURES / "claims_r3_r7_hit.csv")


@pytest.fixture(scope="module")
def p1_population():
    return read_claim_lines(FIXTURES / "claims_p1_hit.csv")


@pytest.fixture(scope="module")
def em_outlier(config) -> str:
    return bf.em_provider_ids(config)[0]


@pytest.fixture(scope="module")
def p1_outlier(config) -> str:
    return bf.units_provider_ids(config)[0]


def watched_modifier(config) -> str:
    mods = config["rules"][R7]["modifiers"]
    return "25" if "25" in mods else mods[0]


def drop_provider(reference, population, provider_id):
    ref = dataclasses.replace(reference, providers={p: s for p, s in reference.providers.items() if p != provider_id})
    return ref, [ln for ln in population if ln.provider_id != provider_id]


# ---------------------------------------------------------------------------- AC-004-1 peer group size


def test_ac_004_1_exactly_min_group_size_peers_ok(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-004-1 boundary: exactly peer.min_group_size peers (fixture design) gives status OK."""
    min_group = fixture_config["peer"]["min_group_size"]
    comp = peer_stats(em_population, fixture_reference, fixture_config).comparison(em_outlier)
    assert isinstance(comp, PeerComparison)
    assert comp.status == PeerStatus.OK
    assert comp.peer_group_size == min_group
    assert comp.specialty == fixture_reference.providers[em_outlier]
    assert comp.provider_id == em_outlier


def test_ac_004_1_one_fewer_peer_insufficient(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-004-1: with min_group_size - 1 peers (just below) status is INSUFFICIENT_PEERS and features empty."""
    last = bf.em_provider_ids(fixture_config)[-1]
    ref, pop = drop_provider(fixture_reference, em_population, last)
    comp = peer_stats(pop, ref, fixture_config).comparison(em_outlier)
    assert comp.status == PeerStatus.INSUFFICIENT_PEERS
    assert comp.features == {}


def test_ac_004_1_insufficient_peers_skips_peer_rules(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-004-1: with too few peers neither R3 nor R7 fires on the outlier's claims."""
    last = bf.em_provider_ids(fixture_config)[-1]
    ref, pop = drop_provider(fixture_reference, em_population, last)
    for rule_id in (R3, R7):
        hits = run_rule(fixture_config, ref, pop, rule_id)
        assert all(h is None for h in hits.values()), rule_id


def test_ac_004_1_small_specialty_insufficient(fixture_config, fixture_reference):
    """AC-004-1: a specialty with <= min_group_size providers in total gives INSUFFICIENT_PEERS."""
    min_group = fixture_config["peer"]["min_group_size"]
    pop = read_claim_lines(FIXTURES / "claims_r2_hit.csv")
    provider = pop[0].provider_id
    size = sum(1 for s in fixture_reference.providers.values() if s == fixture_reference.providers[provider])
    assert size <= min_group, "precondition: fixture specialty is small"
    comp = peer_stats(pop, fixture_reference, fixture_config).comparison(provider)
    assert comp.status == PeerStatus.INSUFFICIENT_PEERS


def test_ac_004_1_empty_population(fixture_config, fixture_reference, em_outlier):
    """AC-004-1 edge (empty input): no population lines gives INSUFFICIENT_PEERS, not an error."""
    comp = peer_stats([], fixture_reference, fixture_config).comparison(em_outlier)
    assert comp.status == PeerStatus.INSUFFICIENT_PEERS


# ---------------------------------------------------------------------------- AC-004-2 features


def test_ac_004_2_feature_names(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-004-2: every provider feature is present: em_high_share, mod_rate_<m>, mean_units,
    visits_per_member, mean_billed."""
    comp = peer_stats(em_population, fixture_reference, fixture_config).comparison(em_outlier)
    expected = {"em_high_share", "mean_units", "visits_per_member", "mean_billed"}
    expected |= {f"mod_rate_{m}" for m in fixture_config["rules"][R7]["modifiers"]}
    assert set(comp.features) == expected


def test_ac_004_2_em_high_share_figures(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-004-2: em_high_share carries value, peer mean, population std (ddof 0) and leave-one-out z."""
    r3 = fixture_config["rules"][R3]
    share = {}
    for p in {ln.provider_id for ln in em_population}:
        ls = [ln for ln in em_population if ln.provider_id == p]
        share[p] = sum(ln.cpt in r3["high_level_codes"] for ln in ls) / sum(ln.cpt in r3["em_codes"] for ln in ls)
    peers = [v for p, v in share.items() if p != em_outlier]
    feat = peer_stats(em_population, fixture_reference, fixture_config).comparison(em_outlier).features["em_high_share"]
    assert feat.status == FeatureStatus.OK
    assert feat.value == pytest.approx(share[em_outlier])
    assert feat.peer_mean == pytest.approx(statistics.fmean(peers))
    assert feat.peer_std == pytest.approx(statistics.pstdev(peers))
    assert feat.z == pytest.approx(bf.loo_z(share, em_outlier))


def test_ac_004_2_provider_z_matches_comparison(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-004-2: provider_z(provider, feature) equals the comparison's z."""
    stats = peer_stats(em_population, fixture_reference, fixture_config)
    z = stats.provider_z(em_outlier, "em_high_share")
    assert z == pytest.approx(stats.comparison(em_outlier).features["em_high_share"].z)
    assert z >= fixture_config["rules"][R3]["z_threshold"]


# ---------------------------------------------------------------------------- AC-004-3 zero variance


def test_ac_004_3_zero_variance_feature(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-004-3: every line has units 1, so mean_units has peer std 0: z null and status ZERO_VARIANCE."""
    assert {ln.units for ln in em_population} == {1}, "precondition"
    stats = peer_stats(em_population, fixture_reference, fixture_config)
    feat = stats.comparison(em_outlier).features["mean_units"]
    assert feat.status == FeatureStatus.ZERO_VARIANCE
    assert feat.z is None
    assert stats.provider_z(em_outlier, "mean_units") is None


def test_ac_004_3_zero_variance_modifier_no_r7(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-004-3: a watched modifier nobody uses has ZERO_VARIANCE, and R7 never names it."""
    used = {ln.modifier for ln in em_population}
    unused = [m for m in fixture_config["rules"][R7]["modifiers"] if m not in used]
    if not unused:
        pytest.skip("every watched modifier is used in the fixture")
    comp = peer_stats(em_population, fixture_reference, fixture_config).comparison(em_outlier)
    for m in unused:
        assert comp.features[f"mod_rate_{m}"].status == FeatureStatus.ZERO_VARIANCE
        assert comp.features[f"mod_rate_{m}"].z is None
    for hit in run_rule(fixture_config, fixture_reference, em_population, R7).values():
        if hit is not None:
            assert all(str(hit.figures).count(f"'{m}'") == 0 for m in unused)


def test_ac_004_3_zero_variance_units_no_p1(fixture_config, fixture_reference, em_population):
    """AC-004-3: with zero-variance units no P1 units hit fires on the E/M population."""
    for hit in run_rule(fixture_config, fixture_reference, em_population, P1).values():
        assert hit is None or "units" not in hit.figures


# ---------------------------------------------------------------------------- R3


def test_ac_r3_1_outlier_high_level_lines_fire(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-R3-1: R3 fires on the outlier's claims whose line is a high-level code, with share, peer mean, z."""
    high = set(fixture_config["rules"][R3]["high_level_codes"])
    thr = fixture_config["rules"][R3]["z_threshold"]
    hits = run_rule(fixture_config, fixture_reference, em_population, R3)
    expected = {ln.claim_id for ln in em_population if ln.provider_id == em_outlier and ln.cpt in high}
    assert expected
    assert {c for c, h in hits.items() if h is not None} == expected
    for cid in expected:
        hit = hits[cid]
        assert hit.requirement_id == "FR-R3"
        assert {"provider_share", "peer_mean_share", "z"} <= set(hit.figures)
        assert hit.figures["z"] >= thr
        assert hit.threshold_key == f"rules.{R3}.z_threshold" and hit.threshold_value == thr
        assert list(hit.line_nos) == [1]


def test_ac_r3_4_outlier_low_level_claim_no_hit(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-R3-4: an outlier's claim with no high-level code does not fire R3."""
    high = set(fixture_config["rules"][R3]["high_level_codes"])
    low = [ln.claim_id for ln in em_population if ln.provider_id == em_outlier and ln.cpt not in high]
    assert low
    hits = run_rule(fixture_config, fixture_reference, em_population, R3)
    assert all(hits[c] is None for c in low)


def test_ac_r3_2_threshold_from_config(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-R3-2 / AC-003-3: raising z_threshold just above the outlier's z stops R3 firing."""
    import copy

    z = peer_stats(em_population, fixture_reference, fixture_config).provider_z(em_outlier, "em_high_share")
    cfg = copy.deepcopy(fixture_config)
    cfg["rules"][R3]["z_threshold"] = z + 1e-6
    assert all(h is None for h in run_rule(cfg, fixture_reference, em_population, R3).values())
    cfg["rules"][R3]["z_threshold"] = z  # exactly at threshold fires (at or above)
    assert any(h is not None for h in run_rule(cfg, fixture_reference, em_population, R3).values())


def test_ac_r3_3_low_volume(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-R3-3: with min_em_lines - 1 E/M lines the outlier's feature is LOW_VOLUME and R3 does not fire."""
    keep = fixture_config["rules"][R3]["min_em_lines"] - 1
    own = [ln for ln in em_population if ln.provider_id == em_outlier][:keep]
    pop = own + [ln for ln in em_population if ln.provider_id != em_outlier]
    comp = peer_stats(pop, fixture_reference, fixture_config).comparison(em_outlier)
    assert comp.features["em_high_share"].status == FeatureStatus.LOW_VOLUME
    assert all(h is None for h in run_rule(fixture_config, fixture_reference, pop, R3).values())


def test_ac_r3_peers_do_not_fire(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-R3-2 negative: no peer provider's claim fires R3."""
    hits = run_rule(fixture_config, fixture_reference, em_population, R3)
    by_claim = {ln.claim_id: ln.provider_id for ln in em_population}
    assert all(by_claim[c] == em_outlier for c, h in hits.items() if h is not None)


# ---------------------------------------------------------------------------- R7


def test_ac_r7_1_outlier_modifier_lines_fire(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-R7-1: R7 fires on the outlier's lines carrying the over-used modifier, with modifier, rates and z."""
    mod = watched_modifier(fixture_config)
    thr = fixture_config["rules"][R7]["z_threshold"]
    hits = run_rule(fixture_config, fixture_reference, em_population, R7)
    expected = {ln.claim_id for ln in em_population if ln.provider_id == em_outlier and ln.modifier == mod}
    assert expected
    assert {c for c, h in hits.items() if h is not None} == expected
    for cid in expected:
        hit = hits[cid]
        assert hit.requirement_id == "FR-R7"
        assert mod in str(hit.figures)
        assert hit.threshold_key == f"rules.{R7}.z_threshold" and hit.threshold_value == thr


def test_ac_r7_2_outlier_line_without_modifier_no_hit(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-R7-1 negative: an outlier's line without the modifier does not fire R7."""
    mod = watched_modifier(fixture_config)
    plain = [ln.claim_id for ln in em_population if ln.provider_id == em_outlier and ln.modifier != mod]
    assert plain
    hits = run_rule(fixture_config, fixture_reference, em_population, R7)
    assert all(hits[c] is None for c in plain)


def test_ac_r7_2_low_volume(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-R7-1 volume minimum: with min_lines - 1 lines the outlier does not fire R7."""
    keep = fixture_config["rules"][R7]["min_lines"] - 1
    own = [ln for ln in em_population if ln.provider_id == em_outlier][:keep]
    pop = own + [ln for ln in em_population if ln.provider_id != em_outlier]
    assert all(h is None for h in run_rule(fixture_config, fixture_reference, pop, R7).values())


def test_ac_r7_3_two_modifiers_one_hit(fixture_config, fixture_reference, em_population, em_outlier):
    """AC-R7-3: when both modifiers are over threshold, one R7 hit lists both modifiers."""
    mods = fixture_config["rules"][R7]["modifiers"]
    if len(mods) < 2:
        pytest.skip("config watches fewer than two modifiers")
    first, second = mods[0], mods[1]
    # Mirror the fixture's first-modifier pattern onto the second modifier with a second line per claim.
    extra = [dataclasses.replace(ln, line_no=2, cpt="36415", modifier=second)
             for ln in em_population if ln.modifier == first]
    pop = em_population + extra
    claim_id = next(ln.claim_id for ln in extra if ln.provider_id == em_outlier)
    hits = run_rule(fixture_config, fixture_reference, pop, R7)
    hit = hits[claim_id]
    assert hit is not None
    text = str(hit.figures)
    assert first in text and second in text
    assert sorted(hit.line_nos) == [1, 2]


# ---------------------------------------------------------------------------- P1


def p1_oracle(config, reference, population) -> dict[str, set[str]]:
    """{'units': claim_ids, 'frequency': claim_ids} at or above threshold per generate.py definitions."""
    p1 = config["rules"][P1]
    mg = config["peer"]["min_group_size"]
    rows = [{"claim_id": ln.claim_id, "member_id": ln.member_id, "provider_id": ln.provider_id, "dos": ln.dos.isoformat(),
                 "cpt": ln.cpt, "units": ln.units} for ln in population]
    spec = reference.providers
    uz = gen._line_z(rows, lambda i: rows[i]["units"], p1["min_lines"], mg,
                     key=lambda r: (spec[r["provider_id"]], r["cpt"]))
    counts = gen._visit_counts(rows, p1["frequency_window_days"])
    fz = gen._line_z(rows, lambda i: counts[i], p1["min_lines"], mg, key=lambda r: spec[r["provider_id"]])
    return {
        "units": {rows[i]["claim_id"] for i in range(len(rows)) if uz[i] is not None and uz[i] >= p1["units_z_threshold"]},
        "frequency": {rows[i]["claim_id"] for i in range(len(rows))
                      if fz[i] is not None and fz[i] >= p1["frequency_z_threshold"]},
    }


def test_ac_p1_1_units_hit(fixture_config, fixture_reference, p1_population, p1_outlier):
    """AC-P1-1: the units-outlier line fires P1 with cpt, units, peer_mean_units and z."""
    oracle = p1_oracle(fixture_config, fixture_reference, p1_population)
    assert oracle["units"], "precondition: fixture has a units outlier"
    hits = run_rule(fixture_config, fixture_reference, p1_population, P1)
    for cid in oracle["units"]:
        hit = hits[cid]
        assert hit is not None
        assert {"cpt", "units", "peer_mean_units", "z"} <= set(hit.figures)
        assert hit.figures["z"] >= fixture_config["rules"][P1]["units_z_threshold"]
        assert hit.threshold_key == f"rules.{P1}.units_z_threshold"


def test_ac_p1_2_frequency_hit(fixture_config, fixture_reference, p1_population):
    """AC-P1-2: the frequency-outlier line fires P1 with visits_in_window, peer_mean_visits and z."""
    oracle = p1_oracle(fixture_config, fixture_reference, p1_population)
    assert oracle["frequency"], "precondition: fixture has a frequency outlier"
    hits = run_rule(fixture_config, fixture_reference, p1_population, P1)
    for cid in oracle["frequency"]:
        hit = hits[cid]
        assert hit is not None
        assert {"visits_in_window", "peer_mean_visits", "z"} <= set(hit.figures)
        assert hit.threshold_key == f"rules.{P1}.frequency_z_threshold"


def test_ac_p1_3_only_oracle_claims_fire(fixture_config, fixture_reference, p1_population, p1_outlier):
    """AC-P1-3: claims below both thresholds (every peer claim and the outlier's ordinary claims) do not fire."""
    oracle = p1_oracle(fixture_config, fixture_reference, p1_population)
    hits = run_rule(fixture_config, fixture_reference, p1_population, P1)
    fired = {c for c, h in hits.items() if h is not None}
    assert fired == oracle["units"] | oracle["frequency"]
    by_claim = {ln.claim_id: ln.provider_id for ln in p1_population}
    assert {by_claim[c] for c in fired} == {p1_outlier}


def test_ac_p1_1_units_z_function(fixture_config, fixture_reference, p1_population):
    """AC-P1-1: PeerStats.units_z(line) is at or above the threshold for the units outlier line."""
    oracle = p1_oracle(fixture_config, fixture_reference, p1_population)
    stats = peer_stats(p1_population, fixture_reference, fixture_config)
    line = next(ln for ln in p1_population if ln.claim_id in oracle["units"])
    assert stats.units_z(line) >= fixture_config["rules"][P1]["units_z_threshold"]
    ordinary = next(ln for ln in p1_population if ln.claim_id not in oracle["units"] | oracle["frequency"])
    z = stats.units_z(ordinary)
    assert z is None or z < fixture_config["rules"][P1]["units_z_threshold"]


def test_ac_p1_2_frequency_z_function(fixture_config, fixture_reference, p1_population):
    """AC-P1-2: PeerStats.frequency_z(line) is at or above the threshold for the frequency outlier line."""
    oracle = p1_oracle(fixture_config, fixture_reference, p1_population)
    stats = peer_stats(p1_population, fixture_reference, fixture_config)
    line = next(ln for ln in p1_population if ln.claim_id in oracle["frequency"])
    assert stats.frequency_z(line) >= fixture_config["rules"][P1]["frequency_z_threshold"]


def test_fixture_rows_match_claim_lines():
    """Sanity: the fixture CSVs parse to as many ClaimLine objects as rows (no silent drops)."""
    for name in ("claims_r3_r7_hit.csv", "claims_p1_hit.csv"):
        assert len(read_claim_lines(FIXTURES / name)) == len(read_rows(FIXTURES / name))


# ---------------------------------------------------------------------------- review regression: unrounded z


def unrounded_units_z(config, reference, population) -> dict[tuple[str, int], float]:
    """Unrounded units z per (claim_id, line_no), per generate.py `_line_z` (the plan.md section 5 oracle)."""
    p1 = config["rules"][P1]
    rows = [{"claim_id": ln.claim_id, "member_id": ln.member_id, "provider_id": ln.provider_id,
             "dos": ln.dos.isoformat(), "cpt": ln.cpt, "units": ln.units} for ln in population]
    spec = reference.providers
    uz = gen._line_z(rows, lambda i: rows[i]["units"], p1["min_lines"], config["peer"]["min_group_size"],
                     key=lambda r: (spec[r["provider_id"]], r["cpt"]))
    return {(ln.claim_id, ln.line_no): z for ln, z in zip(population, uz, strict=True) if z is not None}


def rounds_up_line(config, reference, population):
    """A positive-z line whose 4-dp rounded z is strictly above its unrounded z (so rounding can cross a
    threshold set at the rounded value). Returns (line, unrounded z, threshold) with threshold = round(z, 4)."""
    zs = unrounded_units_z(config, reference, population)
    freq = p1_oracle(config, reference, population)["frequency"]
    for ln in population:
        z = zs.get((ln.claim_id, ln.line_no))
        if z is None or z <= 0 or ln.claim_id in freq:
            continue
        threshold = round(z, 4)
        if threshold > z:
            return ln, z, threshold
    pytest.skip("fixture has no positive units z that rounds up at 4 dp")


def test_ac_p1_3_units_z_just_below_threshold_does_not_fire(fixture_config, fixture_reference, p1_population):
    """AC-P1-1 / AC-P1-3: the threshold comparison uses the unrounded z. With units_z_threshold set to the
    4-dp rounding of a line's z (the real z is just below it, by under 0.00005), P1 does not fire on that line."""
    line, z, threshold = rounds_up_line(fixture_config, fixture_reference, p1_population)
    cfg = {**fixture_config, "rules": {**fixture_config["rules"],
                                       P1: {**fixture_config["rules"][P1], "units_z_threshold": threshold}}}
    assert z < threshold <= z + 0.00005, "precondition: real z is just below the threshold"

    hits = run_rule(cfg, fixture_reference, p1_population, P1)
    assert hits[line.claim_id] is None, (
        f"P1 fired on {line.claim_id} line {line.line_no}: unrounded z {z!r} < units_z_threshold {threshold!r}")
    oracle = p1_oracle(cfg, fixture_reference, p1_population)
    assert {c for c, h in hits.items() if h is not None} == oracle["units"] | oracle["frequency"]


def test_ac_p1_1_units_z_just_above_threshold_fires(fixture_config, fixture_reference, p1_population):
    """AC-P1-1: the same line fires when units_z_threshold is one 4-dp step below its rounded z (real z above)."""
    line, z, threshold = rounds_up_line(fixture_config, fixture_reference, p1_population)
    lower = round(threshold - 0.0001, 4)
    cfg = {**fixture_config, "rules": {**fixture_config["rules"],
                                       P1: {**fixture_config["rules"][P1], "units_z_threshold": lower}}}
    assert z >= lower, "precondition: real z is at or above the lowered threshold"
    hits = run_rule(cfg, fixture_reference, p1_population, P1)
    assert hits[line.claim_id] is not None
