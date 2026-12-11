"""Step 5: provider anomaly score with Isolation Forest (spec 001 FR-005, AC-005-1, AC-005-2; task T052).

Percentile: providers ranked by anomaly (ties by provider_id), (rank - 1) / (n - 1), 1 = most anomalous.
is_outlier: IsolationForest.predict == -1 with `anomaly.contamination` from config (CL-06).
fraud_label and scheme never reach this module (NFR-006).
"""

from __future__ import annotations

from fwa_agent.models import AnomalyResult, ClaimLine
from fwa_agent.peers import PeerStats
from fwa_agent.reference import Reference


def score_anomaly(population: list[ClaimLine], reference: Reference, config: dict,
                  peers: PeerStats | None = None) -> dict[str, AnomalyResult]:
    from sklearn.ensemble import IsolationForest  # imported lazily: heavy, only needed at step 5

    peers = peers or PeerStats.build(population, reference, config)
    providers = sorted(peers.by_provider)
    if not providers:
        return {}
    if len(providers) == 1:
        return {providers[0]: AnomalyResult(0.0, False)}
    names = [f.name for f in peers.features]
    matrix = [[peers.values[p][n] for n in names] for p in providers]
    cfg = config["anomaly"]
    model = IsolationForest(n_estimators=cfg["n_estimators"], contamination=cfg["contamination"],
                            random_state=cfg["random_state"])
    model.fit(matrix)
    scores = model.score_samples(matrix)  # lower = more anomalous
    outlier = model.predict(matrix)
    order = sorted(range(len(providers)), key=lambda i: (-scores[i], providers[i]))  # least anomalous first
    n = len(providers)
    return {providers[i]: AnomalyResult(rank / (n - 1), bool(outlier[i] == -1))
            for rank, i in enumerate(order)}
