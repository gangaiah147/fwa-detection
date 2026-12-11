# Quickstart: FWA Detection Agent

Feature 001. How to check the feature works once tasks are built. Run in WSL (Ubuntu). Synthetic data only.

## 1. Set up

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[ml,dev]"
python -m pytest -q tests/test_smoke.py
```

## 2. Generate synthetic data (after T011)

```bash
python -m fwa_agent.generate --out data/generated --seed 42
```

## 3. Run the agent on a batch (after T057)

```bash
python -m fwa_agent.pipeline --file tests/fixtures/claims_r3_r7_hit.csv --as-of 2026-12-10
```

Expect one JSON result per claim. For the R3/R7 fixture, check:
- `decision` is `HIGH_RISK_INVESTIGATE` or `MEDIUM_RISK_REVIEW`, never LOW (AC-007-4)
- every entry in `rules_fired` has a matching `rule_hits` entry with `threshold_key` and `threshold_value` (AC-003-2)
- `config_version` equals `version` in `config/thresholds.json`
- the summary names the threshold and amount at risk (AC-008-1)

Run it again with the same `--as-of`: the output must be identical (AC-010-2).

## 4. Check the contract

```bash
python -m pytest -q tests/contract
```

## 5. Check the queue and audit log

```bash
sqlite3 data/runtime/fwa.db "select claim_id, risk_score, status from queue order by risk_score desc limit 10;"
tail -n 3 logs/audit.jsonl
```

## 6. Try the MCP tool (after T040)

Call `run_fwa_agent` with a claim_id from the fixture. Then confirm the queue did not change and `logs/mcp_calls.jsonl` has a new line (AC-012-1, AC-012-2).

## 7. Run the evals (after T060)

```bash
python -m pytest -q tests/evals
```

The report lists precision, recall and FPR per rule, estimated savings and the config version (QG-001 to QG-004).
