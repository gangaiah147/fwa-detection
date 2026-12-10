"""FR-P1: excess units or visit frequency vs peers, run in step 4 (AC-P1-1 to AC-P1-3).

When both checks fire, the hit names the units threshold and the figures carry both (finding B3 open).
"""

from __future__ import annotations

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.rules.base import Rule, RuleEnv


def _r(x: float | None) -> float | None:
    """Round for the figures only; thresholds are compared on the unrounded value."""
    return None if x is None else round(x, 4)


class ExcessUnits(Rule):
    RULE_ID = "P1_EXCESS_UNITS"
    REQUIREMENT_ID = "FR-P1"
    STEP = 4

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        cfg = env.rule_config(self.RULE_ID)
        units_hits, freq_hits = [], []
        for ln in claim:
            uz, fz = env.peers.units_z(ln), env.peers.frequency_z(ln)
            if uz is not None and uz >= cfg["units_z_threshold"]:
                units_hits.append((ln, uz))
            if fz is not None and fz >= cfg["frequency_z_threshold"]:
                freq_hits.append((ln, fz))
        if not units_hits and not freq_hits:
            return None  # AC-P1-3
        figures: dict = {}
        if freq_hits:  # AC-P1-2
            ln, z = max(freq_hits, key=lambda h: h[1])
            figures.update({"visits_in_window": env.peers.visit_count[(ln.claim_id, ln.line_no)],
                            "peer_mean_visits": _r(env.peers.frequency_peer_mean(ln)), "z": _r(z)})
        if units_hits:  # AC-P1-1; when both fire, z is the units z and the frequency z is kept separately
            if freq_hits:
                figures["frequency_z"] = figures.pop("z")
            ln, z = max(units_hits, key=lambda h: h[1])
            figures.update({"cpt": ln.cpt, "units": ln.units, "peer_mean_units": _r(env.peers.units_peer_mean(ln)), "z": _r(z)})
        threshold = "units_z_threshold" if units_hits else "frequency_z_threshold"
        return self.hit(claim, [h[0] for h in units_hits + freq_hits], figures, threshold, env)
