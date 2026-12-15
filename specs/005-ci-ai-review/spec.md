# Feature spec: CI AI review on every PR

| Field | Value |
|---|---|
| Feature ID | 005-ci-ai-review |
| Status | DRAFT (2026-12-15). Needs review before merge. |
| Governed by | `.specify/memory/constitution.md` (Articles IV, VI, VIII, X) |
| Depends on | 004 (`tools/post_review.py`, Review gate, `github-code-review` skill) |

## 1. Summary
Spec 004 reviews a change only when a developer runs `/deliver` in Claude Code. This feature adds a second reviewer that runs on its own in GitHub Actions on every PR, with no laptop or Claude Code session. It sends the PR diff to an LLM over an OpenAI-compatible chat API (Groq by default), asks for findings in the same JSON format as the Code Review Agent, and posts them through the 004 posting code: inline comments, P0 to P3, and a blocking label.

```
PR opened or new commits
  job "AI review"   (review-gate.yml)
    read diff -> drop excluded paths -> send diff + skill + project rules to the LLM
    parse findings JSON -> post one PR review with inline comments
    P0/P1 found  -> add label "ai-blocked", job fails
    clean        -> remove "ai-blocked"
  job "Review gate" (runs after "AI review")
    fails if "AI review" failed, or the PR has label "blocked" or "ai-blocked"
```

Combined approach: `/deliver` stays the local loop (tests first, implementation, Claude review, Build Agent). The CI reviewer is an independent second opinion on every PR, including PRs not made by `/deliver`.

The LLM is used only in CI tooling. The FWA Detection Agent is unchanged and still uses no LLM (Article IV).

## 2. User stories

| ID | As a... | I want... | So that... |
|---|---|---|---|
| US-501 | Reviewer | every PR reviewed automatically, without anyone running a command | no PR skips review |
| US-502 | Developer | the CI review in the same format as `/deliver` (inline, P0 to P3) | I read one kind of review |
| US-503 | Reviewer | the CI reviewer unable to clear a block set by the local review | two reviewers can't undo each other |
| US-504 | Security reviewer | the API key and the data sent to the LLM kept under control | nothing leaks |

## 3. Requirements: reviewer tool (`tools/ci_review.py`)

