"""FR-R3: E/M upcoding, a peer rule run in step 4 (AC-R3-1 to AC-R3-4)."""

from __future__ import annotations

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.rules.base import Rule, RuleEnv


class EmUpcoding(Rule):
    RULE_ID = "R3_EM_UPCODING"
    REQUIREMENT_ID = "FR-R3"
    STEP = 4

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        cfg = env.rule_config(self.RULE_ID)
        provider = claim[0].provider_id
        z = env.peers.provider_z(provider, "em_high_share")
        if z is None or z < cfg["z_threshold"]:
            return None
        high = set(cfg["high_level_codes"])
        lines = [ln for ln in claim if ln.cpt in high]  # AC-R3-4
        cmp = env.peers.comparison(provider).features["em_high_share"]
        return self.hit(claim, lines, {"provider_share": cmp.value, "peer_mean_share": cmp.peer_mean, "z": z,
                                          "high_level_codes": sorted(high)},
                        "z_threshold", env)
