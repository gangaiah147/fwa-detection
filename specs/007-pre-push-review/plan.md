# Plan: code review before every push

Feature 007. Spec: [spec.md](spec.md).

## Files

| File | Purpose | Requirements |
|---|---|---|
| `tools/ci_review.py` | Add `--local`, `--range`, `--base`; `local_patches()` from `git diff`; `run_local()` | FR-701 to FR-703 |
| `tools/pre_push.py` | Read git's stdin ref lines, pick ranges, skip reviewed commits, run the local review, map exit codes | FR-711 to FR-714 |
| `.githooks/pre-push`, `tools/install_hooks.sh` | Hook shim and one-time setup | FR-715 |
| `tools/mark_reviewed.py` | Write `.deliver/reviewed/<sha>.json` from findings JSON | FR-721 |
| `tools/guard_push.py` | Claude Code `PreToolUse` guard for `git push` and `gh pr merge` | FR-722 to FR-725 |
| `.claude/settings.json` | Hook registration and claude-mem plugin | FR-726, FR-741 |
| `.claude/commands/review-push.md`, `.claude/commands/deliver.md` | Write the marker after the code-reviewer | FR-726 |
| `.claude/deliver.json` | `pre_push` object | FR-711 |
| `.github/copilot-instructions.md` | Copilot repo guide | FR-731 |
| `docs/dev/claude-mem.md` | claude-mem setup | FR-742 |
| `architecture.md`, `CLAUDE.md` | Diagram and workflow | all |

## Design notes
- Reuse, don't fork: local mode calls the existing `keep_file`, `build_prompt`, `call_llm`, `extract_findings_json`, `post_review.parse_findings` and `post_review.is_blocked`.
- Every tool takes injected runners (git, LLM opener, review runner) so tests need no network, no git history and no key.
- Only the standard library. `python` on PATH runs the hooks; no venv needed.
- Markers live under `.deliver/` (git-ignored) and are keyed by full commit sha, so a new commit always needs a new review.
- Fail open only where a bug would stop all work (guard input parsing); fail closed on findings, bad config and push-to-main.
