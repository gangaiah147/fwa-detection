# Quickstart: live reference data, live thresholds and the SQL console (spec 006)

**Who this is for:** the person running the FWA agent demo on a Windows laptop with Rancher Desktop, and teammates repeating it. Every step below was run on the Rancher deployment on 2026-12-16, and the expected results are what it returned. All data is synthetic.

**What it shows:**
1. The agent keeps everything in one SQLite database: claims, results, the queue, decisions, reference data and thresholds.
2. A person can query and change that data in a SQL console, and the next upload uses the change with no restart.
3. A bad threshold is refused with a clear message and never applied.
4. History (claims, results, decisions) can't be rewritten.

## 0. Before you start

You need:
- Rancher Desktop running, with `kubectl` context `rancher-desktop`.
- A Git Bash window in the repo root.

Run these once per Git Bash window. The first line stops Git Bash turning `/app/...` into a Windows path.

```bash
export MSYS_NO_PATHCONV=1
B=http://localhost:30800
sq() { kubectl exec -n fwa-poc deploy/fwa-agent -c db-console -- sqlite3 -header -column /app/data/runtime/fwa.db "$1"; }
show() { python -c "import sys,json;d=json.load(sys.stdin);[print(r['claim_id'],r['rules_fired'],r['risk_score'],r['decision'],r['likely_category'],r['config_version']) for r in d.get('results',[])] if 'results' in d else print(d)"; }
```

- **`sq "<SQL>"`** runs SQL in the console container. You can paste the same SQL into the browser console instead: http://localhost:30801, Query tab.
- **`show`** prints one line per scored claim from an upload.

### Deploy, or check it's running

The pod should show `2/2 Running` (containers `api` and `db-console`):

```bash
kubectl get pods -n fwa-poc
```

If there is no pod, scale it up:

```bash
kubectl scale deployment/fwa-agent -n fwa-poc --replicas=1
kubectl rollout status deployment/fwa-agent -n fwa-poc
```

If the images are missing, or you changed the code, rebuild and deploy:

```bash
docker build -t fwa-agent:local-$(git rev-parse --short HEAD) .
docker build -t fwa-db-console:0.1.0 deploy/db-console
kubectl apply -f deploy/k8s.yaml
kubectl set image deployment/fwa-agent -n fwa-poc api=fwa-agent:local-$(git rev-parse --short HEAD)
kubectl rollout status deployment/fwa-agent -n fwa-poc
```

### Start from a clean state

Restarting the pod wipes earlier demo uploads and edits. The pod starts again with the data from Git: 5,692 history lines, the reference CSVs and `thresholds.json`.

```bash
kubectl rollout restart deployment/fwa-agent -n fwa-poc
kubectl rollout status deployment/fwa-agent -n fwa-poc
```

| Address | What it is |
|---|---|
| http://localhost:30800/docs | Agent API (Swagger) |
| http://localhost:30801 | SQL console in the browser (sqlite-web) |

## 1. The agent is up and its data is loaded

```bash
curl -s $B/health
curl -s -X POST "$B/reference/reload"
curl -s -X POST "$B/thresholds/reload"
```

Expected:
- `/health` returns `"status":"ok"`, `"config_version":"0.3.0"` and `"stored_lines":5692`.
- `/reference/reload` reports the tables: `members` 800, `providers` 48, `exclusions` 2, `unbundling_pairs` 4, `procedure_age_sex` 4.
- `/thresholds/reload` returns `"rows":54` and `"config_version":"0.3.0"`.

## 2. Look inside the database

```bash
sq ".tables"
sq "SELECT * FROM providers LIMIT 5;"
sq "SELECT * FROM exclusions;"
sq "SELECT path, value_json FROM config_values WHERE path LIKE 'bands.%' OR path LIKE 'risk_score.rule_weights.%';"
```

The tables:
- **Claims and work:** `claim_lines`, `results`, `queue`, `decisions`.
- **Reference data:** `members`, `providers`, `exclusions`, `unbundling_pairs`, `procedure_age_sex`.
- **Thresholds:** `config_values` holds the live values; `config_versions` holds a snapshot of every changed set.
- **Bookkeeping:** `meta`.

