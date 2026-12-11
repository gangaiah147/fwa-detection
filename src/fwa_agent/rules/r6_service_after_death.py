"""FR-R6: service after death (AC-R6-1 to AC-R6-3)."""

from __future__ import annotations

from datetime import timedelta

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.rules.base import Rule, RuleEnv


class ServiceAfterDeath(Rule):
    RULE_ID = "R6_SERVICE_AFTER_DEATH"
    REQUIREMENT_ID = "FR-R6"

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        if not claim:
            return None
        member = env.reference.members.get(claim[0].member_id)
        if member is None or member.date_of_death is None:
            return None
        grace = env.rule_config(self.RULE_ID)["grace_days"]
        last_ok = member.date_of_death + timedelta(days=grace)
        hits = [ln for ln in claim if ln.dos > last_ok]
        figures = {"date_of_death": member.date_of_death.isoformat(),
                   "dos": hits[0].dos.isoformat() if hits else None,
                   "days_after": (hits[0].dos - member.date_of_death).days if hits else None}
        return self.hit(claim, hits, figures, "grace_days", env)
