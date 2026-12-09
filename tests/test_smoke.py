"""Day 1 smoke tests: the environment works and the skeleton matches spec 001.

Written as unittest.TestCase so they run under pytest or plain `python -m unittest`.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fwa_agent.models import AgentResult, Category, Decision  # noqa: E402
from fwa_agent.pipeline import STEPS, load_config  # noqa: E402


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
        """Spec 001 section 6: output fields."""
        r = AgentResult("C-000001", 87, Decision.HIGH_RISK_INVESTIGATE, Category.ABUSE,
                        ["R3_EM_UPCODING"], "Synthetic example.", 412.5, "0.1.0")
        self.assertEqual(set(r.to_dict()), {"claim_id", "risk_score", "decision", "likely_category",
                                             "rules_fired", "summary", "amount_at_risk", "config_version"})


if __name__ == "__main__":
    unittest.main()
