# Quickstart: FWA Detection Agent demo

Feature 001. A step-by-step demo of the agent running in Rancher Desktop, with the important test cases and what each one shows. Every ID, member, provider and amount is synthetic.

Each case has three parts:
- **Run**: the command to type.
- **Expect**: what comes back. These values were checked on a freshly restarted pod.
- **Tell the audience**: a plain-language explanation of the result.

Live reference data, live thresholds and the SQL console are covered in [specs/006-sqlite-live-data/quickstart.md](../006-sqlite-live-data/quickstart.md). Run this demo first, then that one.

## The message for the audience

The agent reads a file of medical claims and gives each claim a risk score from 0 to 100. Each score comes with the rules that fired, the figures behind them, the dollar amount at risk and a likely category (Fraud, Waste or Abuse). Claims that need a look go into a ranked queue for an investigator.

Three points to repeat during the demo:
1. **It flags, it never decides.** The agent cannot deny, hold, approve or adjust a claim. A person makes every decision (constitution Article I).
2. **Every flag explains itself.** It carries the rule ID, the spec ID, a reason with numbers, the threshold used, the amount at risk and the config version (Article III).
3. **No AI black box.** The product uses fixed rules, peer statistics and one anomaly model (Isolation Forest). It does not use an LLM, and it needs no API keys.

## 0. Before you start

Open a Git Bash terminal in the repo root.

```bash
export MSYS_NO_PATHCONV=1          # stops Git Bash rewriting /app/... paths for kubectl
cd samples/api
B=http://localhost:30800
show() { python -c "
import sys,json;d=json.load(sys.stdin)
for r in d.get('results',[]): print(r['claim_id'], r['rules_fired'], r['risk_score'], r['decision'], r['likely_category'], '\$'+str(r['amount_at_risk']))
for x in d.get('rejected_lines',[]): print('REJECTED', x['claim_id'], 'line', x['line_no'], x['reason'])
if 'results' not in d: print(json.dumps(d, indent=2))"; }
```

`show` prints one line per claim, so the screen stays readable. To see the full JSON, leave off `| show`.

Start from a clean pod, so the numbers match this guide:

```bash
kubectl rollout restart deployment/fwa-agent -n fwa-poc
kubectl rollout status deployment/fwa-agent -n fwa-poc
curl -s $B/health
```

**Expect:** `{"status":"ok", ...}`.

**Tell the audience:** "The agent runs as a container in a local Kubernetes cluster. On start it loads a synthetic history of about 5,700 claim lines, so it knows what normal billing looks like for each specialty."

Every upload below uses `as_of_date=2025-12-01`. That fixes the "today" the agent uses, so the results are the same on every run.

Interactive API docs (useful for showing the endpoints): http://localhost:30800/docs

## 1. Fraud cases

### Case 1: excluded provider (R5)

```bash
curl -s -F "file=@fraud_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
```

**Expect:**
```
C-900001 ['R5_EXCLUDED_PROVIDER'] 70 HIGH_RISK_INVESTIGATE FRAUD $107.0
C-900002 ['R6_SERVICE_AFTER_DEATH'] 77 HIGH_RISK_INVESTIGATE FRAUD $95.0
```

**Tell the audience (C-900001):** "Provider P-1012 was put on the exclusion list on 2025-07-20. This claim is for a service on 2025-11-03, after the exclusion started. An excluded provider should not be paid, so the agent scores it HIGH and sends it to an investigator."

### Case 2: service after the member's death (R6)

Same upload as Case 1.

**Tell the audience (C-900002):** "The member died on 2025-08-16. This claim bills a visit on 2025-10-01, 46 days later. The R6 rule alone gives 70. The score is 77 because the anomaly model also found this provider's billing pattern unusual, and that added 7 points."

### Case 3: impossible day (R4)

```bash
curl -s -F "file=@more_fraud_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
```

**Expect:**
```
C-920001 ['R4_IMPOSSIBLE_DAY'] 45 MEDIUM_RISK_REVIEW FRAUD $237.0
C-920002 ['R1_DUPLICATE_ALTERED'] 45 MEDIUM_RISK_REVIEW FRAUD $199.0
```

**Tell the audience (C-920001):** "Provider P-1005 billed 800 timed minutes on one line and 700 on another, on the same day. That is 1,500 minutes, more than the 1,440 minutes in a day. No one can do that, so it is a fraud signal."

### Case 4: altered duplicate (R1 altered)

Same upload as Case 3.

