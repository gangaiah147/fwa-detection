# Feature spec: code review before every push

| Field | Value |
|---|---|
| Feature ID | 007-pre-push-review |
| Status | DRAFT (2026-12-21). Needs review before merge. |
| Governed by | `.specify/memory/constitution.md` (Articles IV, VI, VII, VIII, X) |
| Depends on | 004 (`tools/post_review.py`, `/deliver`), 005 (`tools/ci_review.py`) |

## 1. Summary
Today code is reviewed only after it reaches GitHub: by `/deliver` (spec 004) and by the CI AI review on every PR (spec 005). This feature adds a review **before** a commit leaves the laptop:

```
git push
  .githooks/pre-push -> tools/pre_push.py
    commit already reviewed by the Code Review Agent (.deliver/reviewed/<sha>.json, push allowed)? -> push
    else tools/ci_review.py --local --range <remote>..<local>   (same model, skill and rules as CI)
      P0/P1 -> push stopped          clean -> push
      LLM error or no key -> warn and push (on_error "warn") or stop (on_error "block")

Claude Code runs "git push"
  PreToolUse hook -> tools/guard_push.py
    no reviewed marker for HEAD -> blocked: "run the code-reviewer agent first (or /review-push)"
    push to main, or gh pr merge -> always blocked
```

The PR reviews of specs 004 and 005 are unchanged. GitHub Copilot code review can be added later as an advisory reviewer (section 6). The feature also records claude-mem, an optional memory plugin for Claude Code (section 7).

All of this is developer tooling. The FWA Detection Agent in `src/` is unchanged and still uses no LLM (Article IV).

## 2. User stories

| ID | As a... | I want... | So that... |
|---|---|---|---|
| US-701 | Developer | my commits reviewed before they reach the remote | I fix P0/P1 problems before a PR exists |
| US-702 | Developer | Claude to run the code-reviewer before it pushes | an agent can't push code nobody reviewed |
| US-703 | Reviewer | `/deliver` to keep pushing its blocked draft PRs | the 004 flow keeps working |
| US-704 | Repo owner | nobody, agent or hook, to merge PRs or push to `main` from Claude | a person stays the only one who merges (Article VIII) |

## 3. Requirements: local review (`tools/ci_review.py --local`)

