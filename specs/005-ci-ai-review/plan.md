# Plan: CI AI review

Feature 005. Spec: [spec.md](spec.md).

## Files

| File | Change |
|---|---|
| `.claude/deliver.json` | New `ci_review` object: `endpoint`, `model`, `api_key_env`, `max_tokens`, `temperature`, `timeout_seconds`, `max_diff_chars`, `blocked_label`, `exclude_paths` (FR-511). |
| `tools/post_review.py` | `build_review` and the review body accept `build=None` (no build table) and a `reviewer` name used in the heading and comment footer (FR-507). `GitHub` gains state-based `add_label` and `remove_label` that touch only one label (FR-508). Existing behavior unchanged. |
| `tools/ci_review.py` | New. Standard library only. Functions: `load_ci_config`, `keep_file` (fnmatch on `exclude_paths`), `number_patch` (prefix new-side line numbers), `build_prompt`, `truncation_finding`, `call_llm` (urllib, injected opener for tests), `extract_findings_json`, `main`. Reuses `parse_findings`, `build_review`, `GitHub`, `is_blocked` from `post_review`. |
| `.github/workflows/review-gate.yml` | New job `ai-review` before `gate`; `gate` reads live labels with `gh pr view` and the `ai-review` result. Per-PR concurrency, no cancel. |
| `.github/CODEOWNERS` | Add `tools/` and `.claude/commands/deliver.md` (also closes a 004 P3). |
| `CLAUDE.md`, `architecture.md` | Name the CI Review Agent and where it runs. |
| `specs/005-ci-ai-review/quickstart.md` | How a person sets the `GROQ_API_KEY` secret and reads the result. |

## Prompt

System: skill text (front matter removed) + `CLAUDE.md` "Hard rules" + contract: "Return only a ```json block: {\"findings\":[{severity,title,file,line,what,defect_lines,fix}]}. severity is P0 to P3 as the skill defines. line is the new-side number shown at the start of the diff line, or null. Never repeat a secret's value. A constitution violation is at least P1."

User: per file `### path` then each patch row as `  NNN | +text` for added/context rows and `      | -text` for removed rows.

## Exit codes
0 clean or nothing to review, 2 bad input, 3 blocked, 4 `gh` failed, 5 LLM failed. Any non-zero fails the `AI review` job, which fails `Review gate`.

## Why the gate moved into the same workflow
Labels added with the workflow's `GITHUB_TOKEN` don't start new workflow runs. A separate gate workflow would not see `ai-blocked` until the next event, and on new commits it would race the reviewer. Running the gate after the reviewer in one workflow, and reading labels live, removes both problems.

## Risks
- The model may return wrong line numbers: such findings fall back to the review body (004 behavior), none dropped.
- The model may return invalid JSON: exit 5, nothing posted, gate fails, rerun the job.
- Vendor approval is open (spec section 5).
