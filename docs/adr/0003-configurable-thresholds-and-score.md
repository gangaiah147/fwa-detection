# ADR-0003: Configurable thresholds, score formula and rule-hit floor

Status: Proposed (2026-12-10). Accept with spec 001 review (CL-05, CL-06, CL-07).

## Context
Constitution Article V forbids hard-coded thresholds, weights or bands. Config 0.1.0 left rule thresholds undefined, compared `anomaly.min_signal` with an unspecified scale, let single rule hits score LOW (conflicting with Article I), and made anomaly-only MEDIUM results impossible.

## Decision
1. Every rule's settings live under `rules.<RULE_ID>` in `config/thresholds.json`, with an `enabled` switch. A rule hit's `threshold_key` is the full key path.
2. The anomaly model output is converted to a percentile (0 to 1). Points are `anomaly_weight * (p - min_signal) / (1 - min_signal)` when p >= `min_signal` and the model classes the provider as an outlier (`contamination` "auto"), else 0.
3. Risk score is `min(100, round_half_up(rule_points + anomaly_points))`. When any rule fires, it is raised to at least `bands.medium` and `floor_applied` is recorded. When no rule fires and anomaly points are below `bands.medium`, they are set to 0 and `anomaly_suppressed` is recorded.
4. Config load fails fast when a key is missing or mistyped, a weighted rule has no `rules` block or category, or `anomaly_weight >= bands.high`.
5. Config 0.2.0 sets `min_signal` 0.95, `anomaly_weight` 50 and `contamination` "auto".

## Consequences
- LOW always means no signal found, as Article I states: score 0, no rule fired, no anomaly signal at review level.
- Anomaly alone reaches MEDIUM only for the top 1% of providers and never HIGH, so the ML signal sends work to review, not to investigation (Article II).
- Weights still order results within a band and matter for HIGH, so Day 8 sweeps remain meaningful.
- Any threshold change bumps `config.version` and is visible on every result.