**Tell the audience (C-920002):** "This line matches an earlier claim, C-000001, on member, provider, date and procedure. Only the billed amount changed. Resubmitting the same service at a new price is a classic fraud pattern, so the agent marks it as Fraud, not Waste."

## 2. Abuse cases

### Case 5: unbundling (R2)

```bash
curl -s -F "file=@abuse_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
```

**Expect:**
```
C-900011 ['R2_UNBUNDLING'] 40 MEDIUM_RISK_REVIEW ABUSE $18.0
```

**Tell the audience:** "93000 is a complete ECG. 93010 is just the reading of an ECG, which is already part of 93000. Billing both on the same day with no modifier means paying twice for the reading. The amount at risk is the $18 component."

### Case 6: E/M upcoding against peers (R3)

```bash
curl -s -F "file=@peer_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
```

**Expect:**
```
C-910001 ['R3_EM_UPCODING'] 40 MEDIUM_RISK_REVIEW ABUSE $210.0
C-910002 ['R7_MODIFIER_OVERUSE'] 70 HIGH_RISK_INVESTIGATE ABUSE $95.0
C-910003 ['P1_EXCESS_UNITS'] 40 MEDIUM_RISK_REVIEW WASTE $480.0
C-910005 [] 0 LOW_RISK_CLEAN NONE $0
```

Show the reason for C-910001:

```bash
curl -s $B/results/C-910001 | python -m json.tool
```

**Expect** in `rule_hits[0].reason`: "provider billed 99214/99215 codes on 69% of E/M lines vs 22% peer average (z = 6.12, threshold 3.0), amount at risk $210.00."

**Tell the audience:** "The 99215 code on this claim isn't wrong on its own. What stands out is the provider's history: 69% of their office visits are billed at the two highest levels, while other family medicine providers average 22%. That is about 6 standard deviations above the peers, and the review threshold is 3. The agent compares each provider only with providers in the same specialty, and leaves the provider out of their own peer average."

### Case 7: modifier 25 overuse (R7)

From the same upload as Case 6.

**Tell the audience (C-910002):** "Modifier 25 allows a separate payment for an extra service on the same day. This provider uses it on 26% of lines, while peers average 4% (z = 11.6). The score is 70, HIGH, because the anomaly model also flagged this provider strongly."

## 3. Waste cases

### Case 8: exact duplicate (R1 exact)

```bash
curl -s -F "file=@waste_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
```

**Expect:**
```
C-900021 ['R1_DUPLICATE_EXACT'] 40 MEDIUM_RISK_REVIEW WASTE $142.89
C-900022 ['R8_AGE_SEX_MISMATCH'] 40 MEDIUM_RISK_REVIEW WASTE $180.0
```

**Tell the audience (C-900021):** "This line repeats an earlier claim, C-000001, on every field, including the amount. That is usually a billing system error, not intent, so the category is Waste. Compare it with Case 4, where the amount changed and the category is Fraud."

### Case 9: procedure does not fit the member (R8)

Same upload as Case 8.

**Tell the audience (C-900022):** "77067 is a screening mammogram, which the reference table allows for female members. This member is male. The rule names the procedure table it used, so the investigator can check it."

### Case 10: excess units (P1)

From the `peer_claims.csv` upload in Case 6.

**Tell the audience (C-910003):** "97112 is a physical therapy code billed in 15-minute units. Physical therapists in the history bill about 2.4 units per line. This line bills 12 (z = 8.4). That points to overuse, so the category is Waste."

## 4. A clean claim

From the Case 6 upload: `C-910005 [] 0 LOW_RISK_CLEAN NONE`.

**Tell the audience:** "This is an ordinary 99213 office visit by a provider with normal billing. No rule fires and the score is 0, so it does not go to the queue. Most real claims look like this. The agent keeps investigators' time for the few that don't."

## 5. Explainability: one flag in full

```bash
curl -s $B/results/C-910001 | python -m json.tool
```

Point at these fields:

| Field | Value | What it means |
|---|---|---|
| `rule_hits[].rule_id` / `requirement_id` | `R3_EM_UPCODING` / `FR-R3` | Which rule fired and which requirement defines it |
| `rule_hits[].threshold_key` / `threshold_value` | `rules.R3_EM_UPCODING.z_threshold` / 3.0 | The setting used, read from config and not hard-coded |
| `rule_hits[].reason` | "69% ... vs 22% peer average (z = 6.12 ...)" | The figures behind the flag |
| `amount_at_risk` | 210.0 | Dollars under question |
| `score_breakdown` | rule 25, anomaly 7.45, floor applied | The rule gave 25 points and the anomaly model gave 7. A rule fired, so the score was raised to the review floor of 40 |
| `peer_comparison` | P-1001, FAMILY_MEDICINE, peer group of 11 | The peer group used for the comparison |
| `config_version` | `0.3.0` | The exact threshold set that produced this result |

