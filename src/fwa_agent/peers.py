"""Step 4: provider features and peer z-scores (spec 001 FR-004, AC-004-1 to AC-004-3; task T051).

Definition (plan.md section 5): leave-one-out by provider, population std (ddof 0), peers are other
providers of the same specialty that meet the feature's volume minimum. z is undefined with fewer than
`peer.min_group_size` peers or a zero std. Line-level z (P1) uses other providers' lines in the group.
"""

from __future__ import annotations

import math
import statistics
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from datetime import timedelta

from fwa_agent.models import ClaimLine, FeatureComparison, FeatureStatus, PeerComparison, PeerStatus
from fwa_agent.reference import Reference

Key = tuple[str, int]


def _key(line: ClaimLine) -> Key:
    return (line.claim_id, line.line_no)


@dataclass
class _Feature:
    name: str
    value: Callable[[list[ClaimLine]], float]
    volume: Callable[[list[ClaimLine]], int]
    minimum: int


class PeerStats:
    def __init__(self, population: list[ClaimLine], reference: Reference, config: dict) -> None:
        self.config = config
        self.reference = reference
        self.min_group = config["peer"]["min_group_size"]
        rules = config["rules"]
        r3, r7, p1 = rules["R3_EM_UPCODING"], rules["R7_MODIFIER_OVERUSE"], rules["P1_EXCESS_UNITS"]
        em, high = set(r3["em_codes"]), set(r3["high_level_codes"])

        def em_count(ls: list[ClaimLine]) -> int:
            return sum(ln.cpt in em for ln in ls)

        self.features: list[_Feature] = [
            _Feature("em_high_share", lambda ls: sum(ln.cpt in high for ln in ls) / max(1, em_count(ls)),
                     em_count, r3["min_em_lines"]),
            *[_Feature(f"mod_rate_{m}", lambda ls, m=m: sum(ln.modifier == m for ln in ls) / len(ls), len,
                       r7["min_lines"]) for m in r7["modifiers"]],
            _Feature("mean_units", lambda ls: statistics.fmean(ln.units for ln in ls), len, 0),
            _Feature("visits_per_member",
                     lambda ls: len({(ln.member_id, ln.dos) for ln in ls}) / len({ln.member_id for ln in ls}), len, 0),
            _Feature("mean_billed", lambda ls: statistics.fmean(ln.billed_amount for ln in ls), len, 0),
        ]

        self.by_provider: dict[str, list[ClaimLine]] = defaultdict(list)
        for ln in population:
            self.by_provider[ln.provider_id].append(ln)
        self.values: dict[str, dict[str, float]] = {}
        self.volumes: dict[str, dict[str, int]] = {}
        for p, ls in self.by_provider.items():
            self.values[p] = {f.name: f.value(ls) for f in self.features}
            self.volumes[p] = {f.name: f.volume(ls) for f in self.features}

        specialty = reference.providers
        self.units_z_by_line, self.units_mean_by_line = _line_z(
            population, lambda ln: float(ln.units), p1["min_lines"], self.min_group,
            lambda ln: (specialty.get(ln.provider_id, ""), ln.cpt))
        counts = _visit_counts(population, p1["frequency_window_days"])
        self.frequency_z_by_line, self.frequency_mean_by_line = _line_z(
            population, lambda ln: float(counts[_key(ln)]), p1["min_lines"], self.min_group,
            lambda ln: specialty.get(ln.provider_id, ""))
        self.visit_count = counts
        self._comparisons: dict[str, PeerComparison] = {}

    @classmethod
    def build(cls, population: list[ClaimLine], reference: Reference, config: dict) -> PeerStats:
        return cls(population, reference, config)

    def specialty(self, provider_id: str) -> str:
        return self.reference.providers.get(provider_id, "")

    def _feature(self, name: str) -> _Feature:
        return next(f for f in self.features if f.name == name)

    def _peer_values(self, provider_id: str, feature: _Feature) -> list[float]:
        spec = self.specialty(provider_id)
        return [self.values[q][feature.name] for q in sorted(self.by_provider)
                if q != provider_id and self.specialty(q) == spec and self.volumes[q][feature.name] >= feature.minimum]

    def _compare(self, provider_id: str, feature: _Feature) -> FeatureComparison:
        value = self.values[provider_id][feature.name]
        peers = self._peer_values(provider_id, feature)
        mean = statistics.fmean(peers) if peers else None
        std = statistics.pstdev(peers) if peers else None
        if self.volumes[provider_id][feature.name] < feature.minimum or len(peers) < self.min_group:
            return FeatureComparison(value, mean, std, None, FeatureStatus.LOW_VOLUME)
        sd = statistics.pstdev(peers)
        if sd == 0:
            return FeatureComparison(value, mean, std, None, FeatureStatus.ZERO_VARIANCE)
        z = (self.values[provider_id][feature.name] - statistics.fmean(peers)) / sd
        return FeatureComparison(value, mean, std, z, FeatureStatus.OK)

    def peer_group_size(self, provider_id: str) -> int:
        spec = self.specialty(provider_id)
        return sum(1 for q in self.by_provider if q != provider_id and self.specialty(q) == spec)

    def has_peers(self, provider_id: str) -> bool:
        return provider_id in self.by_provider and self.peer_group_size(provider_id) >= self.min_group

    def comparison(self, provider_id: str) -> PeerComparison:
        if provider_id not in self._comparisons:
            self._comparisons[provider_id] = self._build_comparison(provider_id)
        return self._comparisons[provider_id]

    def _build_comparison(self, provider_id: str) -> PeerComparison:
        size = self.peer_group_size(provider_id)
        if not self.has_peers(provider_id):
            return PeerComparison(provider_id, self.specialty(provider_id), size, PeerStatus.INSUFFICIENT_PEERS, {})
        features = {f.name: self._compare(provider_id, f) for f in self.features}
        return PeerComparison(provider_id, self.specialty(provider_id), size, PeerStatus.OK, features)

    def provider_z(self, provider_id: str, feature: str) -> float | None:
        if not self.has_peers(provider_id):
            return None
        return self._compare(provider_id, self._feature(feature)).z

    def feature_values(self, provider_id: str) -> dict[str, float]:
        return dict(self.values[provider_id])

    def units_z(self, line: ClaimLine) -> float | None:
        return self.units_z_by_line.get(_key(line))

    def frequency_z(self, line: ClaimLine) -> float | None:
        return self.frequency_z_by_line.get(_key(line))

    def units_peer_mean(self, line: ClaimLine) -> float | None:
        return self.units_mean_by_line.get(_key(line))

    def frequency_peer_mean(self, line: ClaimLine) -> float | None:
        return self.frequency_mean_by_line.get(_key(line))


