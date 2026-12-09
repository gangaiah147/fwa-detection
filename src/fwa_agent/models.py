"""Core types for the FWA Detection Agent (spec 001, section 6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class Decision(str, Enum):
    HIGH_RISK_INVESTIGATE = "HIGH_RISK_INVESTIGATE"
    MEDIUM_RISK_REVIEW = "MEDIUM_RISK_REVIEW"
    LOW_RISK_CLEAN = "LOW_RISK_CLEAN"


class Category(str, Enum):
    FRAUD = "FRAUD"
    WASTE = "WASTE"
    ABUSE = "ABUSE"
    UNCLASSIFIED_ANOMALY = "UNCLASSIFIED_ANOMALY"
    NONE = "NONE"


@dataclass(frozen=True)
class ClaimLine:
    claim_id: str
    member_id: str
    provider_id: str
    dos: date
    cpt: str
    billed_amount: float
    modifier: str = ""
    units: int = 1
    minutes: int = 0


@dataclass(frozen=True)
class RuleHit:
    rule_id: str
    claim_id: str
    reason: str
    figures: dict = field(default_factory=dict)


@dataclass
class AgentResult:
    claim_id: str
    risk_score: int
    decision: Decision
    likely_category: Category
    rules_fired: list[str]
    summary: str
    amount_at_risk: float
    config_version: str

    def to_dict(self) -> dict:
        return {
            "claim_id": self.claim_id,
            "risk_score": self.risk_score,
            "decision": self.decision.value,
            "likely_category": self.likely_category.value,
            "rules_fired": list(self.rules_fired),
            "summary": self.summary,
            "amount_at_risk": round(self.amount_at_risk, 2),
            "config_version": self.config_version,
        }
