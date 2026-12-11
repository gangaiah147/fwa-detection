"""Core types for the FWA Detection Agent (spec 001 section 6, data-model.md section 3, task T022b).

`AgentResult.to_dict()` must validate against specs/001-fwa-detection-agent/contracts/agent-result.schema.json.
There is no payment-status field on any type, and none may be added (Constitution Article I).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any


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


class PeerStatus(str, Enum):
    OK = "OK"
    INSUFFICIENT_PEERS = "INSUFFICIENT_PEERS"


class FeatureStatus(str, Enum):
    OK = "OK"
    ZERO_VARIANCE = "ZERO_VARIANCE"
    LOW_VOLUME = "LOW_VOLUME"


class InvestigatorDecision(str, Enum):
    CONFIRMED = "CONFIRMED"
    NOT_FRAUD = "NOT_FRAUD"
    NEEDS_MORE_INFO = "NEEDS_MORE_INFO"


@dataclass(frozen=True)
class ClaimLine:
    claim_id: str
    line_no: int
    member_id: str
    provider_id: str
    dos: date
    cpt: str
    billed_amount: float
    modifier: str = ""
    units: int = 1
    minutes: int = 0


@dataclass(frozen=True)
class Rejection:
    claim_id: str
    line_no: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"line_no": self.line_no, "reason": self.reason}


@dataclass(frozen=True)
class RuleHit:
    rule_id: str
    requirement_id: str
    rule_version: str
    claim_id: str
    line_nos: tuple[int, ...]
    figures: dict[str, Any]
    threshold_key: str
    threshold_value: Any
    reason: str = ""
    amount_at_risk: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        if not self.reason:
            raise ValueError(f"{self.rule_id} hit has no reason; step 8 must fill it (Article III, AC-003-2)")
        return {
            "rule_id": self.rule_id,
            "requirement_id": self.requirement_id,
            "rule_version": self.rule_version,
            "line_nos": sorted(self.line_nos),
            "figures": dict(self.figures),
            "threshold_key": self.threshold_key,
            "threshold_value": self.threshold_value,
            "reason": self.reason,
            "amount_at_risk": round(self.amount_at_risk, 2),
        }


@dataclass(frozen=True)
class FeatureComparison:
    value: float
    peer_mean: float | None
    peer_std: float | None
    z: float | None
    status: FeatureStatus

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "peer_mean": self.peer_mean,
            "peer_std": self.peer_std,
            "z": self.z,
            "status": self.status.value,
        }


@dataclass(frozen=True)
class PeerComparison:
    provider_id: str
    specialty: str
    peer_group_size: int
    status: PeerStatus
    features: dict[str, FeatureComparison] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "specialty": self.specialty,
            "peer_group_size": self.peer_group_size,
            "status": self.status.value,
            "features": {name: f.to_dict() for name, f in self.features.items()},
        }


@dataclass(frozen=True)
class AnomalyResult:
    percentile: float
    is_outlier: bool

    def to_dict(self) -> dict[str, Any]:
        return {"percentile": self.percentile, "is_outlier": self.is_outlier}


@dataclass(frozen=True)
class ScoreBreakdown:
    rule_points: float
    anomaly_points: float
    floor_applied: bool
    anomaly_suppressed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_points": self.rule_points,
            "anomaly_points": self.anomaly_points,
            "floor_applied": self.floor_applied,
            "anomaly_suppressed": self.anomaly_suppressed,
        }


@dataclass(frozen=True)
class RunContext:
    run_id: str
    as_of_date: date
    config: dict[str, Any]
    config_version: str
    population_id: str


@dataclass
class AgentResult:
    claim_id: str
    risk_score: int
    decision: Decision
    likely_category: Category
    rules_fired: list[str]
    rule_hits: list[RuleHit]
    peer_comparison: PeerComparison
    anomaly: AnomalyResult
    score_breakdown: ScoreBreakdown
    summary: str
    amount_at_risk: float
    rule_versions: dict[str, str]
    config_version: str
    population_id: str
    as_of_date: date
    run_id: str
    rejected_lines: list[Rejection] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "risk_score": self.risk_score,
            "decision": self.decision.value,
            "likely_category": self.likely_category.value,
            "rules_fired": list(self.rules_fired),
            "rule_hits": [h.to_dict() for h in self.rule_hits],
            "peer_comparison": self.peer_comparison.to_dict(),
            "anomaly": self.anomaly.to_dict(),
            "score_breakdown": self.score_breakdown.to_dict(),
            "summary": self.summary,
            "amount_at_risk": round(self.amount_at_risk, 2),
            "rule_versions": dict(self.rule_versions),
            "config_version": self.config_version,
            "population_id": self.population_id,
            "as_of_date": self.as_of_date.isoformat(),
            "run_id": self.run_id,
            "rejected_lines": [r.to_dict() for r in self.rejected_lines],
        }
