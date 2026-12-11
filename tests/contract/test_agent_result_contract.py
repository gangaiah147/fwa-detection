"""AgentResult.to_dict() validates against contracts/agent-result.schema.json (spec 001 section 6, task T022b).

Model names are looked up at call time so a missing type fails its own test rather than the whole module.
Expected to FAIL until models.py is rewritten to data-model.md section 3.
"""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import date
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import fwa_agent.models as m

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "specs" / "001-fwa-detection-agent" / "spec.md"
POPULATION_ID = "sha256:" + "3f1c" * 16  # synthetic 64-hex placeholder
BANNED_FIELD_WORDS = ("payment", "deny", "denial", "hold", "approve", "approval", "adjust", "claim_status",
                      "pay_status")


@pytest.fixture(scope="module")
def schema(contracts_dir) -> dict:
    with open(contracts_dir / "agent-result.schema.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def validator(schema) -> Draft202012Validator:
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


@pytest.fixture(scope="module")
def spec_example() -> dict:
    text = SPEC.read_text(encoding="utf-8")
    section = text[text.index("## 6. Output contract"):]
    block = re.search(r"```json\n(.*?)\n```", section, re.DOTALL)
    assert block, "spec section 6 example not found"
    example = json.loads(block.group(1))
    example["population_id"] = POPULATION_ID  # the spec abridges it to "sha256:3f1c..."
    return example


def assert_valid(validator, doc: dict) -> None:
    errors = sorted(validator.iter_errors(doc), key=lambda e: list(e.path))
    assert not errors, "; ".join(f"{list(e.path)}: {e.message}" for e in errors)


# ---------------------------------------------------------------------------- builders (synthetic values)

def spec_example_result():
    """Rebuild the spec section 6 example (synthetic) from model objects."""
    r3 = m.RuleHit(
        rule_id="R3_EM_UPCODING", requirement_id="FR-R3", rule_version="1.0.0", claim_id="C-010423",
        line_nos=(1,), figures={"provider_share": 0.62, "peer_mean_share": 0.18, "z": 4.1},
        threshold_key="rules.R3_EM_UPCODING.z_threshold", threshold_value=3.0,
        reason=("R3_EM_UPCODING: provider P-221 billed 99214 or 99215 on 62% of E/M lines vs 18% peer average "
                "(z = 4.1, threshold 3.0)."),
        amount_at_risk=287.50,
    )
    r7 = m.RuleHit(
        rule_id="R7_MODIFIER_OVERUSE", requirement_id="FR-R7", rule_version="1.0.0", claim_id="C-010423",
        line_nos=(2, 1), figures={"modifier": "25", "provider_rate": 0.41, "peer_mean_rate": 0.09, "z": 3.6},
        threshold_key="rules.R7_MODIFIER_OVERUSE.z_threshold", threshold_value=3.0,
        reason="R7_MODIFIER_OVERUSE: modifier 25 on 41% of lines vs 9% peer average (z = 3.6, threshold 3.0).",
        amount_at_risk=412.50,
    )
    peer = m.PeerComparison(
        provider_id="P-221", specialty="FAMILY_MEDICINE", peer_group_size=38, status=m.PeerStatus.OK,
        features={"em_high_share": m.FeatureComparison(value=0.62, peer_mean=0.18, peer_std=0.107, z=4.1,
                                                       status=m.FeatureStatus.OK)},
    )
    return m.AgentResult(
        claim_id="C-010423", risk_score=87, decision=m.Decision.HIGH_RISK_INVESTIGATE,
        likely_category=m.Category.ABUSE, rules_fired=["R3_EM_UPCODING", "R7_MODIFIER_OVERUSE"],
        rule_hits=[r3, r7], peer_comparison=peer,
        anomaly=m.AnomalyResult(percentile=0.992, is_outlier=True),
        score_breakdown=m.ScoreBreakdown(rule_points=45, anomaly_points=42.0, floor_applied=False,
                                         anomaly_suppressed=False),
        summary=("R3_EM_UPCODING: provider P-221 billed 99214 or 99215 on 62% of E/M lines vs 18% peer average "
                 "(z = 4.1, threshold 3.0). R7_MODIFIER_OVERUSE: modifier 25 on 41% of lines vs 9% peer average "
                 "(z = 3.6, threshold 3.0). Anomaly percentile 0.992 (model outlier) added 42 points. "
                 "Amount at risk $412.50."),
        amount_at_risk=412.50, rule_versions={"R3_EM_UPCODING": "1.0.0", "R7_MODIFIER_OVERUSE": "1.0.0"},
        config_version="0.2.0", population_id=POPULATION_ID, as_of_date=date(2026, 12, 10),
        run_id="RUN-20261210-0001", rejected_lines=[],
    )


def low_result(config_version: str, rejected=None):
    """LOW, no hits, INSUFFICIENT_PEERS, anomaly suppressed, score 0, category NONE (AC-006-2, AC-CAT-3, AC-004-1)."""
    return m.AgentResult(
        claim_id="C-000777", risk_score=0, decision=m.Decision.LOW_RISK_CLEAN, likely_category=m.Category.NONE,
        rules_fired=[], rule_hits=[],
        peer_comparison=m.PeerComparison(provider_id="P-2001", specialty="INTERNAL_MEDICINE", peer_group_size=2,
                                         status=m.PeerStatus.INSUFFICIENT_PEERS, features={}),
        anomaly=m.AnomalyResult(percentile=0.31, is_outlier=False),
        score_breakdown=m.ScoreBreakdown(rule_points=0, anomaly_points=0.0, floor_applied=False,
                                         anomaly_suppressed=True),
        summary="No signal found. Amount at risk $0.00.", amount_at_risk=0.0, rule_versions={"R4_IMPOSSIBLE_DAY": "1.0.0"},
        config_version=config_version, population_id=POPULATION_ID, as_of_date=date(2026, 12, 10),
        run_id="RUN-20261210-0002", rejected_lines=list(rejected or []),
    )


# ---------------------------------------------------------------------------- contract tests

def test_t022b_spec_example_validates(validator):
    """Spec 001 section 6 / T022b: the section 6 example rebuilt from model objects validates."""
    assert_valid(validator, spec_example_result().to_dict())


def test_t022b_spec_example_round_trips_exactly(spec_example):
    """Spec 001 section 6: to_dict() of the rebuilt example equals the spec JSON (population_id made concrete)."""
    assert spec_example_result().to_dict() == spec_example


def test_ac_006_2_low_result_validates(validator, config):
    """AC-006-2, AC-CAT-3, AC-004-1: LOW result with no hits, INSUFFICIENT_PEERS, score 0, NONE validates."""
    doc = low_result(config["version"]).to_dict()
    assert_valid(validator, doc)
    assert doc["risk_score"] == 0 and doc["likely_category"] == "NONE"
    assert doc["score_breakdown"]["anomaly_suppressed"] is True
    assert doc["peer_comparison"]["status"] == "INSUFFICIENT_PEERS"
    assert doc["rules_fired"] == [] and doc["rule_hits"] == []


def test_ac_002_rejected_lines_validate(validator, config):
    """AC-002-1 to AC-002-6: a result carrying rejected lines validates; each entry is {line_no, reason}."""
    rejected = [m.Rejection(claim_id="C-000777", line_no=2, reason="MISSING_FIELD:cpt"),
                m.Rejection(claim_id="C-000777", line_no=3, reason="INCONSISTENT_CLAIM:member_id")]
    doc = low_result(config["version"], rejected).to_dict()
    assert_valid(validator, doc)
    assert doc["rejected_lines"] == [{"line_no": 2, "reason": "MISSING_FIELD:cpt"},
                                     {"line_no": 3, "reason": "INCONSISTENT_CLAIM:member_id"}]


def test_t022b_to_dict_keys_equal_schema_required(schema, config):
    """T022b: to_dict() has exactly the schema's required keys (no more, no fewer)."""
    assert set(spec_example_result().to_dict()) == set(schema["required"])
    assert set(low_result(config["version"]).to_dict()) == set(schema["required"])


def test_t022b_rule_hit_keys_equal_schema(schema):
    """AC-003-2: each serialized rule hit has exactly the schema rule_hit keys (claim_id is not repeated)."""
    required = set(schema["$defs"]["rule_hit"]["required"])
    for hit in spec_example_result().to_dict()["rule_hits"]:
        assert set(hit) == required
        assert "claim_id" not in hit


def test_t022b_serialized_types(config):
    """T022b: enums serialize as values, as_of_date as ISO string, amounts rounded to 2 decimals."""
    r = spec_example_result()
    r = dataclasses.replace(r, amount_at_risk=412.499999)
    doc = r.to_dict()
    assert doc["decision"] == "HIGH_RISK_INVESTIGATE" and isinstance(doc["decision"], str)
    assert type(doc["decision"]) is str and type(doc["likely_category"]) is str
    assert doc["as_of_date"] == "2026-12-10"
    assert doc["amount_at_risk"] == 412.5
    assert doc["peer_comparison"]["status"] == "OK" and type(doc["peer_comparison"]["status"]) is str
    json.dumps(doc)  # fully JSON-serializable


def test_t022b_invalid_population_id_rejected_by_schema(validator, config):
    """AC-010-3 negative: an abridged population_id like the spec placeholder does not validate."""
    doc = low_result(config["version"]).to_dict()
    doc["population_id"] = "sha256:3f1c..."
    assert list(validator.iter_errors(doc))


def test_t022b_extra_field_rejected_by_schema(validator, config):
    """Article I negative: the contract rejects an added payment-status field."""
    doc = low_result(config["version"]).to_dict()
    doc["payment_status"] = "DENIED"
    assert list(validator.iter_errors(doc))


def test_article_i_no_payment_status_field(schema):
    """Constitution Article I / AC-009-2: AgentResult has no field for payment, deny, hold, approve or adjust."""
    names = [f.name for f in dataclasses.fields(m.AgentResult)]
    names += list(spec_example_result().to_dict())
    names += list(schema["properties"])
    for name in names:
        for word in BANNED_FIELD_WORDS:
            assert word not in name.lower(), name
    assert "status" not in [n.lower() for n in names]
