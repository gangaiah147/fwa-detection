"""FR-R2: unbundling (AC-R2-1 to AC-R2-3)."""

from __future__ import annotations

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.rules.base import Rule, RuleEnv


class Unbundling(Rule):
    RULE_ID = "R2_UNBUNDLING"
    REQUIREMENT_ID = "FR-R2"

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        bypass = set(env.rule_config(self.RULE_ID)["bypass_modifiers"])
        hits, pairs = [], []
        for ln in claim:
            billed_that_day = env.codes_by_visit.get((ln.member_id, ln.provider_id, ln.dos), set())
            for (comprehensive, component), modifier_allowed in sorted(env.reference.pairs.items()):
                if component != ln.cpt or comprehensive not in billed_that_day:
                    continue
                if modifier_allowed and ln.modifier in bypass:
                    continue  # AC-R2-2: allowed bypass; modifier overuse is R7's job
                hits.append(ln)
                pairs.append(f"{comprehensive}+{component}")
                break
        figures = {"comprehensive_cpt": pairs[0].split("+")[0], "component_cpt": pairs[0].split("+")[1],
                   "pairs": pairs} if pairs else {}
        return self.hit(claim, hits, figures, "pair_table", env)
