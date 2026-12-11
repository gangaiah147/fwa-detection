# Research: FWA Detection Agent

Feature 001. Records the options considered for each open clarification and design choice, and why the proposed answer was picked. The reviewer accepts or changes each item in [spec.md](spec.md) section 11; this file explains the trade-offs.

## R-01 Result per claim or per line (CL-01)

| Option | For | Against |
|---|---|---|
| Per line | Matches how rules fire | Investigators work claims, not lines. `claim_id` key would repeat. Queue fills with near-identical rows. |
| **Per claim (proposed)** | One queue row per unit of work. Contract stays keyed by `claim_id`. | Needs `line_no` on input so hits can point at lines. |

Lines are rejected individually (FR-002), so a claim with one bad line is still scored on its good lines and the result lists the rejected ones.

## R-02 As-of date (CL-02)

"Future DOS" needs a reference date. Using the wall clock makes reruns non-reproducible (AC-010-2): a claim valid today could be rejected differently tomorrow, and R8 age checks shift. A per-run `as_of_date`, defaulting to the run date and recorded on the result, keeps reruns exact. File date was rejected because JSON uploads carry no reliable file date.

## R-03 Where peer rules run, and the scoring population (CL-03)

R3, R7 and P1 all compare a provider with peers, so they need step 4's statistics. Running them in step 3 would mean computing peer statistics twice or reordering the nine steps. Proposed: step 3 runs claim-level rules (R1, R2, R4, R5, R6, R8); step 4 computes peer statistics and runs the peer rules. The step order and names from the original flow stay the same.

Peer statistics on a single uploaded batch are unstable (a one-claim upload through MCP has no peers at all). Proposed: a scoring population of the claims store (seeded from the synthetic history) plus the batch. `population_id` is a SHA-256 over the canonical, sorted line keys and values of that population, so an auditor can confirm two runs used the same data.

Peer z-scores use leave-one-out (the provider is excluded from its own peer mean and standard deviation), so a large outlier does not hide itself by inflating the mean. `peer.min_group_size` counts peers after leave-one-out.

## R-04 Requirement ID on a rule hit (CL-04)

Options: cite FR-003 for every rule (too coarse for Article III), or per-rule IDs. Proposed: FR-R1 to FR-R8 and FR-P1. Both R1 variants share FR-R1 because they share one matching procedure.

## R-05 Config key layout (CL-05)

`rules.<RULE_ID>.<param>` keeps each rule's settings together, lets `enabled` switch a rule off for a sweep, and gives `threshold_key` a predictable value. Code lists (E/M codes, modifiers) live in config too, because they are tuning choices, not logic.

Match rules (R1, R2, R5, R6, R8) have no numeric threshold. Their `threshold_key` names the config key that defines the match (match fields, reference table, grace days), so every hit still names what it crossed.

## R-06 Anomaly scale and floor (CL-06)

scikit-learn's `IsolationForest.score_samples` returns negative scores on an arbitrary scale that shifts with the population. Comparing `min_signal` with that raw score would be unstable. Proposed: rank providers by anomaly score and convert to a percentile from 0 to 1 (1 = most anomalous), then compare `min_signal` with the percentile.

Config 0.1.0 had `min_signal` 0.5 and `anomaly_weight` 30 applied to the raw percentile. Under that, half of all providers picked up points, and anomaly alone could never reach MEDIUM (30 < 40), so AC-CAT-2 (`UNCLASSIFIED_ANOMALY`) was unreachable. Proposed 0.2.0:

```
anomaly_points = anomaly_weight * (p - min_signal) / (1 - min_signal)   if p >= min_signal, else 0
min_signal = 0.95   (matches contamination 0.05)
anomaly_weight = 50
```

Effects: the bottom 95% of providers add 0 points; anomaly alone reaches MEDIUM at p >= 0.99 and can never reach HIGH (50 < 70). That keeps an unexplained ML signal at "review", not "investigate" (Article II), and makes AC-CAT-2 reachable.

Two refinements from `/speckit-analyze`:

- **Percentile alone is relative (finding C3).** The top-ranked provider always has p = 1.0, so it would be queued in every population however normal it is. A numeric `contamination` does not help: it also marks a fixed share as outliers. Points therefore also need `is_outlier` from `predict` with `contamination` "auto", which uses the fixed offset from the original Isolation Forest paper, an absolute cutoff. When no provider is a real outlier, no anomaly points are awarded.
- **LOW must mean no signal (finding D1, Article I).** Without suppression, a claim with no rule hit and p between 0.95 and 0.99 scored 1 to 39 points and was LOW while carrying a signal. With no rule hit, anomaly points below `bands.medium` are set to 0 and `anomaly_suppressed` is recorded. Every LOW result has score 0. The raw percentile stays visible in `anomaly.percentile` for audit.

Provider features for the model are the same features used in peer comparison (see [data-model.md](data-model.md) section 4). `fraud_label` and `scheme` are never features (NFR-006).

## R-07 Can a rule hit end in LOW (CL-07)

Together with the R-06 suppression, this gives one invariant: LOW if and only if risk score is 0, no rule fired and no anomaly signal reached review.

| Option | Effect |
|---|---|
| **(a) Floor at `bands.medium` when any rule fires (proposed)** | One clear invariant, no constraint on weight tuning, LOW keeps meaning "no signal found". `floor_applied` in the breakdown keeps it explainable. |
| (b) Every rule weight >= `bands.medium` | Same outcome but makes weight tuning meaningless for the low-weight rules and is easy to break in a sweep. |
| (c) Amend Article I | Needs trainer approval and weakens the meaning of LOW for investigators. |

## R-08 Rule versions (CL-08)

One version for the whole rule set would force a bump on every rule change and hide which rule changed. Per-rule semantic versions declared next to the rule's code (a class attribute) put the version where the logic changes. Thresholds are already versioned by `config_version`, so a rule version bumps only on logic change.

## R-09 Category precedence (CL-09)

Highest summed weight lets two weak abuse signals outrank one strong fraud signal, which sends a likely fraud case down the abuse path. Precedence FRAUD > ABUSE > WASTE matches SIU triage practice of handling the most serious indicator first. The config already holds this order.

## R-10 MCP runs (CL-10)

Article IX says MCP tools are read-only. Queuing or writing a result audit entry from MCP would make a developer's exploratory call show up in the investigator queue. Proposed: compute-only, with the tool call logged to a separate MCP call log. A developer who wants a queued result uploads the claim through the normal path.

## R-11 Performance target (CL-11)

10,000 lines against 100,000 population lines is the expected Day 8 eval size. The Isolation Forest on a few hundred providers with 200 trees trains in well under a second; the cost is in pandas group-bys for peer features and R1 matching, both linear in population size. 60 seconds leaves room for an untuned first build.

## R-12 Quality gates and savings (CL-12, CL-13)

90% recall per scheme stops a weak rule from hiding behind strong ones in an overall average. 5% FPR keeps the queue workable for a small SIU team. Both are proposals; Day 8's threshold sweep (T061) confirms or adjusts them. Estimated savings counts only true positives that reached the queue, so false positives never inflate it.

These targets are training-exercise values, not industry benchmarks.

## R-13 Storage

| Store | Choice | Why |
|---|---|---|
| Claims store, results, queue, decisions | SQLite via standard library `sqlite3`, parameterized queries only | No server, ships in the container, supports the queue updates in AC-009-4. |
| Audit log | Append-only JSON Lines file | Easy to read, hard to edit by accident, matches NFR-008. |
| MCP call log | Separate JSON Lines file | Keeps exploratory calls out of the result audit (CL-10). |