| ID | Requirement |
|---|---|
| FR-701 | `tools/ci_review.py --local --range <base>..<head>` (or `--local --base <ref>`, meaning `<ref>...HEAD` by merge-base) shall read per-file patches with `git diff`, apply `ci_review.exclude_paths`, build the same prompt as CI (FR-502), call the same LLM (FR-505) and parse findings the same way (FR-506). `--repo` and `--pr` are required only without `--local`. |
| FR-702 | In local mode the tool shall make no GitHub call and post nothing. It shall print each finding (severity, `file:line`, title, fix) and the verdict to stderr. |
| FR-703 | Local mode shall use `pre_push.block_on` and `pre_push.max_diff_chars`. A cut diff adds the truncation finding with `pre_push.truncation_severity` (default P2, so size alone warns and doesn't stop a push; the CI review, spec 005, keeps its own P1). Exit codes: 0 clean or nothing to review, 3 blocked, 2 bad input or a failed `git` command, 5 a missing key or an LLM error. |

## 4. Requirements: git pre-push hook

| ID | Requirement |
|---|---|
| FR-711 | `.claude/deliver.json` shall have a `pre_push` object: `block_on` (subset of P0 to P3), `on_error` (`warn` or `block`), `max_diff_chars` (at least 1), `truncation_severity` (one of P0 to P3) and `default_base` (a ref, for example `origin/main`). A bad `pre_push` object is bad input. |
| FR-712 | `tools/pre_push.py` shall read the lines git sends on stdin (`<local ref> <local sha> <remote ref> <remote sha>`). It shall skip a delete (local sha all zeros). For a new remote branch (remote sha all zeros) the range is `merge-base(default_base, local sha)..local sha`; otherwise `remote sha..local sha`. |
| FR-713 | For each pushed commit range, when `.deliver/reviewed/<local sha>.json` exists with `"allow_push": true`, the hook shall skip the LLM review for it and say so. |
| FR-714 | Otherwise the hook shall run the local review (FR-701). Exit 3 stops the push (hook exit 1). Exit 5 prints a warning and allows the push when `on_error` is `warn`, and stops it when `block`. Exit 2 always stops the push. |
| FR-715 | `.githooks/pre-push` shall run `tools/pre_push.py` with the same arguments and stdin, using the first working interpreter of `.venv/Scripts/python.exe`, `.venv/bin/python`, `python3` and `python` (a candidate must run `-c ''`, which skips the Windows Store stub). With none, it stops the push with a message naming `--no-verify`. `tools/install_hooks.sh` shall run `git config core.hooksPath .githooks` and warn when no interpreter works. `git push --no-verify` skips the hook; the CI review (005) still runs on the PR. |

## 5. Requirements: Claude Code push guard

| ID | Requirement |
|---|---|
| FR-721 | `tools/mark_reviewed.py --findings <file> [--allow-blocked]` shall write `.deliver/reviewed/<HEAD sha>.json` with `sha`, `verdict` (`CLEAN` or `BLOCKED` by top-level `block_on`), `allow_push` and `reviewed_at`. `allow_push` is true when clean, or when `--allow-blocked` is given (used only by `/deliver`, whose PR stays draft and labelled `blocked`). Bad findings JSON is exit 2 and writes nothing. |
| FR-722 | `tools/guard_push.py` shall read the Claude Code `PreToolUse` JSON from stdin and check `Bash` and `PowerShell` commands. It shall tokenize the whole command with quoting respected (so quoted text and heredoc bodies are data, not commands), split it into simple commands on `;`, `&`, `&&`, `\|\|`, `\|`, parentheses and unquoted newlines, drop redirections (an fd number, a Bash `{name}` or PowerShell `*` attached before `<`/`>`, the operator including Bash `&>` and `&>>` (which take no fd prefix, so a digit word before them stays an argument), and its target word, as in `2>&1`, `&>/dev/null` or `> log.txt`) so they are never read as arguments, recurse into `$(...)`, backticks, and the script argument of `bash`/`sh`/`zsh`/`pwsh`/`powershell` `-c`/`-Command` and `eval`, skip leading wrappers (`env` with its options and assignments, `command`, `exec`, `nohup`, `time`, `sudo`, `xargs`, `builtin`, `timeout` with its duration, `nice` with `-n N`) and shell words (`{`, `}`, `!`, `if`, `then`, `do`, `else`, `elif`, `while`, `until`), accept combined shell flags such as `bash -lc`, also recurse into PowerShell `iex` and `Invoke-Expression`, drop backslash-newline continuations, and compare executable names case-insensitively without path or `.exe`. For `Bash`, a backslash inside double quotes escapes only `$`, `` ` ``, `"`, `\` and newline. For `PowerShell`, a backslash is literal and the backtick is the escape and line-continuation character, not a command substitution. Quoting also covers Bash `$'...'` (ANSI-C escapes decoded) and `$"..."`, and PowerShell curly quotes (U+2018 to U+201B as single, U+201C to U+201E as double). Bash process substitution `<(...)` and `>(...)` is read like `$(...)`: its text is checked on its own and it stays one word of the command. In PowerShell, the text after `--%` up to the end of the line is split on whitespace with only double quotes grouping. An unquoted `#` at the start of a word starts a comment to the end of the line, in both shells, and PowerShell `<# ... #>` at the start of a word is a block comment (unclosed is unparsable). PowerShell also starts a comment at token boundaries inside a word, so any unquoted `#` or `<#` inside a word makes the command unparsable. PowerShell here-strings `@'` and `@"` (followed by a line break, at the start of a word) run to a line that starts with `'@` or `"@`; their body is data (an `@"` body's `$(...)` is still checked), and an unclosed one is unparsable. An `@'` or `@"` inside a word is an ordinary quote in PowerShell, so it makes the command unparsable. The guard ends a `$(...)` at its first balanced `)`, but the shell can ignore that `)` (a `case` pattern, `\)`, a comment or a quote). So inside a double-quoted string or an `@"` here-string, the text after each `$(...)` or backtick substitution, up to the closing quote, is also checked as code. Git global options before the subcommand are matched against a known list (`-c`, `-C`, `--git-dir`, `--work-tree`, `--namespace`, `--config-env`, `--attr-source` and `--shallow-file` take a separate value); when a git command's subcommand word holds `$`, the guard treats it as a push; when it has an unknown global option, the guard treats it as a push if any word contains `push`. Either way such a push counts as a push to main (fail closed), because the guard can't read its options and destinations. |
| FR-723 | A simple command that runs `gh pr merge`, a `gh api` call whose arguments name a merge (`/merge` in a path, or `mergePullRequest`), or a `git push` whose destination resolves to `main` shall be blocked always (exit 2, reason on stderr). A destination is the part after `:` in a refspec (or the whole refspec), with `refs/heads/` or `heads/` removed; a destination whose last path segment is `main` counts as main (fail closed); `HEAD` and `@` resolve to the current branch; with no refspec, the current branch; `--all`, `--mirror` and `--branches`, and any unique prefix of them that git accepts (such as `--mirro` or `--al`), count as main, as does the matching refspec `:` (or `+:`). A refspec holding a glob or brace character (`*`, `?`, `[`, `{`) counts as main (fail closed). Every argument is read before deciding: a long option the guard does not know exactly (including an abbreviation git would accept, such as `--push-o`) counts as main, and so does a short option cluster with a letter other than `4 6 q v f u d n` or with `o`. Only an attached `--signed=...` takes a value. A destination holding a variable (`$`) counts as main. When the command can't be tokenized (for example unbalanced quotes), the guard shall remove backticks from the raw text and block it if it matches `gh ... merge` or `git ... push` (counted as a push to main, because the guard can't read its destination: fail closed). |
| FR-724 | Any other `git push` shall be blocked unless `.deliver/reviewed/<HEAD sha>.json` exists with `"allow_push": true`. The message shall tell Claude to run the code-reviewer agent (or `/review-push`, or `/deliver`). A push is a dry run, and allowed, only when the last of `--dry-run`, `-n` and `--no-dry-run` is `--dry-run` or `-n` and no option counted as main (FR-723); `git push --help` and `git push -h` (as the first argument) are allowed. |
| FR-725 | Other tools and commands, and input that is not valid hook JSON, shall be allowed (exit 0), so a guard bug can't stop all shell use. The hook command shall run through `tools/guard_push.sh`, which picks an interpreter as in FR-715; with none, it blocks only when the raw input mentions `git` with `push` or `gh` with `merge`, and allows everything else. |
| FR-726 | A committed `.claude/settings.json` shall register `tools/guard_push.sh` as a `PreToolUse` hook with matcher `Bash\|PowerShell`. `.claude/commands/review-push.md` shall run the code-reviewer agent on the unpushed commits, save its JSON and call `mark_reviewed.py`. `/deliver` step 6 shall call `mark_reviewed.py --allow-blocked` as its own command, before `git push`. |
| FR-727 | Strict mode (plain syntax). The guard normalizes the command text by removing `'`, `"`, `` ` ``, `\`, `$` and the PowerShell curly quotes. A command is in strict mode when that text has `push` as a word (case ignored; not part of a longer name with letters, digits, `_`, `.`, `/` or `-`), or has `gh` as a word and `merge` anywhere. In strict mode: (a) the raw command may hold only ASCII letters, digits, space, tab, line breaks, `-`, `_`, `.`, `/`, `:`, `=`, `+`, `'`, `"`, `;`, `&`, `\|` and `>`; any other character blocks the command, even with a marker, with a message that asks for plain syntax and suggests `git commit -F <file>` for a commit message; (b) a command that holds `xargs`, `GIT_CONFIG`, or the separate words `-c` or `--config-env` is blocked the same way, because they can feed a push its destinations or config (so `bash -c '...'` is blocked too, while combined flags such as `bash -lc '...'` are read by recursion as in FR-722); (c) in each simple command, after the script of `-c`/`-Command`, `eval` or `iex` is expanded into its own simple commands (FR-722; the script text already passed (a), so that expansion is exact), the words after the command name (for `git`, after the subcommand) are split on whitespace and `=`; if they hold the tokens `git` and `push`, or `gh` and a token with `merge`, or one word holds both `pr` and `merge`, the command is blocked the same way (a push or merge the guard can't read as such: `trap '...'`, `coproc`, `env -S`, `git rebase --exec`, `gh alias set`); (d) a command with a `git push` that isn't a dry run or help, whose normalized text has `main` as a word anywhere (case ignored), counts as a push to main. Plain syntax is exactly what the lexer reads (no substitutions, escapes, comments, here-strings, globs, braces or arrays), so in strict mode the guard's reading of the command is the shell's. |

