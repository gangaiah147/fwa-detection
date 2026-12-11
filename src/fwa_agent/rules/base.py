"""Rule base class and shared population indexes (spec 001 FR-003, FR-004, AC-003-1 to AC-003-5; task T027).

A rule returns at most one RuleHit per claim, naming every line it applies to (AC-003-5). The hit's
`reason` is left empty here and filled in step 8 (explain.py).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, ClassVar

from fwa_agent.models import ClaimLine, RuleHit
from fwa_agent.peers import PeerStats
from fwa_agent.reference import Reference


@dataclass
class RuleEnv:
    config: dict
    reference: Reference
    population: list[ClaimLine]
    peers: PeerStats
    _cache: dict = field(default_factory=dict, repr=False)

    def rule_config(self, rule_id: str) -> dict[str, Any]:
        return self.config["rules"][rule_id]

    @cached_property
    def position(self) -> dict[tuple[str, int], int]:
        """Order of the population: history first, then file order (FR-R1 'first occurrence')."""
        return {(ln.claim_id, ln.line_no): i for i, ln in enumerate(self.population)}

    @cached_property
    def codes_by_visit(self) -> dict[tuple[str, str, object], set[str]]:
        out: dict = defaultdict(set)
        for ln in self.population:
            out[(ln.member_id, ln.provider_id, ln.dos)].add(ln.cpt)
        return out

    @cached_property
    def minutes_by_provider_day(self) -> dict[tuple[str, object], tuple[int, int]]:
        out: dict = defaultdict(lambda: [0, 0])
        for ln in self.population:
            acc = out[(ln.provider_id, ln.dos)]
            acc[0] += ln.minutes
            acc[1] += 1
        return {k: (v[0], v[1]) for k, v in out.items()}

    def index_by(self, fields: tuple[str, ...]) -> dict[tuple, list[ClaimLine]]:
        if fields not in self._cache:
            idx: dict = defaultdict(list)
            for ln in self.population:
                idx[tuple(getattr(ln, f) for f in fields)].append(ln)
            self._cache[fields] = idx
        return self._cache[fields]


class Rule:
    RULE_ID: ClassVar[str]
    REQUIREMENT_ID: ClassVar[str]
    VERSION: ClassVar[str] = "1.0.0"
    STEP: ClassVar[int] = 3

    def evaluate(self, claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None:
        raise NotImplementedError

    def hit(self, claim: list[ClaimLine], lines: list[ClaimLine], figures: dict[str, Any], threshold: str,
            env: RuleEnv) -> RuleHit | None:
        if not lines:
            return None
        cfg = env.rule_config(self.RULE_ID)
        unique = {ln.line_no: ln for ln in lines}
        return RuleHit(
            rule_id=self.RULE_ID,
            requirement_id=self.REQUIREMENT_ID,
            rule_version=self.VERSION,
            claim_id=claim[0].claim_id,
            line_nos=tuple(sorted(unique)),
            figures=figures,
            threshold_key=f"rules.{self.RULE_ID}.{threshold}",
            threshold_value=cfg[threshold],
            amount_at_risk=round(sum(ln.billed_amount for ln in unique.values()), 2),
        )
