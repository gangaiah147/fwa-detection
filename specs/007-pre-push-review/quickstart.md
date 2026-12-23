# Quickstart: code review before every push

Feature 007. How to turn on the review before a push, see it work, and set up the optional Copilot review and claude-mem. Commands are for Git Bash or WSL bash, from the repo root.

## 1. One-time setup (each clone)

```bash
bash tools/install_hooks.sh          # sets core.hooksPath to .githooks
export GROQ_API_KEY=...              # your own Groq key, in your shell profile; never commit it
```

The hook uses the same model, skill and hard rules as the CI review (`.claude/deliver.json` `ci_review`), with the limits in `pre_push`:

| Key | Default | Meaning |
|---|---|---|
| `pre_push.block_on` | `["P0","P1"]` | Severities that stop the push |
| `pre_push.on_error` | `warn` | No key or LLM error: `warn` pushes with a warning, `block` stops |
| `pre_push.max_diff_chars` | 8000 | Longer diffs are cut and get a truncation finding |
| `pre_push.truncation_severity` | `P2` | Severity of that finding: P2 warns about size but doesn't stop the push (the CI review still uses P1) |
| `pre_push.default_base` | `origin/main` | Base for a branch that doesn't exist on the remote yet |

## 2. See the git hook work

```bash
git switch -c scratch-007
printf 'def rate(x):\n    return x / 0\n' > tools/scratch_bug.py
git add tools/scratch_bug.py && git commit -m "scratch: planted bug"
git push --dry-run -u origin scratch-007      # the hook reviews and should stop on the planted bug
git push --dry-run --no-verify -u origin scratch-007   # skips the hook once
git switch - && git branch -D scratch-007
```

**Expect:** `pre-push review: BLOCKED`, a `[P1]` or `[P0]` line with `file:line` and a fix, then `error: failed to push some refs`. A clean change prints `pre-push review: CLEAN` and pushes. Without `GROQ_API_KEY` you get a warning and the push goes ahead (`on_error: warn`).

The hook skips commits that already have a Code Review Agent marker (`.deliver/reviewed/<sha>.json` with `allow_push: true`), so `/deliver` doesn't pay for a second review.

## 3. See the Claude push guard work

The guard checks commands Claude runs through both its Bash and PowerShell tools. It reads the command the way a shell would: text in quotes and heredoc commit messages is ignored (substitutions in an unquoted heredoc body are not checked: spec section 9), and commands inside `$( )`, backticks, `bash -c` and `eval` are checked. A command that mentions `push` (or `gh` and `merge`) must use plain syntax (letters, digits, spaces, quotes, `- _ . / : = +` and `; & | >`), with no `xargs`, `git -c` or `git push` hidden in another command's arguments; otherwise it is blocked (FR-727). So run `git push` as its own plain command from the repo's folder (FR-728: the push is the only command on the line, starting with `git`, `git.exe` or an absolute path to git (not `./git` or `git.bat`), with no wrapper, variable assignment, `-C`, `--git-dir`, `--work-tree` or `--exec-path`). Keep PR titles plain and use `--body-file` for a PR body, and write a commit message that mentions push to a file and use `git commit -F <file>`. In Claude Code, on a feature branch with an unpushed commit:

| Ask Claude to | Result |
|---|---|
| `git push` | Blocked: "HEAD has not been reviewed. Run the code-reviewer agent ... /review-push" |
| `/review-push` | The code-reviewer runs on the unpushed commits; when clean, `tools/mark_reviewed.py` writes the marker |
| `git push` again | Allowed (clean marker), then the git hook skips the second review |
| `git push origin main` or `gh pr merge 4` | Always blocked. A person merges on GitHub |

`/deliver` writes its marker with `--allow-blocked`, so it can still push a blocked draft PR (spec 004).

## 4. What still reviews the PR
Nothing changed here: the `/deliver` review (label `blocked`) and the CI AI review (label `ai-blocked`) run as before, and the `Review gate` check fails on either label. A person approves and merges.

## 5. Optional: GitHub Copilot review (needs Copilot Pro or Pro+)
Per GitHub's docs, Copilot Free does not include Copilot code review. On a paid personal plan:
1. On github.com, open the repo, then **Settings > Rules > Rulesets > New ruleset > New branch ruleset**.
2. Target all branches. Turn on **Automatically request Copilot code review**, and **Review draft pull requests** so draft `/deliver` PRs get it too.
3. Leave **Allow Copilot to approve pull requests** off, so a person stays the only approver.

Copilot only comments. It doesn't use P0 to P3 labels and isn't part of the Review gate. It reads `.github/copilot-instructions.md`, which carries our hard rules and severities (Copilot Chat on Free uses it too). Each review uses AI credits; check GitHub's current plan page before you buy.

## 6. Optional: claude-mem
See [docs/dev/claude-mem.md](../../docs/dev/claude-mem.md). `.claude/settings.json` lists only the marketplace. Each developer who wants it runs `/plugin install claude-mem@thedotmack` in the Claude Code CLI (or enables it in their own `.claude/settings.local.json`) and applies the privacy settings there.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Hook doesn't run | `git config core.hooksPath` should print `.githooks`; rerun `bash tools/install_hooks.sh` |
| "no working Python found" | The hooks try `.venv/Scripts/python.exe`, `.venv/bin/python`, `python3`, `python`. Create the venv or install Python 3.11+ |
| `GROQ_API_KEY is not set` warning | Export it in your shell profile, or accept the warning (CI still reviews the PR) |
| HTTP 413 from Groq | The diff is too big for the free tier. Push smaller commits, or lower `pre_push.max_diff_chars` |
| Claude says the push is blocked after a review | A new commit changes HEAD; run `/review-push` again |