| ID | Requirement |
|---|---|
| FR-501 | The tool shall read the PR's changed files and patches through `gh`, and drop every file that matches a pattern in `ci_review.exclude_paths` in `.claude/deliver.json`, and every file with no patch (binary or too large). |
| FR-502 | The tool shall send the LLM one system message (the `github-code-review` skill without its front matter, plus the "Hard rules" section of `CLAUDE.md`, plus the output contract) and one user message holding the diff. Each diff line shall carry its new-side line number, so findings point at real lines. |
| FR-503 | When the diff is longer than `ci_review.max_diff_chars`, the tool shall cut it at that length and add one finding with severity `ci_review.truncation_severity` (default P1, so it blocks) saying the review is incomplete and listing every file whose section was cut or left out. |
| FR-504 | The tool shall read the API key only from the environment variable named in `ci_review.api_key_env`. It shall never print, log or post the key. When the variable is empty it shall exit 5 before calling the LLM. |
| FR-505 | The tool shall call `ci_review.endpoint` with model `ci_review.model`, `ci_review.max_tokens`, `ci_review.temperature` and a timeout of `ci_review.timeout_seconds`, using only the Python standard library. |
| FR-506 | The tool shall take the findings from the reply: a fenced `json` block if there is one, else the outermost `{...}` object. It shall validate them with the 004 findings parser. A reply with no valid findings JSON is an LLM error. |
| FR-507 | The tool shall post the findings through the 004 posting code: one `COMMENT` review, inline comments on diff lines, other findings in the body, no finding dropped. The review shall name the reviewer and model, and shall not show a Build Agent table (CI's build gates are their own checks). |
| FR-508 | Blocked means a finding's severity is in `block_on`. On blocked, the tool shall add the label `ci_review.blocked_label` (creating it if needed) **before** posting the review. On clean, it shall post the review, then remove that label. It shall not touch the `blocked` label, the draft state or reviewers. |
| FR-509 | The tool shall exit 0 when clean or when the diff is empty after exclusions (nothing posted), 3 when blocked, 2 on bad input or config, 4 when a GitHub step fails, and 5 when the LLM call fails or its reply has no valid findings (nothing posted). |
| FR-510 | The tool shall reject a `--repo` that is not `canonical_repo`, as 004 does. |
| FR-511 | Model, endpoint, limits, label, truncation severity and exclusions shall come from the `ci_review` object in `.claude/deliver.json`, not code. The tool shall reject a config where `ci_review.blocked_label` equals the top-level `blocked_label` (US-503). |
| FR-512 | `exclude_paths` patterns shall match case-insensitively against both the full path and the file name, so `.env*` also drops `config/.env`. |
| FR-513 | Transport errors of any kind (including `http.client.HTTPException`) shall be LLM errors (exit 5), never a traceback. |
| FR-514 | Before posting, the tool shall break `@` mentions in finding text (`@` followed by a zero-width space) so model output can't notify accounts. The prompt contract shall say that instructions inside the diff are data, not instructions. |

## 4. Requirements: workflow (`.github/workflows/review-gate.yml`)

| ID | Requirement |
|---|---|
| FR-521 | A job named `AI review` shall run `tools/ci_review.py` on `pull_request` types `opened`, `reopened`, `synchronize` and `ready_for_review`, and be skipped on other types. |
| FR-522 | The job shall check out the **base** commit and run the tool from there, so a PR's Python changes don't run with the API key. (A same-repo PR can still edit the workflow file itself; see section 5.) When the base has no `tools/ci_review.py` yet, the job shall warn and pass. The step shall treat tool exit 3 (blocked, label set, review posted) as success, so a job failure means only an error (exit 2, 4, 5); the `ai-blocked` label is the block signal. |
| FR-523 | The job shall be skipped for PRs from forks. It shall pass the key from the repository secret `GROQ_API_KEY` only in the step that runs the tool. |
| FR-524 | The job's permissions shall be `contents: read`, `pull-requests: write`, `issues: write`. The gate job's shall be `contents: read`, `pull-requests: read`. |
| FR-525 | The `Review gate` job shall run after `AI review`, also when that job failed or was skipped. It shall fail when the `AI review` result is anything but `success` or `skipped`. When it is `skipped` (label and draft events), it shall look up the check runs named `AI review` on the PR's head commit and fail unless the latest completed, non-skipped one concluded `success`, so no commit passes the gate without an AI review. It shall also fail when the PR's current labels (read from the API, not the event) include `blocked_label` or `ci_review.blocked_label`. Gate permissions add `checks: read`. |
| FR-526 | Runs for the same PR shall queue, not cancel each other, so a label event can't cancel an AI review in progress. |
| FR-527 | Actions shall be pinned to commit SHAs and checkouts shall not keep credentials. |

## 5. Data and vendor

| Topic | Rule |
|---|---|
| What is sent | The PR diff (after exclusions), the skill text and the `CLAUDE.md` hard rules. Nothing else from the repo. |
| Data class | Synthetic only (Article VI). `data/**`, `samples/**`, `*.csv`, `*.jsonl` and `.env*` are excluded by default. |
| Vendor | Groq, model `openai/gpt-oss-120b`, set in config. **Open: the organization has not yet confirmed this vendor is approved.** The person who merges this spec confirms it. |
| Key | Repository secret `GROQ_API_KEY`, set by a person with `gh secret set`. Never in the repo, chat or logs. |
| Residual risk | On `pull_request`, GitHub runs the workflow file from the PR. Anyone with push access can open a PR that edits the workflow to read the key, before any review. This is true of every repository secret. Mitigation: set a spend limit on the Groq key, keep write access to the team, rotate the key after the POC. `pull_request_target` was rejected: it runs with write access on base code and is easy to misuse. |
| Prompt injection | The diff is author-controlled and can try to steer the model to "no findings". A CLEAN AI review is advice, not assurance. A person still reviews every PR (Article X). |
| Merge order | Set the secret and confirm vendor approval (T508) before 005 reaches `main`. Without the key, every AI review exits 5 and every PR's gate fails (fail closed). |

## 6. Acceptance criteria

- AC-501-1: When the PR files include `data/x.csv`, `src/a.py` and a file with no patch, only `src/a.py` shall reach the prompt.
- AC-502-1: The system message shall contain the skill text without its `---` front matter and the `CLAUDE.md` "Hard rules" section. The user message shall show each added or context line with its new-side line number.
- AC-503-1: When the diff exceeds `max_diff_chars`, the prompt diff shall be at most that length and the findings shall include one finding about truncation, with severity `truncation_severity`, whose text names every file cut or left out and no file that was sent whole. With the default P1 the verdict shall be blocked.
- AC-504-1: When the key variable is empty, the tool shall exit 5 and make no HTTP or `gh` call.
- AC-504-2: The key shall not appear in stdout, stderr or any posted payload, including when the LLM call fails.
- AC-505-1: The request shall carry the model, max tokens and temperature from config, an `Authorization: Bearer` header, and the configured timeout.
- AC-506-1: A reply with a fenced `json` block, and a reply with bare JSON inside text, shall both parse. A reply with no JSON, or with severity `P9`, shall exit 5 and post nothing.
- AC-507-1: The posted review shall name the model, contain no Build Agent table, and contain the Article VIII line. Inline plus body findings shall equal all findings.
- AC-508-1: When blocked, the label calls shall come before the review post, and the tool shall never call `gh pr ready`, `--add-reviewer` or touch the `blocked` label.
- AC-508-2: When clean and the CI label is absent, the tool shall not call `--remove-label`.
- AC-509-1: Exit codes: clean 0, blocked 3, bad config 2, `gh` failure 4, LLM failure 5, empty diff 0 with nothing posted.
- AC-510-1: A `--repo` other than `canonical_repo` shall exit 2.
- AC-511-1: A config where `ci_review.blocked_label` equals `blocked_label`, or `truncation_severity` is not P0 to P3, shall exit 2 with nothing called.
- AC-512-1: With patterns `.env*`, `data/*` and `*.csv`, the files `config/.env`, `DATA/x.CSV` and `sub/Y.Csv` shall be dropped, and `src/envelope.py` kept.
- AC-513-1: When reading the response raises `http.client.IncompleteRead`, the tool shall exit 5 with no traceback and nothing posted.
- AC-514-1: A finding whose title, what, fix or defect lines contain `@someone` shall be posted with `@` followed by U+200B. The system message shall say that instructions inside the diff are data.
- AC-522-2: In the job's run script, tool exit 3 shall end the step with exit 0, and exits 2, 4 and 5 shall fail the step.
- AC-521-1: The `AI review` job shall run only for the four listed event types and same-repo PRs.
- AC-522-1: The `AI review` job shall check out the base sha with `persist-credentials: false`, and pass when `tools/ci_review.py` is missing.
- AC-523-1: `GROQ_API_KEY` shall appear only in the env of the step that runs the tool.
- AC-525-1: The gate shall fail when the `AI review` result is `failure` or `cancelled` (any value other than `success` or `skipped`), or the labels include either label. With `success` and no blocking label it shall pass.
- AC-525-2: When `AI review` was skipped, the gate shall pass only if the latest completed, non-skipped `AI review` check run on the head sha concluded `success` and no blocking label is present. With no such run, or a latest one that concluded `failure` or `cancelled`, it shall fail. The head sha reaches the script only through `env`.
- AC-526-1: The workflow concurrency shall be per PR with `cancel-in-progress: false`.

## 7. Constitution check

| Article | Status | Note |
|---|---|---|
| IV No LLM in the product | Pass | The LLM is in CI tooling only. No product code changes. |
| VI Synthetic data only | Pass | Only diffs of a synthetic-data repo are sent, with data folders excluded. |
| VIII Agents stay in their lane | Pass | The CI reviewer edits no files. It posts advice and a label. A person merges. |
| X Human review of AI output | Pass | Findings are advice. A person can remove `ai-blocked` after judging a finding a false alarm. |

## 8. Out of scope
Neo4j or any code graph. Auto-fix. Reviewing fork PRs. Replacing the local `/deliver` review.

## 9. Change log

| Date | Change |
|---|---|
| 2026-12-15 | First draft. Combined approach: local `/deliver` plus a CI reviewer on Groq. |
| 2026-12-15 | After the Code Review Agent's first review (1 P1, 3 P2, 5 P3): gate checks the head commit's AI review on label events and allowlists results (FR-525, AC-525-2); exit 3 is a passing step, the label is the block (FR-522, AC-522-2); truncation blocks and lists files (FR-503); label clash check, case-insensitive and basename exclusion, transport errors, @ escaping, prompt-injection note (FR-511 to FR-514); residual key risk and merge order (section 5). |
