"""Step 8: template reasons and summary (spec 001 FR-008, AC-003-2, AC-008-1 to AC-008-3; task T055).

Templates only; no language model (Constitution Article IV). LOW wording never says "approved" (Article I).
"""

from __future__ import annotations

from fwa_agent.models import AnomalyResult, Decision, RuleHit, ScoreBreakdown


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def _num(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2f}".rstrip("0").rstrip(".")


def reason_for(hit: RuleHit) -> str:
    f, t = hit.figures, hit.threshold_value
    lines = ", ".join(str(n) for n in hit.line_nos)
    text = {
        "R1_DUPLICATE_EXACT": lambda: f"line(s) {lines} repeat claim {f.get('original_claim_id')} line "
                                      f"{f.get('original_line_no')} on every match field ({', '.join(t)})",
        "R1_DUPLICATE_ALTERED": lambda: f"line(s) {lines} repeat claim {f.get('original_claim_id')} line "
                                        f"{f.get('original_line_no')} with changed {', '.join(f.get('changed_fields', []))}",
        "R2_UNBUNDLING": lambda: f"component {f.get('component_cpt')} billed with comprehensive "
                                 f"{f.get('comprehensive_cpt')} on the same day (pair table {t})",
        "R3_EM_UPCODING": lambda: f"provider billed {'/'.join(f.get('high_level_codes', []))} codes on {_pct(f.get('provider_share'))} of "
                                  f"E/M lines vs {_pct(f.get('peer_mean_share'))} peer average "
                                  f"(z = {_num(f.get('z'))}, threshold {t})",
        "R4_IMPOSSIBLE_DAY": lambda: f"{f.get('total_minutes')} timed minutes billed by the provider in one day "
                                     f"across {f.get('line_count')} lines (limit {t})",
        "R5_EXCLUDED_PROVIDER": lambda: f"service on {f.get('dos')} by a provider excluded from "
                                        f"{f.get('exclusion_date')} (exclusion list {t})",
        "R6_SERVICE_AFTER_DEATH": lambda: f"service on {f.get('dos')}, {f.get('days_after')} days after the member's "
                                          f"date of death {f.get('date_of_death')} (grace {t} days)",
        "R7_MODIFIER_OVERUSE": lambda: f"modifier {f.get('modifier')} on {_pct(f.get('provider_rate'))} of lines vs "
                                       f"{_pct(f.get('peer_mean_rate'))} peer average (z = {_num(f.get('z'))}, threshold {t})",
        "R8_AGE_SEX_MISMATCH": lambda: (
            f"procedure {f.get('cpt')} is for sex {f.get('allowed_sex')}, member sex {f.get('member_sex')}"
            if "allowed_sex" in f else
            f"procedure {f.get('cpt')} is for ages {f.get('min_age')} to {f.get('max_age')}, "
            f"member age {f.get('member_age')}") + f" (procedure table {t})",
        "P1_EXCESS_UNITS": lambda: "; ".join(filter(None, [
            f"{f['units']} units of {f['cpt']} vs {_num(f.get('peer_mean_units'))} peer mean (z = {_num(f['z'])})"
            if "units" in f else "",
            f"{f['visits_in_window']} visits in the window vs {_num(f.get('peer_mean_visits'))} peer mean "
            f"(z = {_num(f.get('frequency_z', f.get('z')))})" if "visits_in_window" in f else "",
        ])) + f" (threshold {t})",
    }[hit.rule_id]()
    return f"{hit.rule_id}: {text}, amount at risk ${hit.amount_at_risk:,.2f}."


def summary(hits: list[RuleHit], anomaly: AnomalyResult, breakdown: ScoreBreakdown, amount_at_risk: float,
            decision: Decision) -> str:
    parts = [h.reason or reason_for(h) for h in hits]
    if breakdown.anomaly_points > 0:
        parts.append(f"Anomaly percentile {round(anomaly.percentile, 4)} (model outlier) added "
                     f"{breakdown.anomaly_points:.0f} points.")
    if breakdown.floor_applied:
        parts.append("Score raised to the review band because a rule fired.")
    if not hits and decision is Decision.LOW_RISK_CLEAN:
        parts.append("No signal found: no rule fired and no anomaly signal reached the review band.")
    parts.append(f"Amount at risk ${amount_at_risk:,.2f}.")
    return " ".join(parts)
