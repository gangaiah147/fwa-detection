"""FR-R7: modifier 25/59 overuse, a peer rule run in step 4 (AC-R7-1 to AC-R7-3)."""

from __future__ import annotations

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.rules.base import Rule, RuleEnv


class ModifierOveruse(Rule):
    RULE_ID = "R7_MODIFIER_OVERUSE"
    REQUIREMENT_ID = "FR-R7"
    STEP = 4

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        cfg = env.rule_config(self.RULE_ID)
        provider = claim[0].provider_id
        over: dict[str, float] = {}
        for m in cfg["modifiers"]:
            z = env.peers.provider_z(provider, f"mod_rate_{m}")
            if z is not None and z >= cfg["z_threshold"]:
                over[m] = z
        lines = [ln for ln in claim if ln.modifier in over]
        if not lines:
            return None
        top = max(over, key=lambda m: over[m])
        cmp = env.peers.comparison(provider).features[f"mod_rate_{top}"]
        figures = {"modifier": top, "provider_rate": cmp.value, "peer_mean_rate": cmp.peer_mean, "z": over[top],
                   "modifiers": sorted(over)}  # AC-R7-3: one hit lists every over-used modifier
        return self.hit(claim, lines, figures, "z_threshold", env)
