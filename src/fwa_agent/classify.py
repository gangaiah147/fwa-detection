"""Step 7: decision band and likely category (spec 001 FR-007, AC-007-1 to AC-007-5, AC-CAT-1 to AC-CAT-3)."""

from __future__ import annotations

from fwa_agent.models import Category, Decision


def classify(risk_score: int, rules_fired: list[str], config: dict) -> tuple[Decision, Category]:
    bands = config["bands"]
    if risk_score >= bands["high"]:
        decision = Decision.HIGH_RISK_INVESTIGATE
    elif risk_score >= bands["medium"]:
        decision = Decision.MEDIUM_RISK_REVIEW
    else:
        decision = Decision.LOW_RISK_CLEAN
    if decision is Decision.LOW_RISK_CLEAN:
        return decision, Category.NONE
    if not rules_fired:
        return decision, Category.UNCLASSIFIED_ANOMALY
    for category in config["category_precedence"]:
        if any(r in config["category_map"][category] for r in rules_fired):
            return decision, Category(category)
    return decision, Category.UNCLASSIFIED_ANOMALY
