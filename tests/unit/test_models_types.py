"""Core types match data-model.md section 3 (task T022b).

Model names are looked up at call time so a missing type fails its own test.
Expected to FAIL until models.py is rewritten.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date
from pathlib import Path

import pytest

import fwa_agent.models as m

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def schema() -> dict:
    path = ROOT / "specs" / "001-fwa-detection-agent" / "contracts" / "agent-result.schema.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def field_names(cls) -> list[str]:
    return [f.name for f in dataclasses.fields(cls)]


# ---------------------------------------------------------------------------- enums

@pytest.mark.parametrize("enum_name, values", [
    ("Decision", {"HIGH_RISK_INVESTIGATE", "MEDIUM_RISK_REVIEW", "LOW_RISK_CLEAN"}),
    ("Category", {"FRAUD", "WASTE", "ABUSE", "UNCLASSIFIED_ANOMALY", "NONE"}),
    ("PeerStatus", {"OK", "INSUFFICIENT_PEERS"}),
    ("FeatureStatus", {"OK", "ZERO_VARIANCE", "LOW_VOLUME"}),
    ("InvestigatorDecision", {"CONFIRMED", "NOT_FRAUD", "NEEDS_MORE_INFO"}),
])
def test_t022b_enum_values(enum_name, values):
    """T022b / data-model 3, AC-004-1, AC-004-3, AC-011-2: enum values; each is a str Enum."""
    enum = getattr(m, enum_name)
    assert {e.value for e in enum} == values
    assert all(isinstance(e, str) for e in enum)


def test_t022b_enums_match_schema(schema):
    """T022b: Decision, Category, PeerStatus and FeatureStatus equal the contract enums."""
    props, defs = schema["properties"], schema["$defs"]
    assert {e.value for e in m.Decision} == set(props["decision"]["enum"])
    assert {e.value for e in m.Category} == set(props["likely_category"]["enum"])
    assert {e.value for e in m.PeerStatus} == set(defs["peer_comparison"]["properties"]["status"]["enum"])
    assert {e.value for e in m.FeatureStatus} == set(defs["feature_comparison"]["properties"]["status"]["enum"])


def test_article_i_no_payment_action_enum_value():
    """Constitution Article I / AC-011-3: no enum value denies, holds, approves or adjusts."""
    for enum in (m.Decision, m.Category, m.PeerStatus, m.FeatureStatus, m.InvestigatorDecision):
        for e in enum:
            for banned in ("DENY", "HOLD", "APPROVE", "ADJUST", "PAY"):
                assert banned not in e.value


# ---------------------------------------------------------------------------- ClaimLine, Rejection

def test_t022b_claim_line_fields_and_defaults():
    """T022b / data-model 1.1: ClaimLine field order, defaults modifier "", units 1, minutes 0."""
    assert field_names(m.ClaimLine) == ["claim_id", "line_no", "member_id", "provider_id", "dos", "cpt",
                                        "billed_amount", "modifier", "units", "minutes"]
    line = m.ClaimLine("C-000001", 1, "M-000001", "P-2001", date(2025, 1, 2), "99213", 95.0)
    assert (line.modifier, line.units, line.minutes) == ("", 1, 0)


def test_t022b_claim_line_frozen():
    """AC-002-7: claim lines are immutable."""
    line = m.ClaimLine("C-000001", 1, "M-000001", "P-2001", date(2025, 1, 2), "99213", 95.0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        line.units = 2  # type: ignore[misc]


def test_t022b_rejection_to_dict():
    """AC-002-1 / contract rejected_lines: Rejection.to_dict() is {line_no, reason}; frozen."""
    r = m.Rejection(claim_id="C-000001", line_no=3, reason="FUTURE_DOS")
    assert r.to_dict() == {"line_no": 3, "reason": "FUTURE_DOS"}
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.reason = "X"  # type: ignore[misc]


# ---------------------------------------------------------------------------- RuleHit

def make_hit(config, **overrides):
    limit = config["rules"]["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"]
    kwargs = {"rule_id": "R4_IMPOSSIBLE_DAY", "requirement_id": "FR-R4", "rule_version": "1.0.0", "claim_id": "C-000001",
                  "line_nos": (3, 1, 2), "figures": {"total_minutes": limit + 1, "line_count": 3},
                  "threshold_key": "rules.R4_IMPOSSIBLE_DAY.max_minutes_per_day", "threshold_value": limit}
    kwargs.update(overrides)
    return m.RuleHit(**kwargs)


def test_t022b_rule_hit_fields_and_defaults(config):
    """AC-003-2: RuleHit fields in data-model order; reason defaults "", amount_at_risk 0.0."""
    assert field_names(m.RuleHit) == ["rule_id", "requirement_id", "rule_version", "claim_id", "line_nos",
                                      "figures", "threshold_key", "threshold_value", "reason", "amount_at_risk"]
    hit = make_hit(config)
    assert hit.reason == "" and hit.amount_at_risk == 0.0


def test_ac_003_2_rule_hit_to_dict(schema, config):
    """AC-003-2: to_dict() has exactly the schema rule_hit keys, sorted line_nos list, amount rounded to 2."""
    limit = config["rules"]["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"]
    doc = make_hit(config, reason=f"R4_IMPOSSIBLE_DAY: {limit + 1} minutes > {limit}.",
                   amount_at_risk=180.0051).to_dict()
    assert set(doc) == set(schema["$defs"]["rule_hit"]["required"])
    assert doc["line_nos"] == [1, 2, 3] and isinstance(doc["line_nos"], list)
    assert doc["amount_at_risk"] == 180.01
    assert doc["threshold_key"] == "rules.R4_IMPOSSIBLE_DAY.max_minutes_per_day"
    assert doc["figures"] == {"total_minutes": limit + 1, "line_count": 3}
    assert doc["threshold_value"] == limit


def test_ac_003_2_rule_hit_to_dict_requires_reason(config):
    """AC-003-2 / Article III: a rule hit without a reason sentence cannot be serialized; to_dict() raises ValueError."""
    with pytest.raises(ValueError):
        make_hit(config, reason="").to_dict()


def test_t022b_rule_hit_frozen(config):
    """T022b: RuleHit is frozen."""
    with pytest.raises(dataclasses.FrozenInstanceError):
        make_hit(config).rule_id = "X"  # type: ignore[misc]


# ---------------------------------------------------------------------------- peers, anomaly, score

def test_ac_004_2_feature_comparison_to_dict(schema):
    """AC-004-2: feature comparison serializes value, peer_mean, peer_std, z and status value."""
    doc = m.FeatureComparison(value=0.62, peer_mean=0.18, peer_std=0.107, z=4.1, status=m.FeatureStatus.OK).to_dict()
    assert set(doc) == set(schema["$defs"]["feature_comparison"]["required"])
    assert doc == {"value": 0.62, "peer_mean": 0.18, "peer_std": 0.107, "z": 4.1, "status": "OK"}


def test_ac_004_3_zero_variance_feature_has_null_z():
    """AC-004-3: a ZERO_VARIANCE feature serializes z as None."""
    doc = m.FeatureComparison(value=0.0, peer_mean=0.0, peer_std=0.0, z=None,
                              status=m.FeatureStatus.ZERO_VARIANCE).to_dict()
    assert doc["z"] is None and doc["status"] == "ZERO_VARIANCE"


def test_ac_004_1_peer_comparison_to_dict(schema):
    """AC-004-1, AC-004-2: PeerComparison serializes status value and nested features."""
    pc = m.PeerComparison(provider_id="P-2001", specialty="FAMILY_MEDICINE", peer_group_size=5,
                          status=m.PeerStatus.OK,
                          features={"mean_units": m.FeatureComparison(1.0, 1.2, 0.3, -0.67, m.FeatureStatus.OK)})
    doc = pc.to_dict()
    assert set(doc) == set(schema["$defs"]["peer_comparison"]["required"])
    assert doc["status"] == "OK"
    assert doc["features"]["mean_units"]["status"] == "OK"


def test_ac_005_1_anomaly_result_to_dict():
    """AC-005-1: AnomalyResult serializes percentile and is_outlier."""
    assert m.AnomalyResult(percentile=0.95, is_outlier=True).to_dict() == {"percentile": 0.95, "is_outlier": True}


def test_ac_006_4_score_breakdown_to_dict():
    """AC-006-4: ScoreBreakdown serializes rule_points, anomaly_points, floor_applied, anomaly_suppressed."""
    doc = m.ScoreBreakdown(rule_points=20, anomaly_points=0.0, floor_applied=True, anomaly_suppressed=False).to_dict()
    assert doc == {"rule_points": 20, "anomaly_points": 0.0, "floor_applied": True, "anomaly_suppressed": False}


# ---------------------------------------------------------------------------- RunContext

def test_t022b_run_context_fields_frozen(config):
    """AC-010-1, AC-010-3, CL-02: RunContext carries run_id, as_of_date, config, config_version, population_id; frozen."""
    assert field_names(m.RunContext) == ["run_id", "as_of_date", "config", "config_version", "population_id"]
    ctx = m.RunContext(run_id="RUN-1", as_of_date=date(2026, 12, 10), config=config,
                       config_version=config["version"], population_id="sha256:" + "0" * 64)
    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.run_id = "RUN-2"  # type: ignore[misc]


def test_t022b_agent_result_fields_match_contract(schema):
    """T022b: AgentResult fields are exactly the contract's required fields."""
    assert set(field_names(m.AgentResult)) == set(schema["required"])