**Tell the audience:** "An investigator sees why a claim was flagged without asking a data scientist. An auditor can reproduce the result later from the config version."

## 6. The investigator queue

```bash
curl -s $B/queue | python -c "
import sys,json
for q in json.load(sys.stdin): print(q['claim_id'], q['risk_score'], q['status'])"
```

**Expect** (highest risk first):
```
C-900002 77 OPEN
C-900001 70 OPEN
C-910002 70 OPEN
C-920001 45 OPEN
C-920002 45 OPEN
C-910001 40 OPEN
C-900022 40 OPEN
C-900021 40 OPEN
C-910003 40 OPEN
C-900011 40 OPEN
```

The order of claims with equal scores may differ. The LOW claims (C-910005 and later C-930005) are not in the queue.

**Tell the audience:** "The investigator starts at the top. Ten claims out of a dozen uploaded is high because this demo file is made of planted problems. In real data, most claims score LOW."

## 7. Investigator decisions (a person decides)

```bash
dec() { curl -s -X POST $B/decisions -H 'Content-Type: application/json' \
  -d "{\"claim_id\":\"$1\",\"investigator_id\":\"INV-01\",\"decision\":\"$2\",\"note\":\"demo\"}"; echo; }

dec C-900001 CONFIRMED          # 201, queue entry CLOSED
dec C-900021 NOT_FRAUD          # 201, queue entry CLOSED
dec C-910001 NEEDS_MORE_INFO    # 201, queue entry stays OPEN
dec C-910005 CONFIRMED          # 404 NOT_IN_QUEUE (a LOW claim)
dec C-900011 APPROVE            # 422 INVALID_DECISION
curl -s "$B/queue?status=CLOSED"
```

**Tell the audience:**
- "Only a person closes a queue entry. The agent records the investigator's ID, decision and note, and the decisions table can't be changed afterwards."
- "NEEDS_MORE_INFO keeps the case open."
- "A LOW claim was never queued, so there is nothing to decide on."
- "APPROVE is rejected. The only choices are CONFIRMED, NOT_FRAUD and NEEDS_MORE_INFO. The agent has no way to approve or deny payment. That is by design."

## 8. Bad input is rejected, not guessed

```bash
curl -s -F "file=@invalid_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
```

**Expect:**
```
C-930005 [] 0 LOW_RISK_CLEAN NONE $0
REJECTED C-930001 line 1 UNKNOWN_REFERENCE:member_id
REJECTED C-930002 line 1 UNKNOWN_REFERENCE:provider_id
REJECTED C-930003 line 1 FUTURE_DOS
REJECTED C-930004 line 1 INVALID_VALUE:dos
REJECTED C-900011 line 1 CONFLICTING_RESUBMISSION
```

**Tell the audience:** "One bad line doesn't stop the file. Each bad line is rejected with a reason, and the good line (C-930005) is still scored:"
- "M-999999 and P-9999 aren't in the reference data."
- "2025-12-15 is after the as-of date."
- "2025-13-01 isn't a date."
- "C-900011 line 1 was already stored with different content. Changing a stored claim line is refused, so history can't be rewritten quietly."

Whole-file errors:

```bash
printf 'claim_id,member_id\nC-930010,M-000001\n' > bad_header.csv
curl -s -F "file=@bad_header.csv" -F "as_of_date=2025-12-01" $B/upload | show   # REJECTED C-930010 line 0 MISSING_FIELD:line_no
printf '' > empty.csv
curl -s -F "file=@empty.csv" $B/upload; echo                                    # {"reason":"UNPARSEABLE",...}
curl -s -F "file=@fraud_claims.csv" -F "as_of_date=2030-01-01" $B/upload; echo  # {"reason":"INVALID_REQUEST","detail":"as_of_date is after today (UTC)"}
rm bad_header.csv empty.csv
```

The two scratch files go in the current folder, not `/tmp`, because `MSYS_NO_PATHCONV=1` stops Git Bash translating `/tmp` for curl.

**Tell the audience:** "A file with a missing column or no content is refused with a clear reason. A future as-of date is refused too, so no one can score claims against a date that hasn't happened yet."

## 9. Same input, same answer

```bash
curl -s -F "file=@fraud_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
```

**Expect:** the same two lines as Case 1, with the same scores, reasons and amounts.

