# MCP tool contract: `run_fwa_agent`

Feature 001, FR-012. Built in task T040 (Day 6). Constitution Article IX: read-only and logged.

## Signature

```
run_fwa_agent(claim_id: str, as_of_date: str | None = None) -> AgentResult | Error
```

| Argument | Type | Rule |
|---|---|---|
| claim_id | string `^C-\d{6}$` | Required. Must exist in the claims store. |
| as_of_date | string `YYYY-MM-DD` | Optional. Default: the run date, UTC (CL-02). |

## Returns
On success: one result that validates against [agent-result.schema.json](agent-result.schema.json).

On error: `{"error": "<code>", "detail": "<text>"}`.

| Code | When |
|---|---|
| CLAIM_NOT_FOUND | claim_id not in the claims store (AC-012-3) |
| INVALID_ARGUMENT | claim_id or as_of_date fails its pattern |
| CONFIG_ERROR | config fails validation (AC-NFR-003-2) |

## Behavior (AC-012-1 to AC-012-4)

1. Write one line to `runtime.mcp_log` with `ts`, `tool`, `arguments` and `outcome`, on success and on error.
2. Build the scoring population from the claims store only (no batch), compute `population_id`.
3. Run steps 2 to 8 for the claim's lines. Do not run step 9.
4. Return the result.

The tool shall not:
- add or update a queue entry
- write a RESULT entry to the audit log
- write to `claim_lines`, `results`, `queue` or `decisions`
- change any claim's payment status (no such field exists)

## Server rules
- No `print` to stdout in the MCP server; stdout is the protocol. Log to the MCP call log or stderr.
- The SQLite connection is opened read-only (`mode=ro` URI).
- No other tools are in scope for this feature.
