"""Step 6: risk score (spec 001 FR-006, AC-006-1 to AC-006-4; task T053)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from fwa_agent.models import AnomalyResult, ScoreBreakdown


def _half_up(x: float) -> int:
    return int(Decimal(str(x)).quantize(Decimal(0), rounding=ROUND_HALF_UP))


def anomaly_points(anomaly: AnomalyResult, config: dict) -> float:
    """AC-006-3: points only when percentile >= min_signal and the model calls the provider an outlier."""
    min_signal = config["anomaly"]["min_signal"]
    if not anomaly.is_outlier or anomaly.percentile < min_signal:
        return 0.0
    return config["risk_score"]["anomaly_weight"] * (anomaly.percentile - min_signal) / (1 - min_signal)


def score(rules_fired: list[str], anomaly: AnomalyResult, config: dict) -> tuple[int, ScoreBreakdown]:
    weights = config["risk_score"]["rule_weights"]
    medium = config["bands"]["medium"]
    rule_points = float(sum(weights[r] for r in dict.fromkeys(rules_fired)))
    a_points = round(anomaly_points(anomaly, config), 4)
    suppressed = False
    if not rules_fired and a_points < medium:
        suppressed = a_points > 0  # AC-006-2: LOW always scores 0 and carries no signal
        a_points = 0.0
    raw = min(100.0, rule_points + a_points)
    risk = _half_up(raw)
    floor = bool(rules_fired) and risk < medium  # AC-006-3 rule-hit floor
    if floor:
        risk = _half_up(medium)
    return min(100, max(0, risk)), ScoreBreakdown(rule_points, a_points, floor, suppressed)
