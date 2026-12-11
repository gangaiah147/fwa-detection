"""FR-R5: excluded provider (AC-R5-1 to AC-R5-3)."""

from __future__ import annotations

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.rules.base import Rule, RuleEnv


class ExcludedProvider(Rule):
    RULE_ID = "R5_EXCLUDED_PROVIDER"
    REQUIREMENT_ID = "FR-R5"

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        if not claim:
            return None
        exc = env.reference.exclusions.get(claim[0].provider_id)
        if exc is None:
            return None
        hits = [ln for ln in claim if ln.dos >= exc.exclusion_date
                and (exc.reinstatement_date is None or ln.dos < exc.reinstatement_date)]
        figures = {"exclusion_date": exc.exclusion_date.isoformat(),
                   "dos": hits[0].dos.isoformat() if hits else None}
        return self.hit(claim, hits, figures, "exclusion_list", env)