def _line_z(lines: list[ClaimLine], value_of: Callable[[ClaimLine], float], min_lines: int, min_peers: int,
            group_of: Callable[[ClaimLine], Hashable]) -> tuple[dict[Key, float | None], dict[Key, float]]:
    """Leave-one-provider-out z per line, and the peer mean it used (FR-P1)."""
    group: dict = defaultdict(lambda: [0, 0.0, 0.0])
    own: dict = defaultdict(lambda: [0, 0.0, 0.0])
    providers: dict = defaultdict(set)
    for ln in lines:
        v, g = value_of(ln), group_of(ln)
        providers[g].add(ln.provider_id)
        for acc in (group[g], own[(g, ln.provider_id)]):
            acc[0] += 1
            acc[1] += v
            acc[2] += v * v
    out: dict[Key, float | None] = {}
    means: dict[Key, float] = {}
    for ln in lines:
        g = group_of(ln)
        a, b = group[g], own[(g, ln.provider_id)]
        n, s, ss = a[0] - b[0], a[1] - b[1], a[2] - b[2]
        if n < min_lines or len(providers[g] - {ln.provider_id}) < min_peers:
            out[_key(ln)] = None
            continue
        mean = s / n
        means[_key(ln)] = mean
        var = max(0.0, ss / n - mean * mean)
        out[_key(ln)] = None if var < 1e-12 else (value_of(ln) - mean) / math.sqrt(var)
    return out, means


def _visit_counts(lines: list[ClaimLine], window_days: int) -> dict[Key, int]:
    """Distinct DOS for the line's member and provider in [dos - (window - 1), dos] (AC-P1-2)."""
    days: dict[tuple[str, str], set] = defaultdict(set)
    for ln in lines:
        days[(ln.member_id, ln.provider_id)].add(ln.dos)
    ordered = {k: sorted(v) for k, v in days.items()}
    out: dict[Key, int] = {}
    for ln in lines:
        ds = ordered[(ln.member_id, ln.provider_id)]
        out[_key(ln)] = bisect_right(ds, ln.dos) - bisect_left(ds, ln.dos - timedelta(days=window_days - 1))
    return out
