# Tasks: code review before every push

Feature 007. Status: `[ ]` todo, `[~]` in progress, `[x]` done.

- [x] T701 Spec, plan and tasks for 007
- [~] T702 Tests from the ACs (Test Writer)
- [~] T703 `ci_review.py --local` and the `pre_push` config (FR-701 to FR-703, FR-711)
- [~] T704 `pre_push.py`, `.githooks/pre-push`, `install_hooks.sh` (FR-712 to FR-715)
- [~] T705 `mark_reviewed.py`, `guard_push.py`, `.claude/settings.json`, `/review-push`, `/deliver` step 4 (FR-721 to FR-726)
- [~] T706 Copilot instructions and claude-mem docs and settings (FR-731, FR-732, FR-741, FR-742)
- [~] T707 architecture.md, CLAUDE.md, quickstart
- [ ] T708 A person runs `bash tools/install_hooks.sh` and `/plugin install claude-mem@thedotmack` on their machine
- [~] T710 Fix /review-push P1 findings in `guard_push.py`: redirections read as refspecs, `heads/main` not resolved to main (FR-722, FR-723)
- [~] T711 Fix re-review P1 findings in `guard_push.py`: `&>` and `{fd}>` redirects, matching refspec `:` and abbreviated `--all`/`--mirror`/`--branches` (FR-722, FR-723)
- [~] T712 Fix third-review findings in `guard_push.py`: `--no-dry-run` and unknown options fail closed, glob and brace refspecs count as main, no fd prefix on `&>` (FR-722 to FR-724)
- [~] T713 Fix fourth-review P1 findings in `guard_push.py`: git global options with a value, Bash `$'...'` and process substitution, PowerShell curly quotes and `--%` (FR-722, FR-723)
- [~] T714 Fix fifth-review P1 findings in `guard_push.py`: `#` and `<# #>` comments, unknown git global options fail closed for any push (FR-722); section 9 wording (P2)
- [~] T715 Fix sixth-review P1 in `guard_push.py`: PowerShell `#` at a token boundary inside a word, and `<#` mid-word, are unparsable (FR-722)
- [~] T716 Fix seventh-review P1s in `guard_push.py`: any PowerShell mid-word `#` is unparsable, PowerShell here-strings, an unparsable git push counts as main (FR-722, FR-723)
- [~] T717 Fix eighth-review P1s in `guard_push.py`: PowerShell `@'`/`@"` inside a word is unparsable; text after a `$(...)` or backtick inside double quotes or an `@"` here-string is checked as code (FR-722)
- [~] T718 Strict mode for commands that mention push or gh merge: plain syntax only, no xargs or git -c, hidden git push words and `main` with a push fail closed (FR-727; AC-722-1 updated, AC-727-1)
- [~] T719 Fix ninth-review P1s: a real push is its own command, no -C/--git-dir/--work-tree/GIT_DIR, no git config, alias-style push words or remote helpers in strict mode; own message for FR-727 (d); GitOps agent push without $REMOTE (FR-727, FR-728; AC-727-1 updated, AC-728-1)
- [~] T720 Fix tenth-review P1s: env -S read as a script, git-<sub> read as git <sub>, --receive-pack/--exec count as main, decoded push words, glob subcommands, computed git commands and -EncodedCommand blocked, a real push is the only command on the line (no wrapper or assignment); gh pr create/edit titles exempt from (c) (FR-723, FR-727, FR-728)
- [~] T721 Fix eleventh-review P1s: repo options after another global option's value, env -S in a short cluster; --EncodedCommand dash forms, git @(...) and glob command names blocked; FR-727 (h) narrowed to alias definers with its own message; FR-728 first word is git, git.exe or an absolute path, no --exec-path (FR-727, FR-728)
- [~] T722 Fix twelfth-review P1s: env long options match by prefix (--split-str=); FR-727 (h) blocks any non-git command with a git word in a non-plain command unless it is read-only (try {}, ., Invoke-Command, %, Start-Process); New-Item/Set-Item only for alias:/function: paths; NO_ALONE message and AC rows updated; computed command names named in section 9 (FR-727, FR-728)
- [~] T723 Fix thirteenth-review P1s: a read-only command with a `{` script block loses its exemption, `where` and `sort` dropped from the list; New-Item/Set-Item caught for provider-qualified `::` alias paths; PowerShell `$b = git ...` read as a git command; quickstart FR-728 summary (FR-727, FR-728)
- [~] T724 Fix fourteenth-review P1: a word holding `$(` or a backtick ends the read-only exemption (Bash `printf -v`/`test -v` array subscripts); `git` matched inside a word (`let`, `declare`, `unset`, `read`); PowerShell `$b=git ...` read as a git command; expression-built New-Item paths named in section 9 (FR-727)
- [~] T725 Fix fifteenth-review P1s: any non-git command (assignments included) with quoted substitution text left after the lexer's placeholders is blocked (subscript held in a variable, `g""it` inside a subscript); in-word git match narrowed to code starts and the lexer's `$(...)` placeholder no longer ends the read-only exemption (FR-727)
- [~] T726 Rescope after the sixteenth review (person's decision): the quoted-code rule applies only in Bash and only inside an array subscript `[`, so gh bodies, grep and sed patterns are not blocked; shell-run environment values (GIT_EXTERNAL_DIFF, GIT_EDITOR, GIT_SSH_COMMAND and the like), heredoc and here-string bodies, and code stored as data for `$((x))` named in section 9; branch protection (003 T308) is the control of record (FR-727)
- [~] T727 Fix guard false positives found while opening PR #5: a `[`/`[[` test read as a glob command name; a `cat > file <<'EOF'` heredoc and a `gh pr create`/`gh pr edit` title with `(` or `,` blocked as not plain (FR-727 (i); AC-727-2)
- [ ] T709 When on Copilot Pro or Pro+: a person turns on the Copilot review ruleset (quickstart section 5)

## Traceability

| Requirement | Task |
|---|---|
| FR-701 to FR-703, FR-711 | T702, T703 |
| FR-712 to FR-715 | T702, T704 |
| FR-721 to FR-728 | T702, T705, T710, T711, T712, T713, T714, T715, T716, T717, T718, T719, T720, T721, T722, T723, T724, T725, T726, T727 |
| FR-731, FR-732, FR-741, FR-742 | T702, T706, T708, T709 |
