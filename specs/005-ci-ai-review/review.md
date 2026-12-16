# Review log: CI AI review

Feature 005. Each finding: source, severity (P0 to P3, github-code-review skill), status.

## Round 1: Code Review Agent, working tree on e089fc0 (2026-12-15)

Result: changes requested. Build Agent on the same tree: PASS 7 of 7 (1092 tests, 96% coverage).

| # | Sev | Finding | File | Status |
|---|---|---|---|---|
| 1 | P1 | Review gate passes on label events with no AI review of the head commit | review-gate.yml | Fixed |
| 2 | P2 | `GROQ_API_KEY` reachable by a same-repo PR that edits the workflow file | review-gate.yml | Accepted risk, documented in spec section 5 (spend limit, rotation). Person to confirm |
| 3 | P2 | Gate treats `cancelled` as a pass | review-gate.yml | Fixed |
| 4 | P2 | `http.client` errors escape `call_llm`, exit 1 not 5 | tools/ci_review.py | Fixed |
| 5 | P3 | `exclude_paths` misses nested `.env`, case-sensitive | tools/ci_review.py | Fixed |
| 6 | P3 | CI label may equal the `/deliver` label | tools/ci_review.py | Fixed |
| 7 | P3 | Truncated reviews pass the gate | tools/ci_review.py | Fixed |
| 8 | P3 | LLM output trusted verbatim (prompt injection, @mentions) | tools/ci_review.py | Fixed; injection limit noted in section 5 |
| 9 | P3 | Quickstart override steps and tasks.md status out of date | quickstart.md, tasks.md | Fixed |

After fixes: 1195 tests pass, ruff clean. Round 2 hardening was cut short at the user's request (POC); no second agent review run.

## T509: first real run (PR #4, 2026-12-16)

The `AI review` job reached Groq and got HTTP 413: the request (about 20,700 tokens) was over the free tier's 8,000 tokens per minute. Exit 5, nothing posted, Review gate failed (fails closed, as designed). Fix: `max_diff_chars` 60000 to 8000 and `max_tokens` 8000 to 3000 in `.claude/deliver.json`. See quickstart "Sizing for the Groq free tier". Rerun pending.