## 3. Baseline: score the three sample files

```bash
cd samples/api
for f in fraud abuse waste; do curl -s -F "file=@${f}_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show; done
cd ../..
```

Expected:

| Claim | Rule | Score | Decision | Category |
|---|---|---|---|---|
| C-900001 | R5 excluded provider | 70 | HIGH_RISK_INVESTIGATE | FRAUD |
| C-900002 | R6 service after death | 77 | HIGH_RISK_INVESTIGATE | FRAUD |
| C-900011 | R2 unbundling | 40 | MEDIUM_RISK_REVIEW | ABUSE |
| C-900021 | R1 exact duplicate | 40 | MEDIUM_RISK_REVIEW | WASTE |
| C-900022 | R8 sex mismatch | 40 | MEDIUM_RISK_REVIEW | WASTE |

See the work queue and one full result:

```bash
sq "SELECT claim_id, risk_score, decision, likely_category, status FROM queue ORDER BY risk_score DESC;"
curl -s $B/results/C-900011
```

The result shows the rule, the figures, `amount_at_risk` and `config_version`.

## 4. Change reference data live: add an exclusion (R5)

C-900011 is billed by provider P-1002. Exclude that provider from before the date of service:

```bash
sq "INSERT INTO exclusions (provider_id, exclusion_date, reinstatement_date) VALUES ('P-1002', '2025-01-01', NULL);"
curl -s -F "file=@samples/api/abuse_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
```

Expected: `C-900011 ['R2_UNBUNDLING', 'R5_EXCLUDED_PROVIDER'] 100 HIGH_RISK_INVESTIGATE FRAUD 0.3.0`. No restart was needed, because the agent reloads reference data on every upload.

## 5. Change reference data live: a member's date of death (R6)

```bash
sq "UPDATE members SET date_of_death = '2025-10-01' WHERE member_id = 'M-000002';"
curl -s -F "file=@samples/api/abuse_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
```

Expected: C-900011 now also fires `R6_SERVICE_AFTER_DEATH`, with category FRAUD.

## 6. Undo reference edits from the CSV files in Git

```bash
curl -s -X POST "$B/reference/reload?source=files"
sq "SELECT * FROM exclusions;"
sq "SELECT member_id, date_of_death FROM members WHERE member_id = 'M-000002';"
```

Expected: the reload returns 200 with `imported` counts. The P-1002 exclusion is gone, and M-000002 has no date of death again.

## 7. Tune a threshold live

Raise the R2 rule weight so unbundling alone reaches the HIGH band:

```bash
sq "UPDATE config_values SET value_json = '75' WHERE path = 'risk_score.rule_weights.R2_UNBUNDLING';"
curl -s -X POST "$B/thresholds/reload"
curl -s -F "file=@samples/api/abuse_claims.csv" -F "as_of_date=2025-12-01" $B/upload | show
sq "SELECT id, version, created_at FROM config_versions;"
```

Expected:
- The reload returns `"config_version":"0.3.0+db.N"`. N counts the distinct value sets used since the pod started, so it may be 1, 2 and so on.
- The upload gives `C-900011 ['R2_UNBUNDLING'] 75 HIGH_RISK_INVESTIGATE ABUSE 0.3.0+db.N`.
- `config_versions` has a snapshot for that N, so the result can always be traced to the exact values used.

Lowering a threshold can't turn a flagged claim into LOW: a claim with any rule hit is never scored below the medium band.

## 8. An invalid threshold is refused

Try each of these. Each reload returns HTTP 400 with the reason, and nothing is applied:

```bash
# band order: medium above high
sq "UPDATE config_values SET value_json = '80' WHERE path = 'bands.medium';"
curl -s -w "  [%{http_code}]\n" -X POST "$B/thresholds/reload"
#   {"reason":"CONFIG_INVALID","detail":"bands.medium: must be > 0 and below bands.high"}  [400]

# wrong type
sq "UPDATE config_values SET value_json = '\"high\"' WHERE path = 'bands.medium';"
curl -s -w "  [%{http_code}]\n" -X POST "$B/thresholds/reload"
#   {"reason":"CONFIG_INVALID","detail":"bands.medium: expected int/float, got str"}  [400]

# uploads are refused too, with the same reason, until the value is fixed
curl -s -w "  [%{http_code}]\n" -F "file=@samples/api/abuse_claims.csv" -F "as_of_date=2025-12-01" $B/upload

# fix it
sq "UPDATE config_values SET value_json = '40' WHERE path = 'bands.medium';"
curl -s -X POST "$B/thresholds/reload"
```