## 6. GitHub Copilot (advisory, not in the gate)

| ID | Requirement |
|---|---|
| FR-731 | `.github/copilot-instructions.md` shall state the CLAUDE.md hard rules and the P0 to P3 meanings of the `github-code-review` skill, so Copilot Chat (and Copilot review, when enabled) uses the same rules. |
| FR-732 | Copilot review shall not be part of the Review gate. The setup for a paid plan (Pro or Pro+) is documented in the quickstart, with "Allow Copilot to approve pull requests" left off. |

## 7. claude-mem (optional, local)

| ID | Requirement |
|---|---|
| FR-741 | The committed `.claude/settings.json` shall list marketplace `thedotmack` (GitHub `thedotmack/claude-mem`) in `extraKnownMarketplaces` only. It shall not enable the plugin: each developer enables `claude-mem@thedotmack` themselves (`/plugin install`, or `enabledPlugins` in their own `.claude/settings.local.json`) after the privacy steps. No claude-mem files are copied into `.claude/skills/`. |
| FR-742 | `docs/dev/claude-mem.md` shall give install steps, requirements, how to turn off telemetry and online opt-in, the observer provider choice that needs no new API key, `<private>` tags, where data is stored, and that it must not be enabled in a repo holding PHI or client data. |

## 8. Acceptance criteria

