"""Day 1 smoke tests: the environment works and the skeleton matches spec 001.

Written as unittest.TestCase so they run under pytest or plain `python -m unittest`.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fwa_agent.models import AgentResult, Category, Decision
from fwa_agent.pipeline import STEPS, load_config


class SmokeTests(unittest.TestCase):
    def test_pipeline_has_nine_steps_in_order(self):
        """FR-001 to FR-009: nine steps, numbered 1 to 9, each tied to a requirement."""
        self.assertEqual([s[0] for s in STEPS], list(range(1, 10)))
        self.assertEqual([s[2] for s in STEPS], [f"FR-00{i}" for i in range(1, 10)])

    def test_decision_values_match_spec(self):
        """Spec 001 section 6: decision enum."""
        self.assertEqual({d.value for d in Decision},
                         {"HIGH_RISK_INVESTIGATE", "MEDIUM_RISK_REVIEW", "LOW_RISK_CLEAN"})

    def test_no_deny_decision_exists(self):
        """Constitution Article I: no deny, hold or approve outcome."""
        for d in Decision:
            for banned in ("DENY", "HOLD", "APPROVE", "REJECT"):
                self.assertNotIn(banned, d.value)

    def test_config_loads_with_bands_weights_and_categories(self):
        """Constitution Article V: thresholds live in config."""
        cfg = load_config()
        self.assertIn("version", cfg)
        self.assertGreater(cfg["bands"]["high"], cfg["bands"]["medium"])
        mapped = {r for rules in cfg["category_map"].values() for r in rules}
        self.assertEqual(mapped, set(cfg["risk_score"]["rule_weights"]))

    def test_result_serializes_to_output_contract(self):
        """Spec 001 section 6 / T022b: output fields of the 0.2.0 contract."""
        from datetime import date

        from fwa_agent.models import (
            AnomalyResult,
            FeatureComparison,
            FeatureStatus,
            PeerComparison,
            PeerStatus,
            RuleHit,
            ScoreBreakdown,
        )

        cfg = load_config()
        hit = RuleHit(rule_id="R3_EM_UPCODING", requirement_id="FR-R3", rule_version="1.0.0", claim_id="C-000001",
                      line_nos=(1,), figures={"provider_share": 0.6, "peer_mean_share": 0.2, "z": 4.0},
                      threshold_key="rules.R3_EM_UPCODING.z_threshold",
                      threshold_value=cfg["rules"]["R3_EM_UPCODING"]["z_threshold"],
                      reason="Synthetic example.", amount_at_risk=412.5)
        peer = PeerComparison(provider_id="P-2001", specialty="FAMILY_MEDICINE", peer_group_size=6,
                              status=PeerStatus.OK,
                              features={"em_high_share": FeatureComparison(0.6, 0.2, 0.1, 4.0, FeatureStatus.OK)})
        r = AgentResult(claim_id="C-000001", risk_score=87, decision=Decision.HIGH_RISK_INVESTIGATE,
                        likely_category=Category.ABUSE, rules_fired=["R3_EM_UPCODING"], rule_hits=[hit],
                        peer_comparison=peer, anomaly=AnomalyResult(percentile=0.99, is_outlier=True),
                        score_breakdown=ScoreBreakdown(rule_points=25, anomaly_points=40.0, floor_applied=False,
                                                       anomaly_suppressed=False),
                        summary="Synthetic example.", amount_at_risk=412.5,
                        rule_versions={"R3_EM_UPCODING": "1.0.0"}, config_version=cfg["version"],
                        population_id="sha256:" + "0" * 64, as_of_date=date(2026, 12, 10), run_id="RUN-1",
                        rejected_lines=[])
        self.assertEqual(set(r.to_dict()), {
            "claim_id", "risk_score", "decision", "likely_category", "rules_fired", "rule_hits",
            "peer_comparison", "anomaly", "score_breakdown", "summary", "amount_at_risk", "rule_versions",
            "config_version", "population_id", "as_of_date", "run_id", "rejected_lines"})


if __name__ == "__main__":
    unittest.main()