Other values that are refused the same way, naming the key:
- `UPDATE config_values SET value_json = '"claim_lines"' WHERE path = 'rules.R2_UNBUNDLING.pair_table';` is rejected, because `claim_lines` is not a reference table. Set it back to `'"unbundling_pairs"'`. Another reference table name, such as `members`, is still accepted (review finding 10).
- `INSERT INTO config_values VALUES ('runtime.database', '"x.db"');` is rejected, because `runtime` is not a tunable section. Run `DELETE FROM config_values WHERE path = 'runtime.database';` afterwards.
- A value that isn't valid JSON can't be saved at all; the table's CHECK refuses it.

## 9. Go back to the thresholds in Git

```bash
curl -s -X POST "$B/thresholds/reload?source=file"
```

Expected: `{"source":"file","rows":54,"config_version":"0.3.0"}`. Every console edit to the thresholds is dropped.

If `config/thresholds.json` itself is broken (for example a missing comma), this call returns 400 with the line and column, and the running values stay as they were. Inside the pod the file comes from the image, so you can see this case only when running the agent locally.

## 10. History can't be rewritten

```bash
sq "DELETE FROM claim_lines;"
#   Error: claim_lines is append-only
sq "UPDATE results SET risk_score = 0;"
#   Error: results is append-only
sq "INSERT INTO members VALUES ('M-12', '1990-01-01', 'M', NULL);"
#   Error: CHECK constraint failed: member_id GLOB ...
```

The same protections apply to `decisions` and `config_versions`. The reference tables check ID formats, sex codes and dates.

## 11. Investigator decision and the audit trail

```bash
curl -s -X POST $B/decisions -H 'Content-Type: application/json' \
  -d '{"claim_id":"C-900011","investigator_id":"INV-01","decision":"NEEDS_MORE_INFO","note":"demo"}'
sq "SELECT claim_id, investigator_id, decision, decided_at FROM decisions;"
kubectl exec -n fwa-poc deploy/fwa-agent -c api -- tail -n 5 /app/logs/audit.jsonl
```

The audit log has an entry for each of these events:
- `RESULT`, for every scored claim, with its `config_version`
- `DECISION`
- `REFERENCE_RELOADED` and `THRESHOLDS_RELOADED`, marked `OK` or `REJECTED`
- `REJECTED_FILE` (for example an upload refused with `CONFIG_INVALID`)

The audit log is on a persistent volume, so unlike the database it survives a pod restart.

## 12. Reset after the demo

```bash
kubectl rollout restart deployment/fwa-agent -n fwa-poc      # clean data again
kubectl scale deployment/fwa-agent -n fwa-poc --replicas=0   # or stop it
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `unable to open database "C:/Program Files/Git/app/..."` | Run `export MSYS_NO_PATHCONV=1` in this Git Bash window. |
| `kubectl: command not found` or no pod | Run commands on the laptop, not inside a pod shell. Check `kubectl config current-context` is `rancher-desktop`. |
| Pod shows `ErrImageNeverPull` or `ImagePullBackOff` | Build the missing image (see "Deploy"). Both images are local. |
| Pod shows `1/2` | Check `kubectl logs deploy/fwa-agent -n fwa-poc -c db-console`, or the same with `-c api`. |
| Console at 30801 shows no tables | The console started before the agent created the database. Run `kubectl rollout restart deployment/fwa-agent -n fwa-poc`. |
| Upload returns 400 `CONFIG_INVALID` | A threshold edit is invalid. The `detail` names the key. Fix it, or run step 9. |
| `/reference/reload` returns 503 `DATABASE_BUSY` | The console is holding a write. Retry in a few seconds. |
| `+db.N` number is not what you expected | N increases with every new set of values since the pod started. Only the pattern matters. |
