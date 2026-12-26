# Review log: code review before every push

Feature 007. Each finding: source, severity (P0 to P3, github-code-review skill), whether it is a real bug (a person fills this in), status.

## Build Agent, working tree on 34a40ae (2026-12-21)

PASS 7 of 7: lint, 1605 tests (97% coverage), image `fwa-agent:local-007`, eval labels absent, non-root, health, kustomize. The tree was uncommitted; rerun on the commit before a PR.

## Code review findings

| Date | Source | Finding | Severity | Real bug? | Status |
|---|---|---|---|---|---|
| 2026-12-21 | Code Review Agent | [P1] Guard registered only for the Bash tool; on Windows the PowerShell tool can push and merge unchecked (`.claude/settings.json:5`) | P1 | | Fixed (round 2) |
| 2026-12-21 | Code Review Agent | [P1] Wrapper and compound forms bypass the always-blocked rule: `bash -c`, `( )`, single `&`, `$( )`, `env`/`command`, upper-case `GIT`, `gh api .../merge` (`tools/guard_push.py:95`) | P1 | | Fixed (round 2) |
| 2026-12-21 | Code Review Agent | [P2] Refspec parsing lets a reviewed HEAD reach main: `--signed` eats the remote; `git push origin HEAD` or `@` while on main (`tools/guard_push.py:29`) | P2 | | Fixed (round 2) |
| 2026-12-21 | Code Review Agent | [P2] Separators split before quoting, so quoted text such as commit messages mentioning `git push` is blocked; `git push --help` blocked (`tools/guard_push.py:95`) | P2 | | Fixed (round 2) |
| 2026-12-21 | Code Review Agent | [P2] Hooks call bare `python`: guard fails open, pre-push fails closed where only `python3` exists (WSL) (`.githooks/pre-push:3`) | P2 | | Fixed (round 2) |
| 2026-12-21 | Code Review Agent | [P2] Pre-push stops every push over 8000 diff characters, because the truncation finding is P1 (`.claude/deliver.json:22`) | P2 | | Fixed (round 2) |
| 2026-12-21 | Code Review Agent | [P2] claude-mem enabled for every developer through committed settings, though documented as optional (`.claude/settings.json:25`) | P2 | | Fixed (round 2) |
| 2026-12-21 | Code Review Agent | [P3] `local_patches` finds nothing with `diff.noprefix` or quoted paths, so the push is treated as clean (`tools/ci_review.py:100`) | P3 | | Open, deferred by the developer |
| 2026-12-21 | Code Review Agent | [P3] `load_pre_push_config` raises TypeError when deliver.json's top level is not an object (`tools/ci_review.py:146`) | P3 | | Open, deferred by the developer |
| 2026-12-21 | Code Review Agent | [P3] Review marker is self-asserted; nothing stops an agent writing it directly (`tools/mark_reviewed.py`) | P3 | | Open, deferred by the developer |
| 2026-12-21 | Code Review Agent | [P3] `/deliver` blocks itself if `mark_reviewed` and `git push` are chained in one command (`.claude/commands/deliver.md:40`) | P3 | | Open, deferred by the developer |
| 2026-12-21 | Code Review Agent | [P3] claude-mem doc states third-party facts without a pinned source (`docs/dev/claude-mem.md:1`) | P3 | | Open, deferred by the developer |
| 2026-12-21 | Code Review Agent (recheck) | [P1] Shell words (`{`, `!`, `if`, `do`), `bash -lc`, backslash-newline, `timeout`/`nice` still bypassed the always-blocked rule (`tools/guard_push.py`) | P1 | | Fixed (round 3) |
| 2026-12-21 | Code Review Agent (recheck) | [P2] Double-quoted Windows backslash path to `git.exe` not recognized (`tools/guard_push.py`) | P2 | | Fixed (round 3) |
| 2026-12-21 | Code Review Agent (recheck) | [P2] PowerShell backtick or unparsable input let an unreviewed push through; `iex`/`Invoke-Expression` not checked (`tools/guard_push.py`) | P2 | | Fixed (round 3) |

## T727: guard false positives (working tree on d1dced5, 2026-12-26)

Three false positives found while opening PR #5: a Bash `[`/`[[` test read as a glob command name, a `cat > file <<'EOF'` heredoc mentioning push, and a `gh pr create` title with `(` or `,`. Fixed by FR-727 (i). Tests: 1153 guard tests pass, ruff clean; the reviewer's full run was 2726 passed.

