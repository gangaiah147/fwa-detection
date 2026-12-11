"""FR-R1: exact and altered duplicates (AC-R1-1 to AC-R1-5)."""

from __future__ import annotations

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.rules.base import Rule, RuleEnv


def _earlier(line: ClaimLine, fields: tuple[str, ...], env: RuleEnv) -> list[ClaimLine]:
    """Lines before `line` in population order with equal `fields`; never the line itself."""
    pos = env.position[(line.claim_id, line.line_no)]
    key = tuple(getattr(line, f) for f in fields)
    return [e for e in env.index_by(fields).get(key, [])
            if env.position[(e.claim_id, e.line_no)] < pos and (e.claim_id, e.line_no) != (line.claim_id, line.line_no)]


def _exact_original(line: ClaimLine, env: RuleEnv) -> ClaimLine | None:
    found = _earlier(line, tuple(env.rule_config("R1_DUPLICATE_EXACT")["match_fields"]), env)
    return found[0] if found else None


class DuplicateExact(Rule):
    RULE_ID = "R1_DUPLICATE_EXACT"
    REQUIREMENT_ID = "FR-R1"

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        hits = [(ln, orig) for ln in claim if (orig := _exact_original(ln, env)) is not None]
        if not hits:
            return None
        original = hits[0][1]
        figures = {"original_claim_id": original.claim_id, "original_line_no": original.line_no,
                   "duplicate_lines": len(hits)}
        return self.hit(claim, [h[0] for h in hits], figures, "match_fields", env)


class DuplicateAltered(Rule):
    RULE_ID = "R1_DUPLICATE_ALTERED"
    REQUIREMENT_ID = "FR-R1"

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        cfg = env.rule_config(self.RULE_ID)
        changed_fields = tuple(cfg["changed_fields"])
        hits = []
        for ln in claim:
            if _exact_original(ln, env) is not None:
                continue  # AC-R1-3: an exact repeat is R1_DUPLICATE_EXACT only
            for orig in _earlier(ln, tuple(cfg["match_fields"]), env):
                changed = [f for f in changed_fields if getattr(orig, f) != getattr(ln, f)]
                if changed:
                    hits.append((ln, orig, changed))
                    break
        if not hits:
            return None
        _, original, changed = hits[0]
        figures = {"original_claim_id": original.claim_id, "original_line_no": original.line_no,
                   "changed_fields": changed}
        return self.hit(claim, [h[0] for h in hits], figures, "match_fields", env)
