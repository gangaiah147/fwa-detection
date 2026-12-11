"""Step 9: queue and audit (spec 001 FR-009, AC-009-1 to AC-009-5; task T056)."""

from __future__ import annotations

from fwa_agent.audit import AuditLog
from fwa_agent.models import AgentResult
from fwa_agent.store import Store


def record(result: AgentResult, store: Store, audit: AuditLog) -> None:
    data = result.to_dict()
    store.save_result(data)
    store.upsert_queue(data)
    audit.append({
        "event": "RESULT", "run_id": result.run_id, "claim_id": result.claim_id,
        "risk_score": result.risk_score, "decision": result.decision.value,
        "likely_category": result.likely_category.value, "rules_fired": result.rules_fired,
        "rule_versions": result.rule_versions, "config_version": result.config_version,
        "population_id": result.population_id, "as_of_date": result.as_of_date.isoformat(),
    })