**Tell the audience:** "The rules, the peer statistics and the model use fixed inputs and a fixed random seed. The same file and the same date always give the same result. That makes every flag reproducible for an audit."

## 10. The audit log

```bash
kubectl exec deploy/fwa-agent -n fwa-poc -c api -- tail -n 5 /app/logs/audit.jsonl
kubectl exec deploy/fwa-agent -n fwa-poc -c api -- sh -c \
  "grep -o '\"event\": *\"[A-Z_]*\"' /app/logs/audit.jsonl | sort | uniq -c"
```

**Expect:** the last lines show this demo's `REJECTED_LINE`, `RESULT` and `DECISION` events. The counts also include `SEEDED` and `REJECTED_FILE`, plus `REFERENCE_RELOADED` and `THRESHOLDS_RELOADED` if the spec 006 demo has run.

**Tell the audience:** "Every result, every rejection and every investigator decision is written to an append-only log, with the run ID and config version. The log is on its own persistent volume, so it survives pod restarts. The counts here include earlier runs."

## 11. Reset

```bash
kubectl rollout restart deployment/fwa-agent -n fwa-poc
kubectl rollout status deployment/fwa-agent -n fwa-poc
```

The database is inside the pod (`emptyDir`), so a restart clears uploads, results, the queue and decisions, and reseeds the history, reference data and thresholds. The audit log is on a persistent volume and is kept on purpose. Restart between rehearsals.

## Expected results at a glance

Uploaded on a clean pod in the order of this guide (fraud, more_fraud, abuse, peer, waste, invalid), with `as_of_date=2025-12-01`. Accepted lines join the history, so a different order can move a z-score slightly (for example 6.12 vs 6.18 for C-910001). The rules fired, scores and decisions stay the same.

| # | File | Claim | Rule | Score | Decision | Category | At risk |
|---|---|---|---|---|---|---|---|
| 1 | fraud_claims.csv | C-900001 | R5 excluded provider | 70 | HIGH | FRAUD | $107.00 |
| 2 | fraud_claims.csv | C-900002 | R6 service after death | 77 | HIGH | FRAUD | $95.00 |
| 3 | more_fraud_claims.csv | C-920001 | R4 impossible day | 45 | MEDIUM | FRAUD | $237.00 |
| 4 | more_fraud_claims.csv | C-920002 | R1 altered duplicate | 45 | MEDIUM | FRAUD | $199.00 |
| 5 | abuse_claims.csv | C-900011 | R2 unbundling | 40 | MEDIUM | ABUSE | $18.00 |
| 6 | peer_claims.csv | C-910001 | R3 E/M upcoding | 40 | MEDIUM | ABUSE | $210.00 |
| 7 | peer_claims.csv | C-910002 | R7 modifier 25 overuse | 70 | HIGH | ABUSE | $95.00 |
| 8 | waste_claims.csv | C-900021 | R1 exact duplicate | 40 | MEDIUM | WASTE | $142.89 |
| 9 | waste_claims.csv | C-900022 | R8 age/sex mismatch | 40 | MEDIUM | WASTE | $180.00 |
| 10 | peer_claims.csv | C-910003 | P1 excess units | 40 | MEDIUM | WASTE | $480.00 |
| 11 | peer_claims.csv | C-910005 | none | 0 | LOW | NONE | $0 |
| 12 | invalid_claims.csv | C-930005 | none | 0 | LOW | NONE | $0 |
| 13 | invalid_claims.csv | C-930001 to C-930004, C-900011 | rejected lines | | | | |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `curl: (7) Failed to connect` | Pod not ready, or scaled to 0 | `kubectl scale deployment/fwa-agent -n fwa-poc --replicas=1`, then `kubectl rollout status ...` |
| `kubectl exec` says `/app/...` not found, or shows a `C:/Program Files/Git/app/...` path | Git Bash path rewriting | `export MSYS_NO_PATHCONV=1` |
| Scores differ from this guide | Earlier uploads or threshold edits in the same pod | Restart the pod (section 11) |
| A changed sample line comes back `CONFLICTING_RESUBMISSION` | The same claim ID and line number were stored earlier with other content | Use a new claim ID, or restart the pod |
| P1 does not fire for a code you picked | Every peer line has the same unit count, so the spread is zero and no z-score can be computed (by design) | Use a code whose units vary among peers, such as 97112 |

## Developer checks (not for the audience)

```bash
.venv/bin/python -m pytest -q                      # full suite
.venv/bin/python -m pytest -q tests/contract       # result contract
.venv/bin/python -m pytest -q tests/evals          # precision, recall and FPR per rule (QG-001 to QG-004)
```
