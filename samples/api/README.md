# Sample upload files (synthetic only)

These files test the deployed FWA Detection Agent API. All IDs are synthetic and come from `data/reference/` and the seed-42 claim history built into the image.

| File | Claim | What is planted | Expected result |
|---|---|---|---|
| fraud_claims.csv | C-900001 | Provider P-1012 is on the exclusion list from 2025-07-20; service on 2025-11-03 (R5) | 70, HIGH_RISK_INVESTIGATE, FRAUD |
| fraud_claims.csv | C-900002 | Member M-000026 died 2025-08-16; service on 2025-10-01 (R6) | 70 or more, HIGH_RISK_INVESTIGATE, FRAUD |
| abuse_claims.csv | C-900011 | 93000 and component 93010 billed on the same day, no modifier (R2) | 40, MEDIUM_RISK_REVIEW, ABUSE |
| waste_claims.csv | C-900021 | Exact repeat of history claim C-000001 line 1 (R1 exact duplicate) | 40, MEDIUM_RISK_REVIEW, WASTE |
| waste_claims.csv | C-900022 | 77067 (allowed sex F) billed for male member M-000001 (R8) | 40, MEDIUM_RISK_REVIEW, WASTE |

A single rule worth less than 40 points is raised to the review band (40) because a rule fired. R6 can score above 70 when the provider is also an anomaly-model outlier.

## Upload

```bash
B=http://localhost:30800
curl -s $B/health
curl -s -F "file=@fraud_claims.csv" -F "as_of_date=2025-12-01" $B/upload
curl -s -F "file=@abuse_claims.csv" -F "as_of_date=2025-12-01" $B/upload
curl -s -F "file=@waste_claims.csv" -F "as_of_date=2025-12-01" $B/upload
curl -s $B/queue
curl -s $B/results/C-900001
curl -s -X POST $B/decisions -H 'Content-Type: application/json' \
  -d '{"claim_id":"C-900001","investigator_id":"INV-01","decision":"NEEDS_MORE_INFO","note":"test"}'
```

Interactive docs: http://localhost:30800/docs

## Writing your own file

CSV header (JSON list of objects with the same keys also works):

```
claim_id,line_no,member_id,provider_id,dos,cpt,billed_amount,modifier,units,minutes
```

- `claim_id` is `C-` plus 6 digits. Use new IDs (for example C-9xxxxx). Re-sending an identical line rescores it; sending a changed line under a stored `claim_id` and `line_no` is rejected with `CONFLICTING_RESUBMISSION`.
- `member_id` and `provider_id` must exist in `data/reference/members.csv` and `providers.csv`, or the line is rejected with `UNKNOWN_REFERENCE`.
- `dos` must not be after `as_of_date` (default: today, UTC).
- `fraud_label` and `scheme` columns are dropped on upload and never used.

The store is in-pod (`emptyDir`): restarting the pod resets results, queue and audit log, and reseeds the history.

## SQL console and live reference data (spec 006)

Reference data and thresholds live in the agent's SQLite database and are reloaded on every upload. Query or change them in the console sidecar at http://localhost:30801, or in a terminal with `kubectl exec -it deploy/fwa-agent -n fwa-poc -c db-console -- sqlite3 -header -column /app/data/runtime/fwa.db`. `POST /reference/reload` shows what is loaded; `?source=files` re-imports `data/reference/*.csv`. `POST /thresholds/reload` validates the live thresholds and returns 400 `CONFIG_INVALID` naming any bad value; `?source=file` reloads `config/thresholds.json`. Demo script: [specs/006-sqlite-live-data/quickstart.md](../../specs/006-sqlite-live-data/quickstart.md).
