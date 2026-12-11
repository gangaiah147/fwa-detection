"""FR-R8: age/sex mismatch (AC-R8-1 to AC-R8-4)."""

from __future__ import annotations

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.reference import age_on
from fwa_agent.rules.base import Rule, RuleEnv


class AgeSexMismatch(Rule):
    RULE_ID = "R8_AGE_SEX_MISMATCH"
    REQUIREMENT_ID = "FR-R8"

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        if not claim:
            return None
        member = env.reference.members.get(claim[0].member_id)
        if member is None:
            return None
        hits, figures = [], {}
        for ln in claim:
            rule = env.reference.procedures.get(ln.cpt)
            if rule is None:
                continue  # AC-R8-3
            age = age_on(member.birth_date, ln.dos)  # AC-R8-4: age on the DOS
            if rule.allowed_sex and member.sex != rule.allowed_sex:
                hits.append(ln)
                figures = figures or {"cpt": ln.cpt, "allowed_sex": rule.allowed_sex, "member_sex": member.sex}
            elif (rule.min_age is not None and age < rule.min_age) or (rule.max_age is not None and age > rule.max_age):
                hits.append(ln)
                figures = figures or {"cpt": ln.cpt, "min_age": rule.min_age, "max_age": rule.max_age,
                                      "member_age": age}
        return self.hit(claim, hits, figures, "procedure_table", env)
