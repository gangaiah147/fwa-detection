"""FR-R4: impossible day (AC-R4-1 to AC-R4-3)."""

from __future__ import annotations

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.rules.base import Rule, RuleEnv


class ImpossibleDay(Rule):
    RULE_ID = "R4_IMPOSSIBLE_DAY"
    REQUIREMENT_ID = "FR-R4"

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        limit = env.rule_config(self.RULE_ID)["max_minutes_per_day"]
        hits, worst = [], (0, 0)
        for ln in claim:
            total, count = env.minutes_by_provider_day.get((ln.provider_id, ln.dos), (0, 0))
            if total > limit:  # AC-R4-2: exactly at the limit does not fire
                hits.append(ln)
                worst = max(worst, (total, count))
        return self.hit(claim, hits, {"total_minutes": worst[0], "line_count": worst[1]},
                        "max_minutes_per_day", env)