| ID | Criterion |
|---|---|
| AC-701-1 | `--local --range A..B` with a fake git runner and a fake LLM opener returns 0 for `{"findings": []}`, 3 for a P1 finding, and makes no GitHub call. |
| AC-701-2 | `--local` without `GROQ_API_KEY` (env var from config) returns 5 and calls no LLM. A failing `git diff` returns 2. |
| AC-701-3 | Without `--local`, `--repo` and `--pr` are still required (005 behavior unchanged). |
| AC-711-1 | A `pre_push` object with an unknown severity in `block_on` or `truncation_severity`, an `on_error` other than `warn`/`block`, or `max_diff_chars` below 1 is rejected as bad input. A local review whose diff is cut and whose LLM finds nothing returns 0 with the committed config (truncation finding P2). |
| AC-712-1 | Stdin with a delete line runs no review. A new-branch line reviews `merge-base..local`. An update line reviews `remote..local`. |
| AC-713-1 | With `.deliver/reviewed/<sha>.json` holding `allow_push: true`, no review runs and the hook exits 0. With `allow_push: false`, the review runs. |
| AC-714-1 | Review exit 3 gives hook exit 1. Review exit 5 gives 0 with `on_error` `warn` and 1 with `block`. Review exit 2 gives 1. |
| AC-715-1 | `.githooks/pre-push` calls `tools/pre_push.py` and tries `.venv/Scripts/python.exe`, `.venv/bin/python`, `python3` and `python`; `tools/install_hooks.sh` sets `core.hooksPath` to `.githooks`. |
| AC-721-1 | `mark_reviewed.py` with clean findings writes `verdict CLEAN, allow_push true`; with a P1, `BLOCKED, false`; with a P1 and `--allow-blocked`, `BLOCKED, true`; with invalid JSON, exit 2 and no file. |
| AC-722-1 | The guard allows `ls`, `git status`, `git push --dry-run`, `git push --help`, a non-shell tool, invalid JSON input, `git commit -m "fix push guard"`, `git stash push -m wip`, `git -C repo push --dry-run`, and a heredoc commit message (no `push` or `gh` word) whose body has `#`, `(` and `<`. Because of FR-727, `git commit -m "fix; git push origin main"` and a heredoc commit message that mentions `git push` are blocked: such messages go through `git commit -F <file>`. |
| AC-723-1 | The guard blocks, with or without a marker, through both `Bash` and `PowerShell`: `gh pr merge 4`, `git push origin main`, `git push origin HEAD:main`, `git add . && gh pr merge 4 --squash`, `bash -c 'git push origin main'`, `(git push origin main)`, `true & git push origin main`, `echo $(git push origin main)`, `env FOO=1 git push origin main`, `command git push origin main`, `GIT push origin main`, `gh api -X PUT repos/o/r/pulls/4/merge`, `git push --signed origin main`, and `git push origin HEAD` or `git push origin @` while on main. It also blocks `git push origin HEAD:heads/main` and `git push origin heads/main` from a feature branch, and `git push 2>&1`, `git push origin 2>&1`, `git push origin > log.txt` and `git push origin {fd}>/dev/null` while on main. From a feature branch it also blocks `git push -n --no-dry-run origin main`, `git push --push-o --dry-run origin main`, `git push origin 'refs/heads/*'`, `git push origin {main,feat}`, `git push 2&>/dev/null main`, `git push &>/dev/null origin main`, `git push origin :`, `git push origin +:`, `git push --mirro origin` and `git push --al origin`. It also blocks, from a feature branch with a marker: `git --config-env core.pager=HOME push origin main`, `git --attr-source HEAD push origin main`, `git $'push' origin main` and `git push $'--all' origin` and `git push --repo <(true) origin main` (Bash), and `git ‘push’ origin main`, `git push origin ‘main’` and `git --% push --repo=' --all --repo=' origin` (PowerShell). |
| AC-724-1 | The guard blocks `git push -u origin feat` with no marker and allows it with a marker holding `allow_push: true`, through both `Bash` and `PowerShell`. |
| AC-726-1 | `.claude/settings.json` is valid JSON, has a `PreToolUse` entry whose matcher covers `Bash` and `PowerShell` and runs `guard_push.sh`, lists marketplace `thedotmack`, and does not enable `claude-mem@thedotmack`. |
| AC-727-1 | Through both `Bash` and `PowerShell`, with a marker: `git push origin feature 2>&1` and `git add . && git commit -m "x" && git push -u origin feature` are allowed; `git push origin feature; echo $(date)`, `echo "$(case a in a) git push origin main;; esac)"`, `git push origin feat,main` (PowerShell), `echo main \| xargs git push origin`, `git -c push.default=matching push origin`, `trap 'git push origin feature' EXIT`, `coproc git push origin feature`, `gh alias set m "pr merge"` and `git push origin feature && echo main` are blocked. |
| AC-731-1 | `.github/copilot-instructions.md` names each hard rule and P0 to P3. |

