"""Step 5 anomaly model (spec 001 T052: FR-005, AC-005-1, AC-005-2, plan.md section 5).

Expected to FAIL until src/fwa_agent/anomaly.py exists.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from fwa_test_support import read_claim_lines

from fwa_agent.models import AnomalyResult

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"


def score_anomaly(population, reference, config):
    from fwa_agent.anomaly import score_anomaly as fn

    return fn(population, reference, config)


@pytest.fixture(scope="module")
def population():
    return read_claim_lines(FIXTURES / "claims_r3_r7_hit.csv") + read_claim_lines(FIXTURES / "claims_p1_hit.csv")


@pytest.fixture(scope="module")
def scores(population, fixture_reference, fixture_config):
    return score_anomaly(population, fixture_reference, fixture_config)


def test_ac_005_1_one_result_per_provider(scores, population):
    """AC-005-1: one AnomalyResult per provider in the scoring population, keyed by provider_id."""
    assert set(scores) == {ln.provider_id for ln in population}
    assert all(isinstance(r, AnomalyResult) for r in scores.values())


def test_ac_005_1_percentile_range(scores):
    """AC-005-1: every percentile is in [0, 1]; the most anomalous provider gets 1.0 and the least 0.0."""
    ps = [r.percentile for r in scores.values()]
    assert all(0.0 <= p <= 1.0 for p in ps)
    assert max(ps) == pytest.approx(1.0)
    assert min(ps) == pytest.approx(0.0)


def test_ac_005_1_is_outlier_is_bool(scores):
    """AC-005-1: is_outlier is a real bool for every provider."""
    assert all(type(r.is_outlier) is bool for r in scores.values())


def test_ac_005_1_percentile_is_rank_based(scores):
    """AC-005-1 / plan.md 5: percentiles are (rank - 1) / (n - 1), so they lie on that grid."""
    n = len(scores)
    for r in scores.values():
        assert (r.percentile * (n - 1)) == pytest.approx(round(r.percentile * (n - 1)), abs=1e-9)


def test_ac_005_2_deterministic(population, fixture_reference, fixture_config, scores):
    """AC-005-2: the same population and anomaly.random_state give the same percentiles and outlier calls."""
    again = score_anomaly(population, fixture_reference, fixture_config)
    assert again == scores


def test_ac_005_2_input_order_does_not_matter(population, fixture_reference, fixture_config, scores):
    """AC-005-2 / AC-010-2: the same set of lines in another order gives the same percentiles."""
    again = score_anomaly(list(reversed(population)), fixture_reference, fixture_config)
    assert {p: r.percentile for p, r in again.items()} == pytest.approx({p: r.percentile for p, r in scores.items()})


def test_ac_005_2_random_state_read_from_config(population, fixture_reference, fixture_config):
    """AC-005-2: random_state comes from config; any fixed value is reproducible."""
    cfg = copy.deepcopy(fixture_config)
    cfg["anomaly"]["random_state"] = fixture_config["anomaly"]["random_state"] + 1
    assert score_anomaly(population, fixture_reference, cfg) == score_anomaly(population, fixture_reference, cfg)


def test_ac_005_1_single_provider_gets_zero(fixture_reference, fixture_config):
    """plan.md 5 edge: a population with a single provider gives percentile 0."""
    pop = [ln for ln in read_claim_lines(FIXTURES / "claims_r3_r7_hit.csv") if ln.provider_id == "P-1001"]
    res = score_anomaly(pop, fixture_reference, fixture_config)
    assert list(res) == ["P-1001"]
    assert res["P-1001"].percentile == 0.0


def test_ac_005_1_empty_population(fixture_reference, fixture_config):
    """Edge (empty input): an empty population gives an empty result, not an error."""
    assert score_anomaly([], fixture_reference, fixture_config) == {}