| Date | Source | Finding | Severity | Real bug? | Status |
|---|---|---|---|---|---|
| 2026-12-26 | Code Review Agent | [P1] The `[` test exemption also applied in PowerShell, where `[ System.Diagnostics.Process ]::Start('git', 'pu'+'sh origin main')` runs a computed push to main; a regression of a closed path (`tools/guard_push.py:831`) | P1 | | Fixed (recheck) |
| 2026-12-26 | Code Review Agent | [P3] Heredoc protected-path check missed 8.3 short names (`GIT~1`), `~`, `.config/git` and the guard's own files (`tools/guard_push.py:27`) | P3 | | Fixed (recheck) |
| 2026-12-26 | Code Review Agent (recheck) | [P3] `.config/./git` and `.config//git` spellings got past the path check (`tools/guard_push.py:27`) | P3 | | Fixed (path normalized before matching; confirmed by /review-push on 307f47d) |
| 2026-12-26 | Code Review Agent (/review-push 307f47d) | [P1] The gh pr title exemption paired quotes differently from the shell: a `'` inside a double-quoted `$` string paired with a later `'` and hid `; git ("pu"+"sh") origin main`, so computed pushes to main were allowed (regression) (`tools/guard_push.py:697`) | P1 | | Fixed: no exemption when `$` appears anywhere |
| 2026-12-26 | Code Review Agent (/review-push 307f47d) | [P2] No test for a quote the shell and the pattern pair differently (`tests/unit/test_guard_push.py:79`) | P2 | | Fixed: test_ac_727_2_gh_title_mispaired_quotes_blocked, both shells |
| 2026-12-26 | Code Review Agent (/review-push e86fa11) | [P2] A Bash function named `[` (no closing `]` needed) turned the `[` exemption into a computed push or merge: `x=pu; [() { "$@"; }; [ git $x'sh' origin main` (regression from d1dced5) (`tools/guard_push.py:834`) | P2 | | Fixed: `[`/`[[` not read-only, and a non-plain `[`/`[[` command with a git or gh token is NO_COMPUTED; test_ac_727_2_bash_bracket_function_still_computed |
| 2026-12-26 | Code Review Agent (/review-push 88f6aaf) | [P2] The `[` function check missed git or gh split by quotes inside a quoted script word: `[ sh -lc "gi''t $x'sh' origin main"`, `[ eval ...`, `[ sh -lc "g''h pr ${x}rge 5"` (`tools/guard_push.py:836`) | P2 | | Fixed: words read with quotes removed, and a word with whitespace blocks; five probes added to the test |
| 2026-12-26 | Code Review Agent (/review-push cef2b32) | [P2] A `[` function still ran git or gh built by a parameter expansion: `[ ${g:-git} ...`, `[ g''it${IFS}...`, `[ gi${y}t ...`, `[ ${h:-gh} pr ${x}rge 5` (`tools/guard_push.py:783`) | P2 | | Fixed by class: the `[` exemption is off when the command could redefine `[` (function definition, function, alias, eval, source, `.`, enable, PATH=); 11 probes added |
| 2026-12-26 | Code Review Agent (/review-push 88277aa) | [P2] The redefinition pattern read raw text, so `ev''al`, `$'\x65val'`, `sou''rce`, `'.'`, `PATH+=` and a line-continued `[(\` redefined `[` unseen (`tools/guard_push.py:105`) | P2 | | Fixed by allowlist: the `[` exemption applies only when every lexer-decoded simple command is a test, keyword, assignment or a safe name (date, sleep, curl, echo, docker and a few read-only tools); arithmetic `$(( ))` read as `:`; 11 probes and the Build Agent health loop added |
| 2026-12-26 | Code Review Agent (/review-push 07b25e5) | [P3] The safe list matched by base name and included `printf`, so `./tools/echo` as a `[` function body, or `printf -v` storing code for `[[ $x -eq 1 ]]`, kept the exemption (`tools/guard_push.py:802`) | P3 | | Fixed: bare-word match, `printf` dropped; three probes added. The range was CLEAN (no P0 to P2) and was pushed at 07b25e5 |
| 2026-12-26 | Code Review Agent (/review-push 52030fd) | [P3] `[[ $(<f) -eq 1 ]]` or `[[ a[$(<f)] -eq 1 ]]` keeps the `[[` exemption, and a Bash that expands array subscripts again (older 5.1 may; MSYS Bash did not) could run code stored earlier in `f` (`tools/guard_push.py:803`) | P3 | | Accepted by the developer under spec section 9 (code stored as data and evaluated later); the twin `let x=a[$(<f)]` was allowed before T727. Not fixable cleanly: the lexer reads `$(<f)` and the health loop's `$(( ... ))` as the same placeholder |

Known limits of a client-side guard (recheck note, not findings): variables in a destination now count as main, but `xargs`, git aliases (`git -c alias.p=push p ...`) and `pwsh -EncodedCommand` are not followed. Branch protection on `main` (003 T308) stays the control of record.