## 9. Out of scope and limits (POC)
- The guard checks HEAD's marker. `git push origin other-branch` from a different HEAD is checked against HEAD, not that branch.
- A determined user can bypass both hooks (`--no-verify`, or editing settings). The PR reviews (004, 005) remain the gate of record.
- The push guard models the Bash and PowerShell forms that people and agents normally write (quoting, heredocs, substitutions, redirections, wrappers, `-c`/`-Command` scripts, git and push options) plus comments. It fails closed on unparsable text, unknown push options and unknown git global options. Known fail-open paths: input that is not hook JSON (FR-725) and a guard crash (exit 1, tracked as P3). Since FR-727, any command that mentions `push` (or `gh` and `merge`) must use plain syntax, which the lexer reads exactly; that closes the class where shell syntax makes code look like data to the guard. Still out of scope (P2): state set up before the command (git aliases, push or remote config, git hooks, shell functions), and pushes run from a file (a script, a Makefile target, a program) whose command line doesn't mention `push`. GitHub branch protection on `main` (require a pull request, no force pushes, task 003 T308) is the control of record for pushes to main; until a person turns it on, pushes to main are protected only by this guard.
- The local review sends the diff to the LLM in `ci_review` (Groq), as CI does. Each developer uses their own `GROQ_API_KEY` from their shell. The repo holds synthetic data only.
- Blocking mutating `kubectl` (003 T309) is not covered here.
