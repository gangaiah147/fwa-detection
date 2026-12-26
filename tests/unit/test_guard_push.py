"""Tests for tools/guard_push.py, the Claude Code PreToolUse push guard (spec 007, FR-722 to FR-725, FR-727,
FR-728).

T718 (FR-727, AC-727-1, AC-722-1 updated): a command that mentions push (or gh and merge) must use plain syntax.
Earlier tests whose outcome FR-727 changed on purpose now assert NO_PLAIN and say so.

T719 (FR-727 (d), (e), (f), FR-728, AC-727-1 updated, AC-728-1): a real push is its own command (only git status,
log, diff, show or a dry-run push may share the line; no -C, --git-dir or --work-tree), so chained pushes that
needed only a marker before are now NO_ALONE; rule (d) has its own message NO_MAIN_WORD. Tests whose outcome
changed say so.

T720 (FR-723, FR-727 (g), (h), FR-728 rewritten, AC-727-1 and AC-728-1 updated): a real push must be the only
simple command on the line, with first word `git` and no wrapper, assignment or substitution, so a push that shares
the line even with read-only git (git status, git log, a dry-run push) or runs under env, command, sudo, eval or
pwsh -Command is now NO_ALONE with a marker; a wrapped push to main stays NO_MAIN. `--receive-pack`/`--exec` count
as main on a dry run, `env -S` is read as a script, `git-<sub>` as `git <sub>`, decoded push words turn on strict
mode, and -EncodedCommand and computed git commands are NO_PLAIN. Tests whose outcome changed say so.

T721 (FR-727 (g), (h) rewritten, FR-728 updated): rules (g) and (h) have their own message NO_COMPUTED, so
the T720 -EncodedCommand and PowerShell computed-git cases moved from NO_PLAIN to NO_COMPUTED; (h) no longer
blocks ordinary commands that mention git; repo options after another option's value, --exec-path=<dir>,
`./git` and `git.bat` are NO_ALONE; env -S inside a short cluster is read as a script.

T722 (FR-727 (h) rewritten, FR-728, AC-727-1 and AC-728-1 updated): in a command that is not plain, any non-git
command whose words hold a `git` token (ignoring `{}()` around it) is NO_COMPUTED unless it is read-only, or is
New-Item/Set-Item with no alias: or function: path (so try {}, ., Invoke-Command, %, Start-Process are blocked and
`New-Item -ItemType Directory -Path C:\\src\\git` is allowed); env long options match by unambiguous prefix
(`--split-str=`, `--s=`); the NO_ALONE message names --exec-path and ./git. No earlier test changed outcome; the
T721 "mentions git" docstrings now state the read-only rule.

T727 (FR-727 (i), AC-727-2): data the shell can't run is judged as data in three exact forms. A Bash
`cat > FILE <<'DELIM'` heredoc (quoted delimiter, plain FILE not under .git or .deliver, delimiter line last) is
allowed whatever its body holds; a `gh pr create`/`gh pr edit` title in plain quotes may hold `(`, `,`, `#` or `!`
in Bash and PowerShell; a `[`/`[[` test is not a glob command name under (h). An unquoted delimiter, a pipe, a
second command, a backslash or curly quote, or a substitution in the title gets no exemption. No earlier test
changed outcome: the `git commit -F -` heredocs (HEREDOC_COMMIT, HEREDOC_COMMIT_UNQUOTED) are not a `cat` heredoc
and stay NO_PLAIN.

Acceptance criteria: AC-722-1, AC-723-1, AC-724-1 (revised after the 007 code review: PowerShell tool, quoting,
wrappers, current-branch resolution, `gh api` merges, `--signed`, unbalanced quotes, tools/guard_push.sh).

Written before the implementation (Constitution Article VII). Tests for revised behavior fail until the guard is
updated; that is expected.

No git history: HEAD and the current branch come from a fake git runner returning synthetic values; markers are
written to tmp_path. Branch names and shas are synthetic.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import guard_push
import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARD_SH = ROOT / "tools" / "guard_push.sh"

HEAD_SHA = "a" * 40
OTHER_SHA = "b" * 40
FEATURE_BRANCH = "feat-synthetic"
MAIN = "main"

SHELL_TOOLS = ["Bash", "PowerShell"]


class FakeGit:
    def __init__(self, head: str = HEAD_SHA, branch: str = FEATURE_BRANCH) -> None:
        self.head = head
        self.branch = branch
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str], *rest: Any, **kwargs: Any) -> str:
        self.calls.append(list(args))
        if list(args) == ["rev-parse", "HEAD"]:
            return self.head + "\n"
        if list(args) == ["rev-parse", "--abbrev-ref", "HEAD"]:
            return self.branch + "\n"
        return ""


def hook_json(command: str | None, tool: str = "Bash", cwd: Path | None = None) -> str:
    payload: dict[str, Any] = {"tool_name": tool, "tool_input": {} if command is None else {"command": command}}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    return json.dumps(payload)


def write_marker(root: Path, sha: str = HEAD_SHA, allow_push: bool = True) -> None:
    folder = root / ".deliver" / "reviewed"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sha}.json").write_text(json.dumps(
        {"sha": sha, "verdict": "CLEAN" if allow_push else "BLOCKED", "allow_push": allow_push,
         "reviewed_at": "2026-01-01T00:00:00+00:00"}), encoding="utf-8")


def guard(tmp_path: Path, command: str | None, tool: str = "Bash", git: FakeGit | None = None) -> int:
    return guard_push.main(hook_json(command, tool, cwd=tmp_path), root=tmp_path, git_runner=git or FakeGit())


# ---------------------------------------------------------------------------------------------------------------
# Allowed (AC-722-1, FR-724, FR-725)
# ---------------------------------------------------------------------------------------------------------------


HARMLESS = ["ls", "git status", "git push --dry-run", "git push --dry-run origin feat", "git push --help",
            "git push -h", "git push -n origin feat", "git log main",
            "git checkout main", "git pull origin main", "gh pr view 4", "gh pr create --draft", "echo done",
            "gh api repos/o/r/pulls/4"]

# Before FR-727 these quoted messages were allowed as data. FR-727 (c): a word that holds the tokens `git` and
# `push`, or `pr` and `merge`, is a push or merge the guard can't read as such, so it is blocked (NO_PLAIN). Such
# messages go through `git commit -F <file>` (AC-722-1).
QUOTED_PUSH_OR_MERGE_MESSAGES = ['git commit -m "fix; git push origin main"', 'git commit -m "see gh pr merge docs"',
                                 "git commit -m 'git push origin main && gh pr merge 4'", "echo 'gh pr merge 4'"]

HEREDOC_COMMIT = "git commit -F - <<'EOF'\nsubject\n\ngit push origin main\ngh pr merge 4\nEOF"
HEREDOC_COMMIT_UNQUOTED = "git commit -F - <<EOF\nsubject\n\ngit push origin main\ngh pr merge 4\nEOF"
MULTILINE_MESSAGE = 'git commit -m "subject\n\ngit push origin main\ngh pr merge 4\n"'


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", HARMLESS)
def test_ac_722_1_harmless_commands_allowed(tmp_path: Path, command: str, tool: str) -> None:
    """AC-722-1: ls, git status, git push --dry-run/--help/-h/-n, and commands that only name main without a
    push are allowed with no marker, through Bash and PowerShell."""
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", QUOTED_PUSH_OR_MERGE_MESSAGES)
def test_ac_722_1_quoted_push_or_merge_message_blocked(tmp_path: Path, command: str, tool: str,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    """AC-722-1 / FR-727 (c) (revised in T718): a quoted message holding `git push ...` or `gh pr merge ...` is
    blocked as NO_PLAIN with a marker, through Bash and PowerShell; it must go through `git commit -F <file>`.
    Before FR-727 these were allowed as data."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", [HEREDOC_COMMIT, HEREDOC_COMMIT_UNQUOTED, MULTILINE_MESSAGE])
def test_ac_722_1_commit_message_body_mentioning_push_blocked(tmp_path: Path, command: str, tool: str) -> None:
    """AC-722-1 / FR-727 (revised in T718): a heredoc commit message (its `<` is not plain, rule (a)), or a
    multi-line quoted message holding `git` and `push` tokens (rule (c)), whose lines are `git push origin main`
    and `gh pr merge 4` is blocked as NO_PLAIN, even with a marker. Before FR-727 the body was data and allowed."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


def test_ac_722_1_heredoc_then_real_push_still_checked(tmp_path: Path) -> None:
    """FR-722 edge: a command after the heredoc terminator is a real command and is still checked."""
    assert guard(tmp_path, HEREDOC_COMMIT + "\ngit push origin main") == 2


@pytest.mark.parametrize("tool", ["Read", "Edit", "Write", "Grep"])
def test_ac_722_1_non_shell_tool_allowed(tmp_path: Path, tool: str) -> None:
    """AC-722-1: a tool other than Bash or PowerShell is allowed, even when its input mentions git push."""
    assert guard(tmp_path, "git push origin main", tool=tool) == 0


@pytest.mark.parametrize("text", ["not json", "", "[]", "null", "{}", '{"tool_name": "Bash"}',
                                  '{"tool_name": "Bash", "tool_input": "git push origin main"}',
                                  '{"tool_name": "PowerShell", "tool_input": "git push origin main"}'])
def test_ac_722_1_invalid_hook_json_allowed(tmp_path: Path, text: str) -> None:
    """AC-722-1 / FR-725: input that is not valid hook JSON is allowed (exit 0) so a guard bug can't stop work."""
    assert guard_push.main(text, root=tmp_path, git_runner=FakeGit()) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_725_shell_tool_without_command_allowed(tmp_path: Path, tool: str) -> None:
    """FR-725 edge: a Bash or PowerShell call with no command field is allowed."""
    assert guard(tmp_path, None, tool=tool) == 0


def test_fr_723_unbalanced_quote_without_push_allowed(tmp_path: Path) -> None:
    """FR-723 fallback negative: a command that can't be tokenized but names no push or merge is allowed."""
    assert guard(tmp_path, 'echo "unclosed') == 0


# ---------------------------------------------------------------------------------------------------------------
# Always blocked (AC-723-1, FR-722, FR-723)
# ---------------------------------------------------------------------------------------------------------------


ALWAYS_BLOCKED = [
    "gh pr merge 4",
    "git push origin main",
    "git push origin HEAD:main",
    "git add . && gh pr merge 4 --squash",
    "git push origin refs/heads/main",
    "git push origin feat:main",
    "git push origin feat:refs/heads/main",
    "git push -u origin main",
    "git push --force origin main",
    "ls; git push origin main",
    "false || gh pr merge 4 --admin",
    "echo x | gh pr merge 4",
    "git status\ngit push origin main",
    # AC-723-1 wrapper and compound forms (review finding P1)
    "bash -c 'git push origin main'",
    "sh -c 'gh pr merge 4'",
    "(git push origin main)",
    "true & git push origin main",
    "echo $(git push origin main)",
    # Bash-only backtick substitution is in BASH_ALWAYS_BLOCKED (in PowerShell the backtick is an escape, FR-722)
    "env FOO=1 git push origin main",
    "env -i git push origin main",
    "command git push origin main",
    "sudo git push origin main",
    "nohup git push origin main",
    "GIT push origin main",
    "Gh pr merge 4",
    '"C:/Program Files/Git/cmd/git.exe" push origin main',
    "/usr/bin/git push origin main",
    "gh api -X PUT repos/o/r/pulls/4/merge",
    "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
    'pwsh -Command "git push origin main"',
    'powershell -Command "gh pr merge 4"',
    'eval "git push origin main"',
    # AC-723-1 refspec parsing (review finding P2)
    "git push --signed origin main",
    "git push --signed=yes origin main",
    "git push --all origin",
    "git push --mirror origin",
    "git push --branches origin",
    # FR-723 tokenizing fallback
    'git push origin main "',
]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ALWAYS_BLOCKED)
def test_ac_723_1_blocked_without_marker(tmp_path: Path, command: str, tool: str,
                                         capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1: gh pr merge, a gh api merge and a push to main are blocked (exit 2, reason on stderr) with no
    marker, in every wrapped or compound form, through Bash and PowerShell."""
    assert guard(tmp_path, command, tool=tool) == 2
    assert capsys.readouterr().err.strip()


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ALWAYS_BLOCKED)
def test_ac_723_1_blocked_with_marker(tmp_path: Path, command: str, tool: str,
                                      capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1: the same commands stay blocked when HEAD has an allow_push marker."""
    write_marker(tmp_path)
    assert guard(tmp_path, command, tool=tool) == 2
    assert capsys.readouterr().err.strip()


@pytest.mark.parametrize("command", ALWAYS_BLOCKED)
def test_ac_723_1_check_returns_reason(tmp_path: Path, command: str) -> None:
    """AC-723-1: check() returns a reason for each listed command, with or without a marker, on a feature branch."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH)
    assert guard_push.check(command, None, tmp_path, FEATURE_BRANCH)


@pytest.mark.parametrize("command", ["git push origin maintenance", "git push origin feat/main-fix",
                                     "git push origin main-backup", "git push origin HEAD:feat",
                                     "git push --signed origin feat"])
def test_fr_723_destinations_that_are_not_main(tmp_path: Path, command: str) -> None:
    """FR-723 negative: a branch whose name only contains 'main' is not main, and `--signed` does not take the
    remote as its value; with a marker these are allowed even while on main (explicit destination)."""
    write_marker(tmp_path)
    assert guard(tmp_path, command) == 0
    assert guard(tmp_path, command, git=FakeGit(branch=MAIN)) == 0


def test_fr_723_head_refspec_on_main_to_feature_allowed_with_marker(tmp_path: Path) -> None:
    """FR-723 edge: HEAD:feat while on main pushes to feat, not main; with a marker it is allowed."""
    write_marker(tmp_path)
    assert guard(tmp_path, "git push origin HEAD:feat", git=FakeGit(branch=MAIN)) == 0


# ---------------------------------------------------------------------------------------------------------------
# Current-branch resolution (AC-723-1, FR-723)
# ---------------------------------------------------------------------------------------------------------------


CURRENT_BRANCH_FORMS = ["git push origin HEAD", "git push origin @", "git push", "git push origin",
                        "git push -u origin HEAD"]
# FR-727 (a): `@` is not a plain character, so `git push origin @` is NO_PLAIN on any branch (see
# test_fr_727_t718_at_refspec_on_feature_branch_blocked); the feature-branch tests use the plain forms only.
PLAIN_CURRENT_BRANCH_FORMS = [c for c in CURRENT_BRANCH_FORMS if "@" not in c]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", CURRENT_BRANCH_FORMS)
def test_ac_723_1_current_branch_main_blocked_with_marker(tmp_path: Path, command: str, tool: str) -> None:
    """AC-723-1: `git push origin HEAD`, `@`, and a push with no refspec resolve to the current branch; on main
    they are blocked even with a marker."""
    write_marker(tmp_path)
    assert guard(tmp_path, command, tool=tool, git=FakeGit(branch=MAIN)) == 2


@pytest.mark.parametrize("command", CURRENT_BRANCH_FORMS)
def test_ac_723_1_check_current_branch_main_blocked(tmp_path: Path, command: str) -> None:
    """AC-723-1: check() with current_branch main blocks the current-branch forms even with a marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, MAIN)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", PLAIN_CURRENT_BRANCH_FORMS)
def test_fr_723_current_branch_feature_allowed_with_marker(tmp_path: Path, command: str, tool: str) -> None:
    """FR-723 / FR-724 negative: on a feature branch the current-branch forms are allowed with a marker and
    blocked without one."""
    git = FakeGit(branch=FEATURE_BRANCH)
    assert guard(tmp_path, command, tool=tool, git=git) == 2
    write_marker(tmp_path)
    assert guard(tmp_path, command, tool=tool, git=git) == 0
    assert ["rev-parse", "--abbrev-ref", "HEAD"] in git.calls


@pytest.mark.parametrize("command", PLAIN_CURRENT_BRANCH_FORMS)
def test_fr_723_check_current_branch_feature_allowed(tmp_path: Path, command: str) -> None:
    """FR-723: check() with current_branch feat allows the plain current-branch forms when HEAD has a marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH) is None


# ---------------------------------------------------------------------------------------------------------------
# Marker-gated push (AC-724-1, FR-724)
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_724_1_push_without_marker_blocked(tmp_path: Path, tool: str, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-724-1: git push -u origin feat with no marker is blocked and tells Claude to run the code-reviewer."""
    assert guard(tmp_path, "git push -u origin feat", tool=tool) == 2
    err = capsys.readouterr().err
    assert "code-reviewer" in err
    assert "/review-push" in err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_724_1_push_with_marker_allowed(tmp_path: Path, tool: str) -> None:
    """AC-724-1: the same push is allowed with a HEAD marker holding allow_push true."""
    write_marker(tmp_path)
    git = FakeGit()
    assert guard(tmp_path, "git push -u origin feat", tool=tool, git=git) == 0
    assert ["rev-parse", "HEAD"] in git.calls


# T719: `true & git push origin feat` moved to T719_CHAINED_WAS_MARKER_GATED (FR-728: NO_ALONE even with a marker).
# T720: `env FOO=1 git push`, `command git push`, `pwsh -Command "git push ..."` and `eval "git push ..."` moved to
# T720_WAS_ALLOWED_NOW_NOT_ALONE (FR-728: a real push runs with no wrapper, so NO_ALONE even with a marker).
WRAPPED_FEATURE_PUSHES = ["GIT push origin feat", "git push --signed origin feat"]

# FR-727: these wrapped feature pushes were marker-gated before; now they are NO_PLAIN even with a marker.
# `bash -c` has the separate word `-c` (rule (b)); `(`, `)` and `$` are not plain (rule (a)).
WRAPPED_FEATURE_PUSHES_NOT_PLAIN = ["bash -c 'git push origin feat'", "(git push origin feat)",
                                    "echo $(git push origin feat)"]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", WRAPPED_FEATURE_PUSHES)
def test_fr_724_wrapped_feature_push_needs_marker(tmp_path: Path, command: str, tool: str) -> None:
    """FR-722 / FR-724: a lone non-main push written as `GIT` or with `--signed` is blocked without a marker and
    allowed with one. (Wrapped forms are NO_ALONE since T720, FR-728.)"""
    assert guard(tmp_path, command, tool=tool) == 2
    write_marker(tmp_path)
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", WRAPPED_FEATURE_PUSHES_NOT_PLAIN)
def test_fr_727_t718_wrapped_feature_push_not_plain_blocked(tmp_path: Path, command: str, tool: str) -> None:
    """FR-727 (a)/(b) (revised in T718): `bash -c '...'`, `( ... )` and `$( ... )` around a feature push are not
    plain syntax; check() is NO_PLAIN without and with a marker and main() exits 2. Before FR-727 these were
    allowed with a marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


def test_fr_724_marker_allow_push_false_blocked(tmp_path: Path) -> None:
    """FR-724: a marker with allow_push false does not allow the push."""
    write_marker(tmp_path, allow_push=False)
    assert guard(tmp_path, "git push -u origin feat") == 2


def test_fr_724_marker_for_other_commit_blocked(tmp_path: Path) -> None:
    """FR-724: a marker for a different commit does not allow pushing HEAD."""
    write_marker(tmp_path, sha=OTHER_SHA)
    assert guard(tmp_path, "git push -u origin feat") == 2


def test_fr_724_corrupt_marker_blocked(tmp_path: Path) -> None:
    """FR-724 edge: a marker that is not valid JSON does not allow the push."""
    folder = tmp_path / ".deliver" / "reviewed"
    folder.mkdir(parents=True)
    (folder / f"{HEAD_SHA}.json").write_text("not json", encoding="utf-8")
    assert guard(tmp_path, "git push -u origin feat") == 2


# T719: `git add . && git commit -m x && git push` moved to T719_CHAINED_WAS_MARKER_GATED (FR-728: NO_ALONE).
# T720: `git status && git push` moved to T720_WAS_ALLOWED_NOW_NOT_ALONE (FR-728 rewritten: the push must be the
# only simple command on the line, read-only git included).
@pytest.mark.parametrize("command", ["git push", "git push origin"])
def test_fr_724_other_push_forms_need_marker(tmp_path: Path, command: str) -> None:
    """FR-722 / FR-724: bare git push forms on a feature branch are blocked without a marker and allowed with
    one."""
    assert guard(tmp_path, command) == 2
    write_marker(tmp_path)
    assert guard(tmp_path, command) == 0


def test_fr_728_t719_commit_message_naming_main_then_real_push_not_alone(tmp_path: Path) -> None:
    """FR-728 (revised in T719; was FR-727 (d) NO_MAIN in T718): `git commit -m "prep for main" && git push origin
    feat` runs a commit before a real push on the same line, so it is NO_ALONE without and with a marker. Rule (d)
    for a lone push whose text names main is covered by test_fr_727_t719_push_naming_main_is_main_word."""
    command = 'git commit -m "prep for main" && git push origin feat'
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH) == guard_push.NO_ALONE
    assert guard(tmp_path, command) == 2
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH) == guard_push.NO_ALONE
    assert guard(tmp_path, command) == 2


def test_fr_724_check_with_no_head_blocks_push(tmp_path: Path) -> None:
    """FR-724 edge: when HEAD can't be read, a push is blocked (no marker can match)."""
    write_marker(tmp_path)
    assert guard_push.check("git push -u origin feat", None, tmp_path)


def test_fr_724_check_allows_with_marker(tmp_path: Path) -> None:
    """FR-724: check() returns None for a non-main push when HEAD's marker allows it."""
    write_marker(tmp_path)
    assert guard_push.check("git push -u origin feat", HEAD_SHA, tmp_path) is None
    assert guard_push.check("ls", HEAD_SHA, tmp_path) is None


def test_fr_724_root_defaults_to_hook_cwd(tmp_path: Path) -> None:
    """FR-724: with no root given, markers are read under the cwd from the hook JSON."""
    write_marker(tmp_path)
    assert guard_push.main(hook_json("git push -u origin feat", cwd=tmp_path), git_runner=FakeGit()) == 0
    other = tmp_path / "elsewhere"
    other.mkdir()
    assert guard_push.main(hook_json("git push -u origin feat", cwd=other), git_runner=FakeGit()) == 2


def test_fr_722_git_global_option_before_push_still_guarded(tmp_path: Path) -> None:
    """FR-722 / FR-728 edge (revised in T719; was allowed with a marker): `git -C <dir> push` is still read as a
    git push, and FR-728 forbids -C on a real push, so it is NO_ALONE without and with a marker."""
    assert guard_push.check("git -C . push origin feat", HEAD_SHA, tmp_path, FEATURE_BRANCH) == guard_push.NO_ALONE
    assert guard(tmp_path, "git -C . push origin feat") == 2
    write_marker(tmp_path)
    assert guard_push.check("git -C . push origin feat", HEAD_SHA, tmp_path, FEATURE_BRANCH) == guard_push.NO_ALONE
    assert guard(tmp_path, "git -C . push origin feat") == 2


def test_fr_722_empty_command_allowed(tmp_path: Path) -> None:
    """FR-725 edge: an empty or blank command is allowed."""
    assert guard(tmp_path, "") == 0
    assert guard(tmp_path, "   \n") == 0


# ---------------------------------------------------------------------------------------------------------------
# Revised FR-722 / FR-723: shell-aware tokenizing (check(..., shell=...))
# ---------------------------------------------------------------------------------------------------------------


SHELL_BRANCH = "feat"

BASH_ALWAYS_BLOCKED = [
    "{ git push origin main; }",
    "if true; then git push origin main; fi",
    "if git push origin main; then echo ok; fi",
    "for x in 1; do git push origin main; done",
    "while false; do :; done; ! git push origin main",
    "! git push origin main",
    "bash -lc 'git push origin main'",
    "bash -ec 'git push origin main'",
    "git \\\n  push origin main",
    "timeout 60 git push origin main",
    "nice -n 10 git push origin main",
    '"C:\\Program Files\\Git\\cmd\\git.exe" push origin main',
    "B=main; git push origin HEAD:$B",
    "{ gh pr merge 4; }",
    "echo `git push origin main`",
]

POWERSHELL_ALWAYS_BLOCKED = [
    '& "C:\\Program Files\\Git\\cmd\\git.exe" push origin main',
    "C:\\Git\\cmd\\git.exe push origin main",
    "iex 'git push origin main'",
    'Invoke-Expression "git push origin main"',
    "git push origin ma`in",
    "gh pr merge 4",
]

SHELL_ALWAYS_BLOCKED = ([("Bash", c) for c in BASH_ALWAYS_BLOCKED]
                        + [("PowerShell", c) for c in POWERSHELL_ALWAYS_BLOCKED])

# FR-727 (a): the PowerShell backtick is not plain, so these feature pushes are NO_PLAIN even with a marker
# (before FR-727 they needed a marker and were allowed with one).
SHELL_BACKTICK_FEATURE_PUSHES = [
    ("PowerShell", "git push origin `\n  feature"),
    ("PowerShell", "git pu`sh origin feature"),
]

SHELL_ALLOWED = [
    ("Bash", "echo it's fine"),
]

# FR-727 (revised in T718): before FR-727 these were allowed as quoted or escaped data. Now a Bash `\` or a
# PowerShell backtick is not plain (rule (a)), and a quoted string holding `git` and `push` tokens is rule (c).
SHELL_QUOTED_PUSH_TEXT_NOT_PLAIN = [
    ("Bash", 'git commit -m "path C:\\temp; git push origin main"'),
    ("PowerShell", 'Write-Output "git push origin main"'),
    ("PowerShell", "echo `git push origin main`"),
]


@pytest.mark.parametrize(("shell", "command"), SHELL_ALWAYS_BLOCKED)
def test_fr_722_shell_forms_blocked_without_marker(tmp_path: Path, shell: str, command: str) -> None:
    """FR-722 / FR-723 (AC-723-1): shell words, combined flags, wrappers with arguments, continuations, quoted
    Windows paths, variable destinations, iex/Invoke-Expression and PowerShell backtick escapes still reach a
    push to main or gh pr merge; check() blocks with no marker on a feature branch."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell=shell)
    assert guard_push.check(command, None, tmp_path, SHELL_BRANCH, shell=shell)


@pytest.mark.parametrize(("shell", "command"), SHELL_ALWAYS_BLOCKED)
def test_fr_723_shell_forms_blocked_with_marker(tmp_path: Path, shell: str, command: str) -> None:
    """FR-723 (AC-723-1): the same commands stay blocked when HEAD has an allow_push marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell=shell)


@pytest.mark.parametrize(("shell", "command"), SHELL_BACKTICK_FEATURE_PUSHES)
def test_fr_727_t718_powershell_backtick_feature_push_not_plain(tmp_path: Path, shell: str, command: str) -> None:
    """FR-727 (a) (revised in T718): a PowerShell backtick continuation or escape inside a feature push is not
    plain syntax; check() is NO_PLAIN without and with a marker. Before FR-727 it was allowed with a marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell=shell) == guard_push.NO_PLAIN
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell=shell) == guard_push.NO_PLAIN


def test_fr_723_shell_unparsable_feature_push_blocked_with_marker(tmp_path: Path) -> None:
    """FR-723 (revised in T716, AC-723-1): an untokenizable Bash command naming git push (raw-text fallback) counts
    as a push to main, because the guard can't read its destination; check() is NO_MAIN without and with a
    marker. Before T716 this case needed a marker and was allowed with one."""
    command = "echo it's; git push origin feature"
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell="Bash") == guard_push.NO_MAIN
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell="Bash") == guard_push.NO_MAIN


@pytest.mark.parametrize(("shell", "command"), SHELL_ALLOWED)
def test_fr_722_shell_quoted_or_unparsable_text_allowed(tmp_path: Path, shell: str, command: str) -> None:
    """FR-722 / FR-723 negative (AC-722-1): an untokenizable command naming no push is allowed with no marker.
    (The quoted-push-text cases moved to test_fr_727_t718_quoted_or_escaped_push_text_blocked in T718.)"""
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell=shell) is None


@pytest.mark.parametrize(("shell", "command"), SHELL_QUOTED_PUSH_TEXT_NOT_PLAIN)
def test_fr_727_t718_quoted_or_escaped_push_text_blocked(tmp_path: Path, shell: str, command: str) -> None:
    """AC-722-1 / FR-727 (revised in T718): a Bash double-quoted message with a backslash, a PowerShell quoted
    string holding `git push origin main`, and PowerShell backticks around it are blocked as NO_PLAIN with a
    marker. Before FR-727 they were allowed as data."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell=shell) == guard_push.NO_PLAIN


def test_fr_722_check_shell_defaults_to_bash(tmp_path: Path) -> None:
    """FR-722: calls without shell keep working and behave as Bash."""
    command = "{ git push origin main; }"
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH) == guard_push.check(
        command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell="Bash")
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH)


def test_fr_722_main_passes_powershell_tool_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """FR-722 / FR-723 (AC-723-1): main() passes the hook tool_name as shell; a PowerShell payload running
    `iex 'git push origin main'` exits 2 with a reason, even with a marker."""
    assert guard(tmp_path, "iex 'git push origin main'", tool="PowerShell", git=FakeGit(branch=SHELL_BRANCH)) == 2
    assert capsys.readouterr().err.strip()
    write_marker(tmp_path)
    assert guard(tmp_path, "iex 'git push origin main'", tool="PowerShell", git=FakeGit(branch=SHELL_BRANCH)) == 2


# ---------------------------------------------------------------------------------------------------------------
# T710: redirections are not refspecs (FR-722), heads/ prefix and last-segment main (FR-723)
# ---------------------------------------------------------------------------------------------------------------


REDIRECT_ON_MAIN = ["git push 2>&1", "git push origin 2>&1", "git push origin > log.txt",
                    "git push origin >> log.txt", "git push origin 2> err.txt"]

REDIRECT_ON_MAIN_CASES = [(tool, c) for tool in SHELL_TOOLS for c in REDIRECT_ON_MAIN]

# FR-727 (a) (revised in T718): `*`, `{`, `}` and `<` are not plain, so these redirected pushes are NO_PLAIN
# before the lexer reads them (they were NO_MAIN through the lexer before FR-727). Still blocked with a marker.
REDIRECT_NOT_PLAIN_CASES = [("PowerShell", "git push origin *>&1", MAIN),
                            ("Bash", "git push origin {fd}>/dev/null", MAIN),
                            ("Bash", "git push origin <<< x main", FEATURE_BRANCH)]


@pytest.mark.parametrize(("tool", "command", "branch"), REDIRECT_NOT_PLAIN_CASES)
def test_fr_727_t718_redirect_not_plain_blocked(tmp_path: Path, tool: str, command: str, branch: str,
                                                capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-727 (a) (revised in T718): PowerShell `*>&1`, Bash `{fd}>` and Bash `<<<` redirects on a
    push hold characters outside the plain set; with a marker check() is NO_PLAIN and main() exits 2 with
    NO_PLAIN on stderr. Before FR-727 the lexer dropped the redirect and the push was NO_MAIN."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, branch, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool, git=FakeGit(branch=branch)) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), REDIRECT_ON_MAIN_CASES)
def test_ac_723_1_redirect_on_main_check_blocks_with_marker(tmp_path: Path, tool: str, command: str) -> None:
    """AC-723-1 / FR-722: on main, a redirection (`2>&1`, `> log.txt`, `>> log.txt`, `2> err.txt`) is not a
    refspec, so the push resolves to the current branch and check() returns NO_MAIN even when HEAD has an
    allow_push marker. (PowerShell `*>&1` is not plain since FR-727: test_fr_727_t718_redirect_not_plain_blocked.)"""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, MAIN, shell=tool) == guard_push.NO_MAIN


@pytest.mark.parametrize(("tool", "command"), REDIRECT_ON_MAIN_CASES)
def test_ac_723_1_redirect_on_main_guard_exits_2_with_marker(tmp_path: Path, tool: str, command: str,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: through main(), the same redirected pushes on main exit 2 with the NO_MAIN reason on
    stderr, with a marker."""
    write_marker(tmp_path)
    assert guard(tmp_path, command, tool=tool, git=FakeGit(branch=MAIN)) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), REDIRECT_ON_MAIN_CASES)
def test_ac_723_1_redirect_on_main_check_blocks_without_marker(tmp_path: Path, tool: str, command: str) -> None:
    """AC-723-1 / FR-722: without a marker the redirected push on main is also NO_MAIN (main wins over review)."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, MAIN, shell=tool) == guard_push.NO_MAIN


REDIRECT_FEATURE_PUSHES = ["git push origin feat 2>&1", "git push -u origin feat > log.txt"]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", REDIRECT_FEATURE_PUSHES)
def test_fr_722_redirect_feature_push_needs_marker(tmp_path: Path, command: str, tool: str) -> None:
    """FR-722 / FR-724 negative: a redirection does not over-block; a feature push with `2>&1` or `> log.txt`
    is NEED_REVIEW without a marker and allowed with one."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NEED_REVIEW
    assert guard(tmp_path, command, tool=tool) == 2
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_722_spaced_fd_is_a_refspec_word(tmp_path: Path, tool: str) -> None:
    """FR-722 edge: in `git push origin 2 > x` the `2` is not attached to `>`, so it is a refspec named 2 (not
    main); only `> x` is dropped. On a feature branch with a marker it is allowed."""
    write_marker(tmp_path)
    assert guard_push.check("git push origin 2 > x", HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, "git push origin 2 > x", tool=tool) == 0


HEADS_PREFIX_TO_MAIN = ["git push origin HEAD:heads/main", "git push origin heads/main",
                        "git push origin +HEAD:refs/heads/main", "git push origin HEAD:refs/heads/heads/main",
                        "git push origin feature/main", "git push origin HEAD:feature/main"]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", HEADS_PREFIX_TO_MAIN)
def test_ac_723_1_heads_prefix_to_main_blocked_with_marker(tmp_path: Path, command: str, tool: str,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-723: from a feature branch with a marker, a destination with `heads/` or `refs/heads/`
    removed, or whose last path segment is `main`, counts as main: check() returns NO_MAIN and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ["git push origin feat/main-fix", "git push origin maintenance",
                                     "git push origin heads/feat", "git push origin HEAD:refs/heads/main-backup"])
def test_fr_723_last_segment_not_main_allowed_with_marker(tmp_path: Path, command: str, tool: str) -> None:
    """FR-723 negative: a destination whose last path segment only contains `main` (or a heads/ feature branch)
    is not main; with a marker it is allowed."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None


# ---------------------------------------------------------------------------------------------------------------
# T711: Bash `&>`, `&>>` and `{fd}>` redirects (FR-722), matching refspec and abbreviated --all/--mirror/--branches
# (FR-723)
# ---------------------------------------------------------------------------------------------------------------


BASH_AMP_REDIRECT_TO_MAIN = ["git push &>/dev/null origin main", "git push &>>log origin main"]


@pytest.mark.parametrize("command", BASH_AMP_REDIRECT_TO_MAIN)
def test_ac_723_1_t711_bash_amp_redirect_push_to_main_blocked(tmp_path: Path, command: str,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: from a feature branch with a marker, Bash `&>` and `&>>` and their target are dropped,
    so `main` is still the destination: check() returns NO_MAIN and main() exits 2 with NO_MAIN on stderr."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


def test_ac_723_1_t711_bash_named_fd_redirect_on_main_blocked(tmp_path: Path,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-727 (a) (revised in T718): on main with a marker, `git push origin {fd}>/dev/null` holds `{`
    and `}`, which are not plain, so it is blocked before lexing: NO_PLAIN via check() and main() exits 2. Before
    FR-727 the lexer dropped the `{fd}>` redirect and the push resolved to main (NO_MAIN)."""
    command = "git push origin {fd}>/dev/null"
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, MAIN, shell="Bash") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="Bash", git=FakeGit(branch=MAIN)) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


def test_fr_722_t711_amp_redirect_feature_push_needs_marker(tmp_path: Path) -> None:
    """FR-722 / FR-724 negative: `git push origin feat &>/dev/null` from a feature branch does not over-block; it
    is NEED_REVIEW without a marker and allowed with one."""
    command = "git push origin feat &>/dev/null"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NEED_REVIEW
    assert guard(tmp_path, command, tool="Bash") == 2
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") is None
    assert guard(tmp_path, command, tool="Bash") == 0


def test_fr_722_t711_amp_redirect_non_push_allowed(tmp_path: Path) -> None:
    """FR-722 negative (AC-722-1): `ls &>/dev/null; git status` names no push and is allowed."""
    write_marker(tmp_path)
    assert guard_push.check("ls &>/dev/null; git status", HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") is None
    assert guard(tmp_path, "ls &>/dev/null; git status", tool="Bash") == 0


MATCHING_AND_ABBREVIATED_TO_MAIN = ["git push origin :", "git push origin +:", "git push --mirro origin",
                                    "git push --al origin", "git push --branch origin"]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", MATCHING_AND_ABBREVIATED_TO_MAIN)
def test_ac_723_1_t711_matching_refspec_and_abbreviated_options_blocked(tmp_path: Path, command: str, tool: str,
                                                                        capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-723: from a feature branch with a marker, the matching refspec `:` or `+:` and a unique
    prefix of `--mirror`, `--all` or `--branches` count as main: check() returns NO_MAIN and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


OPTION_FEATURE_PUSHES = ["git push --atomic origin feat", "git push --force-with-lease origin feat",
                         "git push -u origin feat"]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", OPTION_FEATURE_PUSHES)
def test_fr_723_t711_other_options_not_read_as_all(tmp_path: Path, command: str, tool: str) -> None:
    """FR-723 negative: options that are not a prefix of --all, --mirror or --branches (`--atomic`,
    `--force-with-lease`, `-u`) do not over-block; from a feature branch with a marker the push is allowed."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


# `git push origin <<< x main` moved to REDIRECT_NOT_PLAIN_CASES in T718 (`<` is not plain, FR-727 (a)).
REDIRECT_THEN_PUSH_TO_MAIN = ["git push origin > ; git push origin main", "git push origin >\ngit push origin main",
                              "git push origin >| x main"]


@pytest.mark.parametrize("command", REDIRECT_THEN_PUSH_TO_MAIN)
def test_ac_723_1_t711_redirect_edge_forms_still_reach_main(tmp_path: Path, command: str) -> None:
    """AC-723-1 / FR-722 (reviewer P3 regression): a dangling `>` before `;` or a newline does not swallow the
    next command, and `>|` drops only its target word; from a feature branch with a marker each is NO_MAIN."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_MAIN


# ---------------------------------------------------------------------------------------------------------------
# T712: --no-dry-run and unknown options fail closed, glob and brace refspecs count as main (FR-723, FR-724), no
# fd prefix on Bash `&>` (FR-722)
# ---------------------------------------------------------------------------------------------------------------


T712_TO_MAIN = [
    "git push -n --no-dry-run origin main",
    "git push --dry-run --no-dry-run origin main",
    "git push --push-o --dry-run origin main",
    "git push --no-d origin feat",
    "git push -x origin feat",
]

# FR-727 (a) (revised in T718): glob characters `*`, `?`, `[`, `]` and braces are not plain, so these refspecs
# are NO_PLAIN before lexing (they were NO_MAIN through the FR-723 glob rule before FR-727).
T712_GLOB_NOT_PLAIN = [
    ("Bash", 'git push origin "refs/heads/*"'),
    ("Bash", 'git push origin "+refs/heads/*:refs/heads/*"'),
    ("Bash", 'git push origin "refs/heads/m*"'),
    ("Bash", 'git push origin "feat:ma?n"'),
    ("Bash", 'git push origin "feat:[m]ain"'),
    ("PowerShell", 'git push origin "refs/heads/*"'),
    ("PowerShell", 'git push origin "+refs/heads/*:refs/heads/*"'),
    ("PowerShell", 'git push origin "refs/heads/m*"'),
    ("PowerShell", 'git push origin "feat:ma?n"'),
    ("PowerShell", 'git push origin "feat:[m]ain"'),
    ("Bash", "git push origin {main,feat}"),
    ("Bash", "git push origin feat:{main,x}"),
]


@pytest.mark.parametrize(("tool", "command"), T712_GLOB_NOT_PLAIN)
def test_fr_727_t718_glob_and_brace_refspec_not_plain(tmp_path: Path, tool: str, command: str,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-727 (a) (revised in T718): from a feature branch with a marker, a refspec holding `*`, `?`,
    `[` or a brace is not plain syntax: check() returns NO_PLAIN and main() exits 2 with NO_PLAIN on stderr.
    Before FR-727 these were NO_MAIN (FR-723 glob and brace rule)."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T712_TO_MAIN)
def test_ac_723_1_t712_unknown_option_glob_and_no_dry_run_blocked(tmp_path: Path, command: str, tool: str,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-723 / FR-724: from a feature branch with a marker, a later `--no-dry-run` cancels the dry
    run, and an unknown or abbreviated long option (`--push-o`, `--no-d`) or an unknown short option (`-x`)
    counts as main: check() returns NO_MAIN and main() exits 2. (Glob refspecs moved to
    test_fr_727_t718_glob_and_brace_refspec_not_plain in T718.)"""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_723_1_t712_no_dry_run_blocked_without_marker(tmp_path: Path, tool: str,
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-724: `git push -n --no-dry-run origin main` is not a dry run; with no marker it is NO_MAIN
    (main wins over review) and main() exits 2."""
    command = "git push -n --no-dry-run origin main"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


# Brace refspecs moved to T712_GLOB_NOT_PLAIN in T718 (FR-727 (a)).
BASH_T712_TO_MAIN = [
    "git push 2&>/dev/null main",
]


@pytest.mark.parametrize("command", BASH_T712_TO_MAIN)
def test_ac_723_1_t712_bash_brace_and_amp_redirect_blocked(tmp_path: Path, command: str,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 / FR-723: in Bash, in `git push 2&>/dev/null
    main` the `2` is an argument (the remote) because `&>` takes no fd prefix, so `main` is the refspec. From a
    feature branch with a marker: NO_MAIN via check() and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


T712_DRY_RUN_OR_HELP = [
    "git push --no-dry-run --dry-run origin main",
    "git push -n origin main",
    "git push --dry-run origin main",
    "git push origin main --dry-run",
    "git push --help",
    "git push -h",
]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T712_DRY_RUN_OR_HELP)
def test_fr_724_t712_last_dry_run_flag_wins_allowed(tmp_path: Path, command: str, tool: str) -> None:
    """FR-724 negative (AC-722-1): when the last of `--dry-run`, `-n`, `--no-dry-run` is `--dry-run` or `-n` (in
    any position) and no option counts as main, or `--help`/`-h` is the first argument, the push is allowed with
    no marker, even toward main."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


T712_KNOWN_OPTION_PUSHES = [
    "git push -u origin feat",
    "git push --set-upstream origin feat",
    "git push --force-with-lease origin feat",
    "git push --force-with-lease=feat:abc origin feat",
    "git push -f origin feat",
    "git push --atomic origin feat",
    "git push --tags origin feat",
    "git push --follow-tags origin feat",
    "git push --no-verify origin feat",
    "git push -q origin feat",
    "git push -uf origin feat",
    "git push -o ci.skip origin feat",
    "git push --push-option=ci.skip origin feat",
    "git push --push-option ci.skip origin feat",
    "git push --repo=origin feat",
    "git push --porcelain origin feat",
    "git push --recurse-submodules=check origin feat",
    "git push --signed=if-asked origin feat",
    "git push --no-thin origin feat",
    "git push --progress origin feat",
]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T712_KNOWN_OPTION_PUSHES)
def test_fr_723_t712_known_options_not_over_blocked(tmp_path: Path, command: str, tool: str) -> None:
    """FR-723 negative: exactly known long options (with or without `=value`), and short clusters made only of
    `4 6 q v f u d n` (plus `-o` with its value), do not count as main; from a feature branch with a marker
    check() returns None and main() exits 0."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ["git push -u origin feat", "git push --force-with-lease origin feat"])
def test_fr_724_t712_known_option_push_needs_marker(tmp_path: Path, command: str, tool: str) -> None:
    """FR-724 / AC-724-1: the same known-option feature pushes with no marker are NEED_REVIEW and main() exits 2."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NEED_REVIEW
    assert guard(tmp_path, command, tool=tool) == 2


# ---------------------------------------------------------------------------------------------------------------
# T713: git global options with a value, unknown global options and `$` subcommands fail closed, Bash `$'...'`,
# `$"..."` and process substitution, PowerShell curly quotes and `--%` (FR-722, FR-723)
# ---------------------------------------------------------------------------------------------------------------


T713_BOTH_TO_MAIN = [
    "git --attr-source HEAD push origin main",
    "git --bogus-opt push origin main",
]

# `git $x` does not hold `push` as a word, so it is not in strict mode (FR-727) and the lexer reads a `$`
# subcommand as a push to main (FR-722). T720: `git $'pu\x73h' origin main` moved to T720_BASH_NOT_PLAIN: strict
# mode now also turns on when a word decodes to push, and `$` is not plain, so it is NO_PLAIN (FR-727).
T713_BASH_TO_MAIN = [
    "git $x origin main",
]

T713_TO_MAIN_CASES = ([(tool, c) for tool in SHELL_TOOLS for c in T713_BOTH_TO_MAIN]
                      + [("Bash", c) for c in T713_BASH_TO_MAIN])

# FR-727 (revised in T718): these pushes to main were NO_MAIN through the lexer before FR-727. Now they are
# NO_PLAIN before lexing: `--config-env` is rule (b); `$`, `(`, `)`, `%` and the curly quotes are rule (a).
T713_NOT_PLAIN_CASES = (
    [(tool, "git --config-env core.pager=HOME push origin main") for tool in SHELL_TOOLS]
    + [("Bash", c) for c in ["git $'push' origin main", "git push $'--all' origin", 'git $"push" origin main',
                             "git push --repo <(true) origin main", "git push origin main >(cat)",
                             "cat <(git push origin main)"]]
    + [("PowerShell", c) for c in ["git \u2018push\u2019 origin main", "git push origin \u2018main\u2019",
                                   "git push origin \u201cmain\u201d",
                                   "git --% push --repo=' --all --repo=' origin", "git --% push origin main"]])


@pytest.mark.parametrize(("tool", "command"), T713_TO_MAIN_CASES)
def test_ac_723_1_t713_push_to_main_blocked_with_marker(tmp_path: Path, tool: str, command: str,
                                                        capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: from a feature branch with a marker, a push to main behind a git global option with a
    separate value (`--attr-source`), an unknown global option, or a `$` subcommand word that does not spell
    `push` in the text is NO_MAIN via check() and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T713_NOT_PLAIN_CASES)
def test_ac_727_1_t718_t713_hidden_push_to_main_not_plain(tmp_path: Path, tool: str, command: str,
                                                          capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-727 (a)/(b) (revised in T718): from a feature branch with a marker, a push to main behind
    `--config-env`, Bash `$'...'`/`$"..."` quoting, Bash process substitution (`<(...)`, `>(...)`), PowerShell
    curly quotes or PowerShell `--%` is NO_PLAIN via check() and main() exits 2 with NO_PLAIN on stderr. Before
    FR-727 the lexer read each of these as NO_MAIN."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


def test_fr_727_t718_bash_ansi_c_feature_push_not_plain(tmp_path: Path,
                                                        capsys: pytest.CaptureFixture[str]) -> None:
    """FR-727 (a) (revised in T718): in Bash, `git $'push' origin feat` holds `$`, which is not plain; it is
    NO_PLAIN without and with a marker and main() exits 2. Before FR-727 it was NEED_REVIEW without a marker."""
    command = "git $'push' origin feat"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_PLAIN


# T719: `git -C . push origin feat` is NO_ALONE under FR-728 (see test_fr_722_git_global_option_before_push_still_guarded).
T713_BOTH_FEATURE_PUSHES = [
    "git --no-pager push origin feat",
]

T713_FEATURE_PUSH_CASES = [(tool, c) for tool in SHELL_TOOLS for c in T713_BOTH_FEATURE_PUSHES]

# FR-727 (revised in T718): feature pushes that were allowed with a marker before FR-727 and are now NO_PLAIN
# even with one: `-c` and `--config-env` are rule (b); `$`, the curly quotes and `%` are rule (a).
T713_FEATURE_PUSH_NOT_PLAIN = ([(tool, c) for tool in SHELL_TOOLS
                                for c in ["git --config-env core.pager=HOME push origin feat",
                                          "git -c user.name=x push origin feat"]]
                               + [("Bash", "git push origin $'feat'"),
                                  ("PowerShell", "git push origin \u2018feat\u2019"),
                                  ("PowerShell", "git --% push origin feat")])


@pytest.mark.parametrize(("tool", "command"), T713_FEATURE_PUSH_CASES)
def test_fr_723_t713_feature_push_not_over_blocked(tmp_path: Path, tool: str, command: str) -> None:
    """FR-722 / FR-723 negative: a known git global option that is plain and is not `-c`/`--config-env`, -C,
    --git-dir or --work-tree (`--no-pager`) before a feature push does not count as main; from a feature branch with a marker
    check() returns None and main() exits 0."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize(("tool", "command"), T713_FEATURE_PUSH_NOT_PLAIN)
def test_fr_727_t718_t713_feature_push_not_plain(tmp_path: Path, tool: str, command: str) -> None:
    """FR-727 (a)/(b) (revised in T718): `git -c`, `git --config-env`, Bash `$'feat'`, PowerShell curly quotes
    and PowerShell `--%` around a feature push are NO_PLAIN even with a marker, and main() exits 2. Before
    FR-727 these were allowed with a marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


T713_BASH_NO_PUSH = [
    "diff <(git log -1) <(git log -2)",
    "git --no-pager log",
    "git --bogus-opt status",
]

# FR-727 (a) (revised in T718): these mention `push` as a word and hold `$` and `\`, so they are NO_PLAIN even
# though they run no push (before FR-727 they were allowed with no marker).
T713_BASH_MENTIONS_PUSH_NOT_PLAIN = [
    "echo $'it\\'s main push'",
    "git commit -m $'push to main\\n'",
]


@pytest.mark.parametrize("command", T713_BASH_NO_PUSH)
def test_ac_722_1_t713_bash_non_push_allowed_without_marker(tmp_path: Path, command: str) -> None:
    """AC-722-1 / FR-722 negative: in Bash, process substitutions with no push, a known global option before a
    non-push subcommand, and an unknown global option with no word containing `push` are allowed with no marker:
    check() returns None and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") is None
    assert guard(tmp_path, command, tool="Bash") == 0


@pytest.mark.parametrize("command", T713_BASH_MENTIONS_PUSH_NOT_PLAIN)
def test_fr_727_t718_bash_ansi_c_text_mentioning_push_not_plain(tmp_path: Path, command: str) -> None:
    """FR-727 (a) (revised in T718): a `$'...'` string mentioning `push` passed to `echo`, or used as a commit
    message, is NO_PLAIN with a marker and main() exits 2; a commit message that mentions push goes through
    `git commit -F <file>`. Before FR-727 these were allowed with no marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="Bash") == 2


# ---------------------------------------------------------------------------------------------------------------
# T714: `#` line comments in both shells, PowerShell `<# ... #>` block comments, `--shallow-file` and
# `--no-literal-pathspecs` global options, unknown global options fail closed for any push (FR-722)
# ---------------------------------------------------------------------------------------------------------------


T714_COMMENT_TO_MAIN = "# don't push yet\ngit push origin main\n# that's it"
T714_COMMENT_FEATURE_PUSH = "# it's a feature push\ngit push -u origin feat\n# that's all"


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_723_1_t714_comment_lines_around_push_to_main_blocked(tmp_path: Path, tool: str,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-727 (a) (revised in T718): comment lines around `git push origin main` hold `#`, which is not
    plain, so the command is blocked before lexing; from a feature branch with no marker check() is NO_PLAIN and
    main() exits 2. Before FR-727 the lexer read the push line and returned NO_MAIN."""
    command = T714_COMMENT_TO_MAIN
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t718_comment_lines_around_feature_push_not_plain(tmp_path: Path, tool: str,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """FR-727 (a) (revised in T718): a feature push between `#` comment lines is not plain syntax; check() is
    NO_PLAIN without and with a marker and main() exits 2. Before FR-727 it was NEED_REVIEW without a marker."""
    command = T714_COMMENT_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ["git push -u origin feat # then main later",
                                     "# note: don't\ngit push origin feat"])
def test_fr_727_t718_comment_with_feature_push_not_plain(tmp_path: Path, command: str, tool: str) -> None:
    """FR-727 (a) (revised in T718): a feature push with a `#` comment on its line or on the line before is not
    plain; from a feature branch with a marker check() is NO_PLAIN and main() exits 2. Before FR-727 the comment
    was skipped and the push was allowed with a marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ["echo a#b", "git log --grep='#1'"])
def test_ac_722_1_t714_hash_in_quotes_or_word_allowed_without_marker(tmp_path: Path, command: str,
                                                                     tool: str) -> None:
    """AC-722-1 / FR-722 negative: a `#` inside quotes or inside a word is data, not a comment, and the command is
    not a push; with no marker check() returns None and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t718_hash_in_message_mentioning_push_not_plain(tmp_path: Path, tool: str) -> None:
    """AC-722-1 / FR-727 (a) (revised in T718): `git commit -m "# don't push to main"` mentions `push` and holds
    `#`, so it is NO_PLAIN with a marker and main() exits 2 (use `git commit -F <file>`). Before FR-727 it was
    allowed with no marker."""
    write_marker(tmp_path)
    command = 'git commit -m "# don\'t push to main"'
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


def test_ac_723_1_t714_bash_hash_inside_word_not_a_comment(tmp_path: Path,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-727 (a) (revised in T718): `echo it#s fine; git push origin main` holds `#`, so it is blocked
    before lexing; from a feature branch with a marker check() is NO_PLAIN and main() exits 2. Before FR-727 the
    lexer read the push after `;` and returned NO_MAIN."""
    write_marker(tmp_path)
    command = "echo it#s fine; git push origin main"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize("command", ["<# don't #> git push origin main", "<# unclosed git push origin main"])
def test_ac_723_1_t714_powershell_block_comment_push_to_main_blocked(tmp_path: Path, command: str,
                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-727 (a) (revised in T718): a PowerShell `<# ... #>` block comment (closed or not) before a
    push to main holds `<` and `#`, so it is blocked before lexing; from a feature branch with a marker check() is
    NO_PLAIN and main() exits 2. Before FR-727 these were NO_MAIN."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


def test_fr_727_t718_powershell_multiline_block_comment_feature_push_not_plain(tmp_path: Path) -> None:
    """FR-727 (a) (revised in T718): a PowerShell `<# ... #>` block comment spanning lines before a feature push
    is not plain; from a feature branch with a marker check() is NO_PLAIN and main() exits 2. Before FR-727 it
    was allowed with a marker."""
    write_marker(tmp_path)
    command = "<# a\nb #>\ngit push -u origin feat"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2


T714_GLOBAL_OPTION_TO_MAIN = [
    "git --no-literal-pathspecs push --all origin",
    "git --shallow-file x push --mirror origin",
    "git --no-literal-pathspecs push origin :",
    "git --bogus-opt push origin feat",
]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T714_GLOBAL_OPTION_TO_MAIN)
def test_ac_723_1_t714_global_options_push_to_main_blocked(tmp_path: Path, command: str, tool: str,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: `--no-literal-pathspecs` (known flag) and `--shallow-file` (known, with a separate
    value) do not hide `push --all`, `--mirror` or the matching refspec `:`; and a push behind an unknown global
    option counts as a push to main even when its refspec names a feature branch. From a feature branch with a
    marker check() is NO_MAIN and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_723_1_t714_known_global_flag_head_push_on_main_blocked(tmp_path: Path, tool: str,
                                                                   capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: on branch main with a marker, `git --no-literal-pathspecs push origin HEAD` is read as a
    push of HEAD (main); check() is NO_MAIN and main() exits 2."""
    write_marker(tmp_path)
    command = "git --no-literal-pathspecs push origin HEAD"
    assert guard_push.check(command, HEAD_SHA, tmp_path, MAIN, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool, git=FakeGit(branch=MAIN)) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ["git --no-literal-pathspecs status", "git --shallow-file x log"])
@pytest.mark.parametrize("with_marker", [True, False])
def test_ac_722_1_t714_known_global_options_non_push_allowed(tmp_path: Path, command: str, tool: str,
                                                             with_marker: bool) -> None:
    """AC-722-1 / FR-722 negative: known global options (`--no-literal-pathspecs`, `--shallow-file` with its value)
    before a non-push subcommand are not a push; with or without a marker check() returns None and main()
    exits 0."""
    if with_marker:
        write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


# ---------------------------------------------------------------------------------------------------------------
# T715: PowerShell `#` at a token boundary inside a word, and `<#` mid-word, make the command unparsable, so the
# raw-text fallback decides (FR-722)
# ---------------------------------------------------------------------------------------------------------------


T715_MIDWORD_HASH_TO_MAIN = [
    "if ($true) {#don't\ngit push origin HEAD:main\n}# that's it",
    "Write-Output 'a'#don't\ngit push origin HEAD:main\n# that's it",
    "Write-Output \"a\"#don't\ngit push origin HEAD:main\n# that's it",
    "Write-Output $(1)#don't\ngit push origin HEAD:main\n# that's it",
    "$x=#don't\ngit push origin HEAD:main\n# that's it",
    "$h=@{a=1}#don't\ngit push origin HEAD:main\n# that's it",
    "Write-Output a<#x\ngit push origin HEAD:main\n#>b",
]
T715_MIDWORD_HASH_FEATURE_PUSH = "if ($true) {#don't\ngit push -u origin feat\n}# that's it"


@pytest.mark.parametrize("command", T715_MIDWORD_HASH_TO_MAIN)
def test_ac_723_1_t715_powershell_midword_hash_push_to_main_blocked(tmp_path: Path, command: str,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: in PowerShell, a `#` right after a quote, `{`, `}`, `=`, `(`, `)`, `;` or `,` inside a
    word, or a `<#` inside a word, makes the command unparsable; the raw-text fallback finds `git ... push ...
    main`. From a feature branch with no marker check() is NO_PLAIN and main() exits 2. Revised in T718: FR-727 (a)
    blocks it before lexing (characters outside the plain set), so the reason is NO_PLAIN, not NO_MAIN."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


def test_ac_723_1_t715_powershell_midword_hash_feature_push_blocked_without_marker(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 / FR-723 (revised in T716): in PowerShell, a feature push around a `{#` mid-word hash is
    unparsable, and an unparsable git push counts as a push to main; from a feature branch with no marker check()
    is NO_PLAIN and main() exits 2. Before T716 this expected NEED_REVIEW. Revised in T718: FR-727 (a)
    blocks it before lexing (characters outside the plain set), so the reason is NO_PLAIN, not NO_MAIN."""
    command = T715_MIDWORD_HASH_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


def test_ac_723_1_t715_powershell_midword_hash_feature_push_blocked_with_marker(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-723 (revised in T716): the same unparsable feature push, from a feature branch with a marker
    for HEAD, is NO_PLAIN (a marker never allows an unparsable push) and main() exits 2. Before T716 this was
    allowed. Revised in T718: FR-727 (a)
    blocks it before lexing (characters outside the plain set), so the reason is NO_PLAIN, not NO_MAIN."""
    write_marker(tmp_path)
    command = T715_MIDWORD_HASH_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize("command", ["Write-Output a#b", "$v#x", "if ($true) { git status } # done",
                                     "Write-Output 'x' # note", "git log --grep='#1'"])
def test_ac_722_1_t715_powershell_hash_non_push_allowed_without_marker(tmp_path: Path, command: str) -> None:
    """AC-722-1 / FR-722 negative: in PowerShell, a `#` inside a plain word, a `#` comment after whitespace, and a
    `#` inside quotes are not a push; with no marker check() returns None and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") is None
    assert guard(tmp_path, command, tool="PowerShell") == 0


# ---------------------------------------------------------------------------------------------------------------
# T716: any PowerShell mid-word `#` is unparsable, PowerShell here-strings, an unparsable git push counts as main
# (FR-722, FR-723)
# ---------------------------------------------------------------------------------------------------------------


T716_MIDWORD_HASH_TO_MAIN = [
    "$x = 1 +#don't\n2\ngit push origin HEAD:main\n$y = 1 +#that's\n2",
    "$y='ab'\n$x = $y.Length#don't\ngit push origin HEAD:main\n$z = $y.Length#that's",
    "$a=@(1)\n$x = $a[0]#don't\ngit push origin HEAD:main\n$z = $a[0]#that's",
]

T716_HERESTRING_TO_MAIN = [
    ("git commit --allow-empty -m @'\nFix: don't crash\n'@\ngit push origin HEAD:main\nWrite-Output @'\n"
     "It's ready\n'@"),
    ('git commit --allow-empty -m @"\nFix: say "no" to crash\n"@\ngit push origin HEAD:main\nWrite-Output @"\n'
     'It is "ready"\n"@'),
]

T716_HERESTRING_FEATURE_PUSH = "git commit -m @'\nFix: don't crash\n'@\ngit push -u origin feat"
T716_HERESTRING_BODY_ONLY = "git commit -m @'\nmention git push origin main here\n'@"
T716_HERESTRING_SUBSTITUTION = 'Write-Output @"\n$(git push origin main)\n"@'
T716_HERESTRING_UNCLOSED = "git commit -m @'\nno end\ngit push origin feat"

T716_UNPARSABLE_PUSH_WITH_MARKER = [
    ("Bash", "git push --all origin 'unclosed"),
    ("Bash", "git push origin feat 'unclosed"),
]

# FR-727 (a) (revised in T718): `(`, `$`, `{`, `#` and `}` are not plain, so this unparsable PowerShell push is
# NO_PLAIN before the FR-723 raw-text fallback runs (it was NO_MAIN before FR-727).
T716_UNPARSABLE_PUSH_NOT_PLAIN = [
    ("PowerShell", "if ($true) {#x\ngit push --all origin\n}"),
]

T716_UNPARSABLE_NO_PUSH = [
    ("PowerShell", "Write-Output a#b"),
    ("Bash", "echo 'unclosed"),
]


@pytest.mark.parametrize("command", T716_MIDWORD_HASH_TO_MAIN)
def test_ac_723_1_t716_powershell_any_midword_hash_push_to_main_blocked(tmp_path: Path, command: str,
                                                                        capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 / FR-723: in PowerShell, any unquoted `#` inside a word (after `+`, `.Length`, `]`) makes
    the command unparsable, so an apostrophe after it opens no quote that hides the push; the unparsable push
    counts as main. From a feature branch with no marker check() is NO_PLAIN and main() exits 2.
    Revised in T718: FR-727 (a)
    blocks it before lexing (characters outside the plain set), so the reason is NO_PLAIN, not NO_MAIN."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize("command", T716_HERESTRING_TO_MAIN)
def test_ac_723_1_t716_powershell_herestring_then_push_to_main_blocked(tmp_path: Path, command: str,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: a PowerShell here-string `@'`/`@"` runs to a line starting with `'@`/`"@`, so a quote
    character in its body does not swallow the `git push origin HEAD:main` line after it. From a feature branch
    with no marker check() is NO_PLAIN and main() exits 2. Revised in T718: FR-727 (a)
    blocks it before lexing (characters outside the plain set), so the reason is NO_PLAIN, not NO_MAIN."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


def test_fr_727_t718_powershell_herestring_then_feature_push_not_plain_without_marker(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """FR-727 (a) (revised in T718): a feature push after a closed PowerShell here-string holds `@`, which is not
    plain; from a feature branch with no marker check() is NO_PLAIN and main() exits 2. Before FR-727 it was
    NEED_REVIEW."""
    command = T716_HERESTRING_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


def test_fr_727_t718_powershell_herestring_then_feature_push_not_plain_with_marker(tmp_path: Path) -> None:
    """FR-727 (a) (revised in T718): the same feature push after a closed here-string, from a feature branch with
    a marker for HEAD, is NO_PLAIN and main() exits 2 (the commit and the push must be separate commands, the
    message through `git commit -F <file>`). Before FR-727 it was allowed with a marker."""
    write_marker(tmp_path)
    command = T716_HERESTRING_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2


def test_ac_722_1_t716_powershell_herestring_body_mentioning_push_blocked(tmp_path: Path) -> None:
    """AC-722-1 / FR-727 (a) (revised in T718): a PowerShell here-string commit message whose body mentions
    `git push origin main` is blocked as NO_PLAIN even with a marker; AC-722-1 now sends such messages through
    `git commit -F <file>`. Before FR-727 the body was data and allowed."""
    write_marker(tmp_path)
    command = T716_HERESTRING_BODY_ONLY
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2


@pytest.mark.parametrize("command", [T716_HERESTRING_SUBSTITUTION, T716_HERESTRING_UNCLOSED])
def test_ac_723_1_t716_powershell_herestring_substitution_or_unclosed_blocked(
        tmp_path: Path, command: str, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 / FR-723: a `$(git push origin main)` inside an `@"` here-string body is still checked,
    and an unclosed `@'` here-string is unparsable, so the push in it counts as main. From a feature branch with
    no marker check() is NO_PLAIN and main() exits 2. Revised in T718: FR-727 (a)
    blocks it before lexing (characters outside the plain set), so the reason is NO_PLAIN, not NO_MAIN."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T716_UNPARSABLE_PUSH_WITH_MARKER)
def test_ac_723_1_t716_unparsable_push_blocked_with_marker(tmp_path: Path, tool: str, command: str,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-723: when a plain command can't be tokenized (unbalanced quote in Bash), a `git ... push` in
    the raw text counts as a push to main (fail closed), even to a feature branch; from a feature branch with a
    marker check() is NO_MAIN and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T716_UNPARSABLE_PUSH_NOT_PLAIN)
def test_fr_727_t718_unparsable_push_not_plain_with_marker(tmp_path: Path, tool: str, command: str,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-727 (a) (revised in T718): an unparsable PowerShell push with a mid-word `#` holds characters
    outside the plain set; from a feature branch with a marker check() is NO_PLAIN and main() exits 2. Before
    FR-727 the raw-text fallback returned NO_MAIN."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T716_UNPARSABLE_NO_PUSH)
def test_ac_722_1_t716_unparsable_non_push_allowed(tmp_path: Path, tool: str, command: str) -> None:
    """AC-722-1 / FR-723 negative: an unparsable command that names no push or merge stays allowed with no
    marker; check() returns None and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


# ---------------------------------------------------------------------------------------------------------------
# tools/guard_push.sh end to end (FR-725, FR-726)
# ---------------------------------------------------------------------------------------------------------------


def _usable_bash() -> str | None:
    """A bash that runs scripts here; the Windows WSL launcher in System32 is skipped (it can't see C:/ paths)."""
    found = shutil.which("bash")
    if not found or "system32" in found.lower():
        return None
    return found


def run_guard_sh(tmp_path: Path, payload: str) -> subprocess.CompletedProcess[str]:
    bash = _usable_bash()
    if bash is None:
        pytest.skip("no usable bash on PATH")
    assert GUARD_SH.is_file(), "tools/guard_push.sh is missing"
    env = {**os.environ, "CLAUDE_PROJECT_DIR": ROOT.as_posix()}
    return subprocess.run([bash, GUARD_SH.as_posix()], input=payload, capture_output=True, text=True,
                          cwd=tmp_path, env=env, timeout=60, check=False)


def test_fr_725_guard_sh_blocks_push_to_main(tmp_path: Path) -> None:
    """FR-725 / FR-726: tools/guard_push.sh, fed Bash hook JSON for `git push origin main`, exits 2."""
    done = run_guard_sh(tmp_path, hook_json("git push origin main", cwd=tmp_path))
    assert done.returncode == 2, done.stderr
    assert done.stderr.strip()


def test_fr_725_guard_sh_blocks_powershell_merge(tmp_path: Path) -> None:
    """FR-725 / FR-726: tools/guard_push.sh blocks a PowerShell `gh pr merge` (exit 2)."""
    done = run_guard_sh(tmp_path, hook_json("gh pr merge 4", tool="PowerShell", cwd=tmp_path))
    assert done.returncode == 2, done.stderr


def test_fr_725_guard_sh_allows_harmless_command(tmp_path: Path) -> None:
    """FR-725 negative: tools/guard_push.sh allows `ls` (exit 0)."""
    done = run_guard_sh(tmp_path, hook_json("ls", cwd=tmp_path))
    assert done.returncode == 0, done.stderr


def test_fr_725_guard_sh_allows_invalid_json(tmp_path: Path) -> None:
    """FR-725 edge: tools/guard_push.sh allows input that is not hook JSON (exit 0)."""
    done = run_guard_sh(tmp_path, "not json")
    assert done.returncode == 0, done.stderr


# ---------------------------------------------------------------------------------------------------------------
# T717: PowerShell `@'`/`@"` inside a word is unparsable; text after a `$(...)` or backtick substitution inside
# double quotes or an `@"` here-string is checked as code (FR-722, FR-723)
# ---------------------------------------------------------------------------------------------------------------


T717_MIDWORD_HERESTRING_TO_MAIN = [
    "echo a@'\nx'; git push origin main\n'@ #'",
    'echo a@"\nx"; git push origin main\n"@ #"',
    "git commit -m=@'\nx'; git push origin main\n'@",
]

T717_TEXT_AFTER_SUBSTITUTION_TO_MAIN = [
    ("Bash", 'echo "$(case a in a) git push origin main;; esac)"'),
    ("Bash", 'echo "$(echo \\); git push origin main)"'),
    ("Bash", 'echo "$( #)\ngit push origin main\n)"'),
    ("Bash", 'echo "`echo x`; git push origin main"'),
    ("PowerShell", 'echo "$(\')\'; git push origin main)"'),
    ("PowerShell", 'echo @"\n$(\')\'; git push origin main)\n"@'),
]

T717_ACCEPTED_OVER_BLOCK = 'echo "$(date) git push origin main"'

T717_STILL_ALLOWED = [
    ("Bash", "git commit -m \"$(cat <<'EOF'\nT1: fix (FR-1)\nEOF\n)\""),
    ("Bash", 'git commit -m "$(date) done"'),
]

# FR-727 (a) (revised in T718): was in T717_STILL_ALLOWED; a here-string message that mentions a push holds `@`.
T717_HERESTRING_MENTIONING_PUSH = "git commit -m @'\ngit push origin main\n'@"


@pytest.mark.parametrize("command", T717_MIDWORD_HERESTRING_TO_MAIN)
def test_ac_723_1_t717_powershell_midword_herestring_push_to_main_blocked(tmp_path: Path, command: str,
                                                                          capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 / FR-723: in PowerShell an `@'` or `@"` inside a word (after `a` or `=`) is an ordinary
    quote, not a here-string, so the command is unparsable and the `git push origin main` in it counts as main.
    From a feature branch with no marker check() is NO_PLAIN and main() exits 2. Revised in T718: FR-727 (a)
    blocks it before lexing (characters outside the plain set), so the reason is NO_PLAIN, not NO_MAIN."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T717_TEXT_AFTER_SUBSTITUTION_TO_MAIN)
def test_ac_723_1_t717_text_after_substitution_in_quotes_push_to_main_blocked(
        tmp_path: Path, tool: str, command: str, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: the guard ends a `$(...)` at its first balanced `)`, which the shell may ignore (a `case`
    pattern, `\\)`, a comment or a quote). Inside double quotes or an `@"` here-string, the text after each `$(...)`
    or backtick substitution up to the closing quote is also checked as code, so the push to main is found. From
    a feature branch with no marker check() is NO_PLAIN and main() exits 2. Revised in T718: FR-727 (a)
    blocks it before lexing (characters outside the plain set), so the reason is NO_PLAIN, not NO_MAIN."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


def test_ac_723_1_t717_text_after_substitution_accepted_over_block(tmp_path: Path,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 edge: `echo "$(date) git push origin main"` only prints text, but the text after the
    `$(...)` inside double quotes is checked as code, so it is blocked as a push to main. The spec accepts this
    over-block. From a feature branch with no marker check() is NO_PLAIN and main() exits 2. Revised in T718: FR-727 (a)
    blocks it before lexing (characters outside the plain set), so the reason is NO_PLAIN, not NO_MAIN."""
    command = T717_ACCEPTED_OVER_BLOCK
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T717_STILL_ALLOWED)
def test_ac_722_1_t717_substitution_and_herestring_regressions_allowed(tmp_path: Path, tool: str,
                                                                       command: str) -> None:
    """AC-722-1 / FR-722 negative: a commit message built from a `$(cat <<'EOF' ...)` heredoc and a `"$(date) done"`
    message (neither mentions push or gh, so strict mode is off) stay allowed with no marker; check() returns None
    and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


def test_fr_727_t718_powershell_herestring_message_mentioning_push_blocked(tmp_path: Path) -> None:
    """AC-722-1 / FR-727 (a) (revised in T718): a PowerShell here-string at the start of a word whose body mentions
    `git push origin main` is NO_PLAIN with a marker and main() exits 2. Before FR-727 it was allowed as data."""
    write_marker(tmp_path)
    command = T717_HERESTRING_MENTIONING_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2


# ---------------------------------------------------------------------------------------------------------------
# T718: strict mode for commands that mention push or gh merge: plain syntax only, no xargs or git -c, hidden git
# push words and `main` with a push fail closed (FR-727; AC-722-1 updated, AC-727-1)
# ---------------------------------------------------------------------------------------------------------------


# T719: AC-727-1 (as updated in T719) allowed `git status && git push -u origin feature`; the chained
# `git add . && git commit -m "x" && git push -u origin feature` is NO_ALONE under FR-728 (T719_AC_728_1_NOT_ALONE).
# T720: AC-727-1 (updated again) allows `git push -u origin feature` on its own; `git status && git push -u origin
# feature` moved to T720_WAS_ALLOWED_NOW_NOT_ALONE (FR-728 rewritten: no other command, read-only git included).
T718_AC_727_1_ALLOWED = [
    "git push origin feature 2>&1",
    "git push -u origin feature",
]

T718_AC_727_1_NOT_PLAIN = [
    "git push origin feature; echo $(date)",
    'echo "$(case a in a) git push origin main;; esac)"',
    "git push origin feat,main",
    "echo main | xargs git push origin",
    "git -c push.default=matching push origin",
    "trap 'git push origin feature' EXIT",
    "coproc git push origin feature",
    'gh alias set m "pr merge"',
]

T718_AC_722_1_ALLOWED = [
    'git commit -m "fix push guard"',
    "git stash push -m wip",
    "git -C repo push --dry-run",
    "git commit -F - <<'EOF'\nT1: fix the guard (FR-1) # note <x>\nEOF",
]

T718_NOT_STRICT_OR_PLAIN_ALLOWED = [
    "python tools/mark_reviewed.py --findings .deliver/push/findings.json",
    'gh pr create --title "push guard" --body x',
]

T718_CONFIG_AND_EXEC_NOT_PLAIN = [
    "git -c push.default=matching push origin",
    "GIT_CONFIG_COUNT=1 git push origin feature",
    'git rebase --exec "git push origin feature" HEAD~1',
    'git rebase --exec "git push origin feature" base',
]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T718_AC_727_1_ALLOWED)
def test_ac_727_1_t718_plain_feature_push_allowed_with_marker(tmp_path: Path, command: str, tool: str) -> None:
    """AC-727-1 (updated in T720): `git push origin feature 2>&1` and `git push -u origin feature` are plain
    syntax and the push is the only command; from a feature branch with a marker check() returns None and main()
    exits 0, through Bash and PowerShell."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T718_AC_727_1_ALLOWED)
def test_ac_727_1_t718_plain_feature_push_needs_marker(tmp_path: Path, command: str, tool: str) -> None:
    """AC-727-1 / FR-724 negative: the same plain feature pushes with no marker are NEED_REVIEW (strict mode does
    not replace the review gate) and main() exits 2."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NEED_REVIEW
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T718_AC_727_1_NOT_PLAIN)
def test_ac_727_1_t718_not_plain_blocked_with_marker(tmp_path: Path, command: str, tool: str,
                                                     capsys: pytest.CaptureFixture[str]) -> None:
    """AC-727-1 / FR-727 (a)/(b)/(c): from a feature branch with a marker, `$(date)` after a push, a `case` inside
    `$(...)`, a comma refspec, `xargs`, `git -c`, `trap '...'`, `coproc` and `gh alias set m "pr merge"` are
    blocked as NO_PLAIN through Bash and PowerShell; main() exits 2 with NO_PLAIN on stderr."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_727_1_t718_push_then_main_word_is_blocked(tmp_path: Path, tool: str,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    """AC-727-1 / FR-728 (revised in T719; was NO_MAIN under FR-727 (d)): `git push origin feature && echo main`
    is blocked. `echo` shares the line with a real push, so FR-728 decides first: from a feature branch with a
    marker check() is NO_ALONE and main() exits 2 with NO_ALONE on stderr."""
    write_marker(tmp_path)
    command = "git push origin feature && echo main"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_ALONE in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
# T720: `git push origin feat && git log main-backup` moved to T720_WAS_ALLOWED_NOW_NOT_ALONE (FR-728: the push
# shares the line); the `main-backup` edge is now `git push -o main-backup origin feat` (a lone push).
@pytest.mark.parametrize("command", ["git push --dry-run origin feat; echo main",
                                     "git push -o main-backup origin feat"])
def test_fr_727_t718_main_rule_edges_allowed_with_marker(tmp_path: Path, command: str, tool: str) -> None:
    """FR-727 (d) negative: rule (d) applies only to a push that is not a dry run, and only to `main` as a word
    (`main-backup` is a longer name); from a feature branch with a marker check() returns None."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T718_AC_722_1_ALLOWED)
def test_ac_722_1_t718_strict_mode_allowed_without_marker(tmp_path: Path, command: str, tool: str) -> None:
    """AC-722-1 (updated): `git commit -m "fix push guard"`, `git stash push -m wip`, `git -C repo push
    --dry-run`, and a heredoc commit message with no push or gh word whose body has `#`, `(` and `<` are allowed
    with no marker through Bash and PowerShell; check() returns None and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T718_NOT_STRICT_OR_PLAIN_ALLOWED)
def test_fr_727_t718_push_in_path_or_plain_title_allowed(tmp_path: Path, command: str, tool: str) -> None:
    """FR-727 negative: `push` inside a path (`.deliver/push/findings.json`) is part of a longer name, so strict
    mode is off; `gh pr create --title "push guard"` is plain and holds no `git` token or merge. Both are allowed
    with no marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


def test_fr_727_t718_powershell_push_location_allowed(tmp_path: Path) -> None:
    """FR-727 negative: in PowerShell, `Push-Location x; git status` does not have `push` as a word (it is part of
    `Push-Location`), so strict mode is off and it is allowed with no marker."""
    command = "Push-Location x; git status"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") is None
    assert guard(tmp_path, command, tool="PowerShell") == 0


def test_fr_727_t718_quote_split_push_word_is_main(tmp_path: Path) -> None:
    """FR-727 / FR-723: `pu''sh` normalizes to `push`, so strict mode is on; `git pu''sh origin main` is plain and
    the lexer reads a push to main: NO_MAIN with a marker."""
    write_marker(tmp_path)
    assert guard_push.check("git pu''sh origin main", HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == (
        guard_push.NO_MAIN)


def test_fr_727_t718_quote_split_push_word_needs_marker(tmp_path: Path) -> None:
    """FR-727 / FR-724: `git pu''sh origin feature` is a plain feature push; NEED_REVIEW with no marker and
    allowed with one."""
    command = "git pu''sh origin feature"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NEED_REVIEW
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") is None


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t718_quote_split_push_word_turns_on_strict_mode(tmp_path: Path, tool: str) -> None:
    """FR-727 (b): strict mode is decided on the normalized text, so `echo x | xargs git pu''sh origin` holds
    `push` as a word and `xargs`: NO_PLAIN with a marker."""
    write_marker(tmp_path)
    command = "echo x | xargs git pu''sh origin"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t718_non_ascii_space_not_plain(tmp_path: Path, tool: str) -> None:
    """FR-727 (a) edge: a no-break space (U+00A0) between `push` and the remote is not an ASCII space, so the push
    is NO_PLAIN with a marker and main() exits 2."""
    write_marker(tmp_path)
    command = "git push\u00a0origin feature"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T718_CONFIG_AND_EXEC_NOT_PLAIN)
def test_fr_727_t718_config_and_rebase_exec_not_plain(tmp_path: Path, command: str, tool: str) -> None:
    """FR-727 (a)/(b)/(c): `git -c push.default=matching push origin` (separate `-c`), `GIT_CONFIG_COUNT=1 git
    push` (`GIT_CONFIG`), `git rebase --exec "git push ..." HEAD~1` (`~` is not plain, rule (a)) and `git rebase
    --exec "git push ..." base` (`git` and `push` tokens after the subcommand, rule (c)) are NO_PLAIN with a
    marker and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t718_at_refspec_on_feature_branch_blocked(tmp_path: Path, tool: str) -> None:
    """FR-727 (a) (moved from the FR-723 current-branch feature tests): `git push origin @` holds `@`, which is
    not plain, so on a feature branch with a marker it is NO_PLAIN and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check("git push origin @", HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == (
        guard_push.NO_PLAIN)
    assert guard(tmp_path, "git push origin @", tool=tool) == 2


def test_fr_727_t718_no_plain_message_suggests_commit_file() -> None:
    """FR-727 (a): the block message asks for plain syntax and suggests `git commit -F <file>`."""
    assert "plain syntax" in guard_push.NO_PLAIN
    assert "git commit -F <file>" in guard_push.NO_PLAIN


def test_fr_727_t718_main_exits_2_with_no_plain_on_stderr(tmp_path: Path,
                                                          capsys: pytest.CaptureFixture[str]) -> None:
    """FR-727 / FR-722: main() fed Bash hook JSON for `git push origin feature; echo $(date)` with a marker exits 2
    and writes the NO_PLAIN reason to stderr."""
    write_marker(tmp_path)
    assert guard(tmp_path, "git push origin feature; echo $(date)") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


def test_fr_727_t718_guard_sh_exits_2_with_no_plain(tmp_path: Path) -> None:
    """FR-727 / FR-725: tools/guard_push.sh, fed Bash hook JSON for `trap 'git push origin feature' EXIT`, exits 2
    with the NO_PLAIN reason on stderr."""
    done = run_guard_sh(tmp_path, hook_json("trap 'git push origin feature' EXIT", cwd=tmp_path))
    assert done.returncode == 2, done.stderr
    assert guard_push.NO_PLAIN in done.stderr


# ---------------------------------------------------------------------------------------------------------------
# T719: a real push is its own command (FR-728, AC-728-1); alias-style push words, git config and low-level push
# commands (FR-727 (e), (f), AC-727-1 updated); rule (d) has its own message (FR-727 (d), NO_MAIN_WORD)
# ---------------------------------------------------------------------------------------------------------------

# AC-727-1 additions, through both shells (the parser reads both the same way for these plain forms).
T719_AC_727_1_NOT_PLAIN = [
    "git config alias.p push; git p origin main",
    "git config push.default matching; git push",
    "git config remote.origin.push :; git push",
    "git config remote.origin.mirror true && git push",
    "git send-pack origin feature",
]

# Shell-specific alias forms (FR-727 (e)).
T719_ALIAS_NOT_PLAIN = [
    ("Bash", "alias p=git\np push origin main"),
    ("PowerShell", "Set-Alias p git; p push origin main"),
    ("PowerShell", "sal p git; p push origin feature"),
]

# FR-727 (f): low-level push commands are blocked in any mode; none of these has push as a word.
T719_PUSH_PLUMBING = [
    "git send-pack origin main",
    "git send-pack origin feature",
    "git http-push x",
    "git remote-https origin x",
]

# AC-728-1 (updated in T720) allowed with a marker: the push is the only simple command on the line, or is a dry
# run. The read-only chains allowed in T719 (`git status && git push ...`, a dry-run push then a real push,
# `git log -1; git push ...`, `git diff && git show && git push ...`) moved to T720_WAS_ALLOWED_NOW_NOT_ALONE.
T719_AC_728_1_ALLOWED = [
    "git push origin feature",
    "git push origin feature 2>&1",
    "git -C repo push --dry-run",
]

# AC-728-1 blocked with NO_ALONE even with a marker, through both shells.
T719_AC_728_1_NOT_ALONE = [
    "git checkout - && git push origin HEAD",
    "git switch other\ngit push",
    'git add . && git commit -m "x" && git push -u origin feature',
    "cd ../other && git push",
    "git -C ../other push origin HEAD",
    "git --git-dir=../other/.git push origin feature",
    "git --git-dir ../other/.git push origin feature",
    "git --work-tree=../w push origin feature",
    "git push -u origin feature && gh pr create --fill",
]

# Chained pushes that needed only a marker before T719 (moved from WRAPPED_FEATURE_PUSHES and
# test_fr_724_other_push_forms_need_marker); FR-728 now blocks them without and with a marker.
T719_CHAINED_WAS_MARKER_GATED = [
    "true & git push origin feat",
    "git add . && git commit -m x && git push",
]

# FR-727 (d): a lone push whose text names main, while its destination is not main. `-o` and `--push-option` take
# a separate value, so `main` is not a refspec. T720: `git log main; git push ...` and `git push ... && git status
# main` moved to T720_WAS_ALLOWED_NOW_NOT_ALONE: the push shares the line, so FR-728 (NO_ALONE) decides first.
T719_MAIN_WORD = [
    "git push -o main origin feature",
    "git push --push-option main origin feature",
]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T719_AC_727_1_NOT_PLAIN)
def test_ac_727_1_t719_config_and_send_pack_not_plain(tmp_path: Path, command: str, tool: str,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    """AC-727-1 (updated) / FR-727 (f): `git config` in a command that mentions push (git alias, push.default,
    remote.origin.push, remote.origin.mirror) and `git send-pack` are NO_PLAIN with a marker through Bash and
    PowerShell; main() exits 2 with NO_PLAIN on stderr."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T719_ALIAS_NOT_PLAIN)
def test_ac_727_1_t719_alias_push_word_not_plain(tmp_path: Path, tool: str, command: str) -> None:
    """AC-727-1 (updated) / FR-727 (e): `alias p=git` then a new line `p push origin main` (Bash),
    `Set-Alias p git; p push origin main` and `sal p git; p push origin feature` (PowerShell) run a command that is
    not git or gh with a push token: NO_PLAIN with a marker and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T719_PUSH_PLUMBING)
def test_fr_727_t719_push_plumbing_blocked_in_any_mode(tmp_path: Path, command: str, tool: str) -> None:
    """FR-727 (f) / AC-727-1: `git send-pack` (to main or a feature), `git http-push` and a `git remote-*` helper
    push without the word push, so strict mode is off; they are NO_PLAIN anyway, without and with a marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t719_git_config_alone_allowed(tmp_path: Path, tool: str) -> None:
    """FR-727 (f) negative: `git config user.name x` does not mention push, so strict mode is off and git config
    is allowed with no marker; check() returns None and main() exits 0."""
    assert guard_push.check("git config user.name x", HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, "git config user.name x", tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T719_AC_728_1_ALLOWED)
def test_ac_728_1_t719_push_with_read_only_git_allowed(tmp_path: Path, command: str, tool: str) -> None:
    """AC-728-1 (updated in T720): with a marker, `git push origin feature`, `git push origin feature 2>&1` and
    `git -C repo push --dry-run` are allowed through Bash and PowerShell; check() returns None and main() exits
    0."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_728_1_t719_status_then_push_needs_marker(tmp_path: Path, tool: str) -> None:
    """AC-728-1 / FR-724 negative: a lone `git push origin feature` with no marker is NEED_REVIEW (FR-728 does not
    replace the review gate) and main() exits 2. T720: was `git status && git push origin feature`, which is now
    NO_ALONE without a marker (test_fr_728_t720_was_allowed_now_not_alone)."""
    command = "git push origin feature"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NEED_REVIEW
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T719_AC_728_1_NOT_ALONE)
def test_ac_728_1_t719_push_not_alone_blocked_with_marker(tmp_path: Path, command: str, tool: str) -> None:
    """AC-728-1 / FR-728: with a marker, a real push after `git checkout -`, `git switch`, `git add`/`git commit`,
    `cd`, or with `-C`, `--git-dir` (attached or separate) or `--work-tree`, or followed by `gh pr create`, is
    NO_ALONE through Bash and PowerShell, and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T719_AC_728_1_NOT_ALONE + T719_CHAINED_WAS_MARKER_GATED)
def test_fr_728_t719_push_not_alone_blocked_without_marker(tmp_path: Path, command: str, tool: str) -> None:
    """FR-728 edge: with no marker the same commands are NO_ALONE, not NEED_REVIEW, because the push is not on its
    own (a review would not make them safe)."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T719_CHAINED_WAS_MARKER_GATED)
def test_fr_728_t719_chained_push_was_marker_gated_now_not_alone(tmp_path: Path, command: str, tool: str) -> None:
    """FR-728 (revised in T719): `true & git push origin feat` and `git add . && git commit -m x && git push` were
    allowed with a marker before T719; another command shares the line, so they are NO_ALONE with a marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    assert guard(tmp_path, command, tool=tool) == 2


def test_ac_728_1_t719_powershell_set_location_not_alone(tmp_path: Path) -> None:
    """AC-728-1 / FR-728: PowerShell `Set-Location ../other; git push` changes folder before the push: NO_ALONE
    with a marker."""
    write_marker(tmp_path)
    command = "Set-Location ../other; git push"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_ALONE
    assert guard(tmp_path, command, tool="PowerShell") == 2


def test_fr_727_t719_powershell_set_location_backslash_not_plain(tmp_path: Path) -> None:
    """FR-727 (a): `Set-Location ..\\other; git push` holds a backslash, which is not plain syntax, so rule (a)
    blocks it as NO_PLAIN before FR-728 is reached, with a marker."""
    write_marker(tmp_path)
    command = "Set-Location ..\\other; git push"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_728_1_t719_git_dir_env_not_plain(tmp_path: Path, tool: str) -> None:
    """AC-728-1 / FR-727 (b): `GIT_DIR=../other/.git git push origin HEAD` holds `GIT_DIR`, so strict mode blocks
    it as NO_PLAIN with a marker; `GIT_WORK_TREE` likewise."""
    write_marker(tmp_path)
    for command in ("GIT_DIR=../other/.git git push origin HEAD", "GIT_WORK_TREE=../w git push origin feature"):
        assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
        assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_728_t719_two_real_pushes_not_alone(tmp_path: Path, tool: str) -> None:
    """FR-728 (rewritten in T720): "the whole command shall be that one simple command". A second real push on
    the line breaks that, so `git push origin feature; git push origin feature` is blocked with a marker
    (NO_ALONE)."""
    write_marker(tmp_path)
    command = "git push origin feature; git push origin feature"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T719_MAIN_WORD)
def test_fr_727_t719_push_naming_main_is_main_word(tmp_path: Path, command: str, tool: str,
                                                   capsys: pytest.CaptureFixture[str]) -> None:
    """FR-727 (d): a real push that is alone and whose text names
    `main`, while its destination is a feature branch, counts as a push to main with its own message:
    NO_MAIN_WORD without and with a marker; main() exits 2 with NO_MAIN_WORD on stderr."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN_WORD
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN_WORD
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN_WORD in capsys.readouterr().err


def test_fr_727_t719_main_word_message_differs_from_no_main() -> None:
    """FR-727 (d): rule (d) has its own message, different from NO_MAIN, that says the command names main and to
    run git push on its own; NO_ALONE names FR-728."""
    assert guard_push.NO_MAIN_WORD != guard_push.NO_MAIN
    assert "main" in guard_push.NO_MAIN_WORD
    assert "on its own" in guard_push.NO_MAIN_WORD or "own command" in guard_push.NO_MAIN_WORD
    assert "FR-728" in guard_push.NO_ALONE
    assert guard_push.NO_ALONE not in (guard_push.NO_MAIN, guard_push.NO_PLAIN, guard_push.NEED_REVIEW)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t719_real_destination_main_stays_no_main(tmp_path: Path, tool: str) -> None:
    """FR-723 / FR-727 (d) boundary: a lone push whose destination is main is still NO_MAIN (not NO_MAIN_WORD)."""
    write_marker(tmp_path)
    assert guard_push.check("git push origin main", HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == (
        guard_push.NO_MAIN)


def test_fr_728_t719_main_exits_2_with_no_alone_on_stderr(tmp_path: Path,
                                                          capsys: pytest.CaptureFixture[str]) -> None:
    """FR-728 / FR-722: main() fed Bash hook JSON for `cd ../other && git push` with a marker exits 2 and writes
    the NO_ALONE reason to stderr."""
    write_marker(tmp_path)
    assert guard(tmp_path, "cd ../other && git push") == 2
    assert guard_push.NO_ALONE in capsys.readouterr().err


def test_fr_728_t719_guard_sh_exits_2_with_no_alone(tmp_path: Path) -> None:
    """FR-728 / FR-725: tools/guard_push.sh, fed Bash hook JSON for `git checkout - && git push origin HEAD`,
    exits 2 with the NO_ALONE reason on stderr."""
    done = run_guard_sh(tmp_path, hook_json("git checkout - && git push origin HEAD", cwd=tmp_path))
    assert done.returncode == 2, done.stderr
    assert guard_push.NO_ALONE in done.stderr


# ---------------------------------------------------------------------------------------------------------------
# T720: a real push is the only simple command on the line, first word git, no wrapper, assignment or
# substitution (FR-728 rewritten, AC-728-1 updated); env -S scripts, git-<sub> paths, --receive-pack/--exec, decoded
# and glob push words, -EncodedCommand and computed git commands (FR-723, FR-727 (g), (h), AC-727-1 updated)
# ---------------------------------------------------------------------------------------------------------------

# Synthetic PowerShell script for the -EncodedCommand cases: UTF-16LE then base64, as pwsh expects.
T720_ENCODED = base64.b64encode("git push origin main".encode("utf-16-le")).decode("ascii")

# Outcomes T720 changed on purpose: allowed with a marker before (T718/T719 lists and FR-724 wrapper tests), now
# NO_ALONE without and with a marker, because FR-728 says "the whole command shall be that one simple command,
# with its first word `git` (no other command, no substitution, no wrapper ...)".
T720_WAS_ALLOWED_NOW_NOT_ALONE = [
    "env FOO=1 git push origin feat",
    "command git push origin feat",
    'pwsh -Command "git push origin feat"',
    'eval "git push origin feat"',
    "git status && git push",
    "git status && git push -u origin feature",
    "git status && git push origin feature",
    "git push --dry-run origin feature && git push origin feature",
    "git log -1; git push origin feature",
    "git diff && git show && git push origin feature",
    "git push origin feat && git log main-backup",
    "git log main; git push origin feature",
    "git push origin feature && git status main",
]

# New FR-728 / AC-728-1 cases: NO_ALONE without and with a marker, through both shells.
T720_NOT_ALONE = [
    "git log -1 X --output=.git/refs/heads/feature && git push origin feature",
    "git log -1 X --output=.git/refs/heads/feature --format=tformat:abc && git push origin feature",
    "HOME=../other git push",
    "GIT_COMMON_DIR=../other/.git git push origin HEAD",
    "XDG_CONFIG_HOME=x git push origin feature",
    "sudo git push origin feature",
    "timeout 10 git push origin feature",
    "nohup git push origin feature",
    "bash -lc 'git push origin feature'",
    'pwsh -Command "git push origin feature"',
    'iex "git push origin feature"',
    "echo hi; git push origin feature",
    "git push origin feature && gh pr view",
    "gh pr create --title x && git push origin feature",
    "env -S 'git push origin feature'",
    "env -S 'git push origin feature' x",
    "/usr/lib/git-core/git-push origin feature",
    "git-push origin feature",
]

# FR-723 / FR-727: NO_MAIN with a marker through both shells. The main check comes before FR-728, so a wrapped
# push to main is NO_MAIN, not NO_ALONE.
T720_TO_MAIN = [
    # env -S s, env -Ss and env --split-string[=]s are read as the script s (FR-727).
    "env -S 'git push origin main'",
    "env -S'git push origin main'",
    "env --split-string='git push origin main'",
    "env --split-string 'git push origin main'",
    # git-<sub> from git's libexec folder is read as git <sub> (FR-727).
    "/usr/lib/git-core/git-push origin main",
    "git-push origin main",
    # --receive-pack and --exec count as main even on a dry run (FR-723).
    'git push -n "--receive-pack=git-push origin HEAD:main;true" ../local',
    "git push -n --exec=x ../local",
    "git push --dry-run --receive-pack x ../local",
    "git push -n --receive-pack=x ../local",
    "git push -n --exec x",
    "git push --receive-pack=x origin feature",
    "git -C repo push -n --exec=x",
    # a wrapped push to main: the main check comes first.
    "sudo git push origin main",
    "env FOO=1 git push origin main",
    "nice git push origin main",
    # a git subcommand with a glob or brace character is suspect and counts as main (FR-727, FR-722).
    "git pu?h origin main",
    "git pu{s,}h origin main",
    "git pu?h origin feature",
    "git pu[s]h origin feature",
    "git p?sh origin feature",
]

# FR-727 (f): NO_PLAIN without and with a marker, through both shells.
T720_NOT_PLAIN = [
    "/usr/lib/git-core/git-send-pack origin feature:main",
    "/usr/lib/git-core/git-http-push https://x/r.git main",
    "git-send-pack origin feature",
    "git-remote-https origin x",
]

# T721 changed these on purpose: NO_PLAIN in T720, now NO_COMPUTED, because FR-727 (g) blocks pwsh or powershell
# with -EncodedCommand or a prefix of it "in any mode", and T721 gives rules (g) and (h) their own message
# (NO_COMPUTED: encoded text the guard can't read).
T720_ENCODED_NOW_COMPUTED = [
    f"pwsh -EncodedCommand {T720_ENCODED}",
    f"powershell -enc {T720_ENCODED}",
    f"pwsh -e {T720_ENCODED}",
    f"pwsh -ec {T720_ENCODED}",
    f"powershell /enc {T720_ENCODED}",
    f"pwsh -ENC {T720_ENCODED}",
    f"pwsh -NoProfile -EncodedCommand {T720_ENCODED}",
]

# Bash-only NO_PLAIN: a word that decodes to push turns on strict mode, and `$`, `(`, `)` are not plain (FR-727).
T720_BASH_NOT_PLAIN = [
    '"$(git --exec-path)/git-push" origin main',
    "alias p=git\np $'pu\\x73h' origin main",
    "git $'pu\\x73h' origin main",
    "git $'pu\\x73h' origin feature",
]

# T721 changed these on purpose: NO_PLAIN in T720, now NO_COMPUTED. FR-727 (h): "in a command that is not plain,
# these are blocked in any mode, with their own message (a computed git command): a `git` command with no
# subcommand word ... (PowerShell `git ("pu"+"sh")`); ... an alias or function definer ... with a `git` token
# (`Set-Alias p git`)".
T720_POWERSHELL_NOW_COMPUTED = [
    'git ("pu"+"sh") origin main',
    "Set-Alias p git; p ('pu'+'sh') origin main",
]

T720_NOT_PLAIN_CASES = ([(tool, c) for tool in SHELL_TOOLS for c in T720_NOT_PLAIN]
                        + [("Bash", c) for c in T720_BASH_NOT_PLAIN])

T720_NOW_COMPUTED_CASES = ([(tool, c) for tool in SHELL_TOOLS for c in T720_ENCODED_NOW_COMPUTED]
                           + [("PowerShell", c) for c in T720_POWERSHELL_NOW_COMPUTED])

# Not a real push or merge: allowed with no marker through both shells.
T720_ALLOWED_NO_MARKER = [
    "pwsh -ExecutionPolicy Bypass -File x.ps1",
    "echo $(git rev-parse HEAD)",
    "git log --oneline -5",
    'gh pr create --title "Merge PR template fix" --body-file x.md',
    'gh pr create --title "push guard" --body x',
    'gh pr edit 3 --title "Merge guard fix"',
    'gh pr create --title "pr merge notes" --body-file x.md',
    "git commit -F - <<'EOF'\nT2: tidy the guard (FR-2) # see <y>\nEOF",
    "git status && git push --dry-run origin feature",
    "git push --help; echo x",
]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T720_WAS_ALLOWED_NOW_NOT_ALONE)
def test_fr_728_t720_was_allowed_now_not_alone(tmp_path: Path, command: str, tool: str,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    """FR-728 (rewritten in T720) / AC-728-1: these feature pushes were allowed with a marker before T720 (a wrapper
    such as env, command, pwsh -Command or eval, or read-only git on the same line). A real push must now be the
    only simple command, first word git, so check() is NO_ALONE without and with a marker and main() exits 2 with
    NO_ALONE on stderr."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_ALONE in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T720_NOT_ALONE)
def test_ac_728_1_t720_push_not_alone_blocked(tmp_path: Path, command: str, tool: str) -> None:
    """AC-728-1 (updated in T720) / FR-728: `git log ... --output=.git/refs/heads/feature && git push`, a variable
    assignment (`HOME=`, `GIT_COMMON_DIR=`, `XDG_CONFIG_HOME=`), a wrapper (sudo, timeout, nohup, bash -lc,
    pwsh -Command, iex, env -S), another command (echo, gh), or a `git-push` path, with a feature destination, is
    NO_ALONE without and with a marker through Bash and PowerShell; main() exits 2."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T720_TO_MAIN)
def test_ac_727_1_t720_push_to_main_blocked_with_marker(tmp_path: Path, command: str, tool: str,
                                                        capsys: pytest.CaptureFixture[str]) -> None:
    """AC-727-1 (updated in T720) / FR-723 / FR-727: `env -S 'git push origin main'` (and -S attached,
    --split-string), `/usr/lib/git-core/git-push origin main`, `--receive-pack` or `--exec` even on a dry run, a
    wrapped push to main (main is checked before FR-728), and a git subcommand with a glob or brace character
    (`git pu?h origin main`) count as main: NO_MAIN with a marker through Bash and PowerShell; main() exits 2 with
    NO_MAIN on stderr."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


def test_ac_727_1_t720_powershell_dashed_push_exe_to_main(tmp_path: Path) -> None:
    """AC-727-1 / FR-727: in PowerShell, `& 'C:/Program Files/Git/mingw64/libexec/git-core/git-push.exe' origin
    main` runs git-push from git's libexec folder, read as `git push`: NO_MAIN with a marker."""
    write_marker(tmp_path)
    command = "& 'C:/Program Files/Git/mingw64/libexec/git-core/git-push.exe' origin main"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2


def test_ac_727_1_t720_powershell_dashed_push_exe_feature_not_alone(tmp_path: Path) -> None:
    """FR-728: PowerShell `& '.../git-core/git-push.exe' origin feature` is a `git-push` path, not a command whose
    first word is git: NO_ALONE with a marker."""
    write_marker(tmp_path)
    command = "& 'C:/Program Files/Git/mingw64/libexec/git-core/git-push.exe' origin feature"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_ALONE


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_723_t720_env_split_string_after_option_with_value_is_main(tmp_path: Path, tool: str) -> None:
    """FR-727: "The guard ... reads `env -S s`, `env -Ss` and `env --split-string[=]s` as the script `s` (like
    `bash -c`)"; FR-723 / section 9: the guard fails closed. `env -u X -S 'git push origin main'` is env -S with an
    option before it (GNU env `-u NAME`), so the script is a push to main: NO_MAIN with a marker, and blocked
    without one."""
    command = "env -u X -S 'git push origin main'"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize(("tool", "command"), T720_NOT_PLAIN_CASES)
def test_ac_727_1_t720_not_plain_blocked(tmp_path: Path, tool: str, command: str,
                                         capsys: pytest.CaptureFixture[str]) -> None:
    """AC-727-1 (updated in T720 and T721) / FR-727 (c), (f): `git-send-pack`/`git-http-push` paths and
    `git-remote-*`, Bash `"$(git --exec-path)/git-push"`, `alias p=git` then `p $'pu\\x73h' origin main`, and
    `git $'pu\\x73h' ...` (a decoded push word) are NO_PLAIN without and with a marker; main() exits 2 with NO_PLAIN
    on stderr. The -EncodedCommand and PowerShell computed-git cases moved to test_fr_727_t721_t720_cases_now_computed
    (T721)."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T720_NOW_COMPUTED_CASES)
def test_fr_727_t721_t720_cases_now_computed(tmp_path: Path, tool: str, command: str,
                                             capsys: pytest.CaptureFixture[str]) -> None:
    """FR-727 (g), (h) (updated in T721) / AC-727-1: these T720 cases were NO_PLAIN. T721 gives (g) and (h) their
    own message, so pwsh/powershell -EncodedCommand (and -enc, -e, -ec, /enc, -ENC), PowerShell
    `git ("pu"+"sh") origin main` (no subcommand word) and `Set-Alias p git; p ('pu'+'sh') origin main` (an alias
    definer with a git token) are NO_COMPUTED without and with a marker; main() exits 2 with NO_COMPUTED on
    stderr."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_COMPUTED
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_COMPUTED
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_COMPUTED in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T720_ALLOWED_NO_MARKER)
def test_ac_727_1_t720_allowed_without_marker(tmp_path: Path, command: str, tool: str) -> None:
    """AC-727-1 / AC-722-1 / FR-727 negative: `pwsh -ExecutionPolicy Bypass -File x.ps1` (no -EncodedCommand
    prefix), `echo $(git rev-parse HEAD)`, `git log --oneline -5`, `gh pr create`/`gh pr edit` with a title that
    holds Merge, push or `pr merge` (exempt from rule (c)), a heredoc commit message with `(`, `#` and `<` and no
    push or gh word, and dry-run or help pushes that share the line (FR-728 applies only to a real push) are
    allowed with no marker; check() returns None and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ["git push origin feature", "git push -u origin feature",
                                     "git push origin feature 2>&1"])
def test_ac_728_1_t720_lone_push_allowed_with_marker(tmp_path: Path, command: str, tool: str) -> None:
    """AC-728-1 (updated in T720) positive: a lone plain push to a feature branch is NEED_REVIEW without a marker
    and allowed with one, through Bash and PowerShell."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NEED_REVIEW
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


def test_fr_727_t720_no_plain_message_mentions_body_file() -> None:
    """FR-727: the NO_PLAIN message tells the user to keep PR titles plain and use `--body-file` for the body."""
    assert "--body-file" in guard_push.NO_PLAIN


def test_fr_728_t720_no_alone_message_says_only_command() -> None:
    """FR-728: the NO_ALONE message says to run git push as the only command on the line."""
    assert "only command" in guard_push.NO_ALONE


def test_fr_727_t720_guard_sh_exits_2_for_env_split_string_to_main(tmp_path: Path) -> None:
    """FR-727 / FR-725: tools/guard_push.sh, fed Bash hook JSON for `env -S 'git push origin main'` with a marker,
    exits 2 with the NO_MAIN reason on stderr."""
    write_marker(tmp_path)
    done = run_guard_sh(tmp_path, hook_json("env -S 'git push origin main'", cwd=tmp_path))
    assert done.returncode == 2, done.stderr
    assert guard_push.NO_MAIN in done.stderr


# ---------------------------------------------------------------------------------------------------------------
# T721: repo options after another global option's value, first word git, git.exe or an absolute path (FR-728);
# env -S in a short cluster, --EncodedCommand dash forms (g), git @(...) and glob command names (h), and rule (h)
# narrowed to alias definers with its own message NO_COMPUTED (FR-727)
# ---------------------------------------------------------------------------------------------------------------

# FR-728: "the push shall not use the git options -C, --git-dir, --work-tree or --exec-path=<dir>, wherever they
# appear among the global options (the separate values of other global options such as --namespace x are
# skipped)". NO_ALONE without and with a marker, through both shells.
T721_REPO_OPTION_AFTER_VALUE = [
    "git --namespace x -C ../other push origin HEAD",
    "git --namespace x -C ../other push",
    "git --attr-source HEAD --work-tree ../other push origin feature",
    "git --shallow-file x --git-dir ../other/.git push origin feature",
    "git --exec-path=/tmp/x push origin feature",
]

# FR-728: the first word may be "an absolute path whose last part is git or git.exe (not ./git or git.bat)".
T721_FIRST_WORD_NOT_ALONE = [
    "./git push origin feature",
    "git.bat push origin feature",
]

# FR-727: "reads env -S s ... (the values of env's -u, -C ... before it are skipped, and S inside a short cluster
# such as -vS, -iS or -0S is read the same way)". The script is a push naming main, so NO_MAIN (FR-723: a push the
# guard reads as main is blocked even with a marker).
T721_ENV_CLUSTER_TO_MAIN = [
    "S=s env -vS 'git pu${S}h origin main'",
    "env -u X -vS 'git pu${S}h origin main'",
    "env -0S 'git push origin main'",
    "env -iS 'git push origin main'",
    "env -iu X -S 'git push origin main'",
]

# FR-727 (g): "-EncodedCommand, any prefix of it such as -e or -enc, or -ec is blocked in any mode, whether the
# flag starts with /, -, --, or an en, em or horizontal-bar dash". \u2013 en dash, \u2014 em dash, \u2015 bar.
T721_ENCODED_DASH_FORMS = [
    f"pwsh --EncodedCommand {T720_ENCODED}",
    f"pwsh --e {T720_ENCODED}",
    f"pwsh \u2013EncodedCommand {T720_ENCODED}",
    f"pwsh \u2014enc {T720_ENCODED}",
    f"pwsh \u2015enc {T720_ENCODED}",
    f"pwsh -enc {T720_ENCODED}",
    f"powershell /e {T720_ENCODED}",
]

# FR-727 (h): computed git commands in a command that is not plain, NO_COMPUTED in any mode.
T721_POWERSHELL_COMPUTED = [
    'git @("pu"+"sh") origin main',  # a subcommand that is not a literal name
    "git -P @('pu'+'sh') origin main",  # same, after a global flag
    'git ("pu"+"sh") origin main',  # no subcommand word
    "Set-Alias p git; p ('pu'+'sh') origin main",  # an alias definer with a git token
]
T721_BASH_COMPUTED = [
    "/usr/lib/git-core/gi?-push origin main",  # a command name with a glob character
]

# FR-727 (h) narrowed in T721 and rewritten in T722: an ordinary command that mentions git is not blocked when it
# is plain, is git itself, or is a read-only command (grep, ls, echo) with no unread script word. Allowed with no
# marker, through both shells.
T721_MENTIONS_GIT_ALLOWED = [
    "grep -rn git tools/*.py",
    "ls ~/.config/git",
    'echo "$(git --version)"',
    "echo $(git rev-parse HEAD)",
    "git log --oneline -5",
]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T721_REPO_OPTION_AFTER_VALUE)
def test_fr_728_t721_repo_option_after_value_not_alone(tmp_path: Path, command: str, tool: str,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    """FR-728 (updated in T721) / AC-728-1: -C, --work-tree or --git-dir after another global option and its
    separate value (--namespace x, --attr-source HEAD, --shallow-file x), and --exec-path=<dir>, are NO_ALONE
    without and with a marker; main() exits 2 with NO_ALONE on stderr."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_ALONE in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_728_t721_namespace_value_skipped_push_allowed(tmp_path: Path, tool: str) -> None:
    """FR-728 negative: `git --namespace x push origin feature` has no repo option (the value x of --namespace is
    skipped), so it is NEED_REVIEW without a marker and allowed with one."""
    command = "git --namespace x push origin feature"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NEED_REVIEW
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize(("tool", "command"), [
    ("Bash", "/usr/bin/git push origin feature"),
    ("PowerShell", "/usr/bin/git push origin feature"),
    ("PowerShell", "git.exe push origin feature"),
    ("Bash", "git.exe push origin feature"),
    ("PowerShell", "C:/Git/cmd/git.exe push origin feature"),
])
def test_fr_728_t721_first_word_git_exe_or_absolute_path_allowed(tmp_path: Path, tool: str, command: str) -> None:
    """FR-728 (updated in T721) positive: a first word that is git.exe or an absolute path whose last part is git or
    git.exe is a lone push: NEED_REVIEW without a marker, allowed with one."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NEED_REVIEW
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T721_FIRST_WORD_NOT_ALONE)
def test_fr_728_t721_relative_git_or_git_bat_not_alone(tmp_path: Path, command: str, tool: str,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    """FR-728 (updated in T721): `./git` (not an absolute path) and `git.bat` (not git or git.exe) as the first word
    are NO_ALONE without and with a marker; main() exits 2 with NO_ALONE on stderr."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_ALONE in capsys.readouterr().err


def test_fr_728_t721_powershell_quoted_path_with_space_blocked(tmp_path: Path) -> None:
    """FR-727 (e) / FR-727 (h) last sentence / FR-728: PowerShell `& 'C:/Program Files/Git/cmd/git.exe' push origin
    feature`. `&` is a separate operator, so the lexed command word is `C:/Program Files/Git/cmd/git.exe`, an
    absolute path to git.exe, but it holds whitespace. FR-727 says a command word that still holds whitespace is a
    script the guard did not read, so the guard does not take it as git; in strict mode rule (e) then sees a
    non-git command with a push token and blocks it as NO_PLAIN, even with a marker. Accepted over-block (fails
    closed): run git from PATH, or an absolute path with no space."""
    command = "& 'C:/Program Files/Git/cmd/git.exe' push origin feature"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T721_ENV_CLUSTER_TO_MAIN)
def test_fr_727_t721_env_split_string_in_short_cluster_is_main(tmp_path: Path, command: str, tool: str,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    """FR-727 (updated in T721): `S` inside an env short cluster (-vS, -0S, -iS) and after -u X or -iu X is read as
    env -S, so the script `git push origin main` (or `git pu${S}h ...`) is a push to main: NO_MAIN without a
    marker; main() exits 2 with NO_MAIN on stderr."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T721_ENCODED_DASH_FORMS)
def test_fr_727_t721_encoded_command_dash_forms_computed(tmp_path: Path, command: str, tool: str,
                                                        capsys: pytest.CaptureFixture[str]) -> None:
    """FR-727 (g) (updated in T721): pwsh/powershell with --EncodedCommand, --e, an en, em or horizontal-bar dash
    before EncodedCommand or enc, -enc, or /e is NO_COMPUTED without and with a marker; main() exits 2 with
    NO_COMPUTED on stderr."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_COMPUTED
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_COMPUTED
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_COMPUTED in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t721_pwsh_file_without_encoded_flag_allowed(tmp_path: Path, tool: str) -> None:
    """FR-727 (g) negative: `pwsh -ExecutionPolicy Bypass -File x.ps1` has no -EncodedCommand prefix: allowed with
    no marker."""
    command = "pwsh -ExecutionPolicy Bypass -File x.ps1"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize(("tool", "command"), [("PowerShell", c) for c in T721_POWERSHELL_COMPUTED]
                         + [("Bash", c) for c in T721_BASH_COMPUTED])
def test_fr_727_t721_computed_git_command_blocked(tmp_path: Path, tool: str, command: str,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """FR-727 (h) (updated in T721): PowerShell `git @("pu"+"sh")` and `git -P @('pu'+'sh')` (subcommand not a
    literal name), `git ("pu"+"sh")` (no subcommand word), `Set-Alias p git; p (...)` (alias definer with a git
    token), and Bash `/usr/lib/git-core/gi?-push` (glob in a command name) are NO_COMPUTED without and with a
    marker; main() exits 2 with NO_COMPUTED on stderr."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_COMPUTED
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_COMPUTED
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_COMPUTED in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T721_MENTIONS_GIT_ALLOWED)
def test_fr_727_t721_command_mentioning_git_allowed(tmp_path: Path, command: str, tool: str) -> None:
    """FR-727 (h) negative (narrowed in T721, rewritten in T722): grep, ls and echo are read-only commands, so a git
    argument or a git substitution does not block them even when the command is not plain, and
    `git log --oneline -5` is git itself; all are allowed with no marker through both shells."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


def test_fr_727_t721_powershell_get_command_git_allowed(tmp_path: Path) -> None:
    """FR-727 (h) negative: PowerShell `(Get-Command git).Source`. Get-Command is in the read-only list (T722), so
    its git word does not block it: allowed with no marker."""
    command = "(Get-Command git).Source"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") is None
    assert guard(tmp_path, command, tool="PowerShell") == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t721_command_v_git_accepted_over_block(tmp_path: Path, tool: str) -> None:
    """FR-727 (h): `test -x "$(command -v git)" && echo ok`. Accepted over-block: the guard unwraps `command -v git`
    (command is a wrapper) to a bare `git` with no subcommand word and no info flag, in a command that is not
    plain, so it is NO_COMPUTED even though it only looks git up."""
    command = 'test -x "$(command -v git)" && echo ok'
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_COMPUTED
    assert guard(tmp_path, command, tool=tool) == 2


def test_fr_727_t721_no_computed_message_differs_and_cites_g_h() -> None:
    """FR-727 (h): computed git commands are blocked "with their own message": NO_COMPUTED differs from NO_PLAIN
    and names FR-727 g and h."""
    assert guard_push.NO_COMPUTED != guard_push.NO_PLAIN
    assert "FR-727" in guard_push.NO_COMPUTED
    assert "g and h" in guard_push.NO_COMPUTED


# ---------------------------------------------------------------------------------------------------------------
# T722: env long options match by unambiguous prefix; FR-727 (h) blocks any non-git command with a git word in a
# command that is not plain, unless it is read-only or New-Item/Set-Item without an alias: or function: path;
# NO_ALONE names --exec-path and ./git (FR-727, FR-728)
# ---------------------------------------------------------------------------------------------------------------

# FR-727: "long options match by any unambiguous prefix, as GNU env's getopt_long does, so --split-str=s and --s=s
# are --split-string" (and --un is --unset, whose value is skipped). The script is a push to main: NO_MAIN with no
# marker, through both shells (AC-727-1 lists `env --split-str='git push origin main'`).
T722_ENV_PREFIX_TO_MAIN = [
    "env --split-str='git push origin main'",
    "env --split='git push origin main'",
    "env --s='git push origin main'",
    "env --un X --split-s 'git push origin main'",
]

# FR-727 (h) rewritten in T722: "any other command whose words hold git as a token (ignoring {, }, ( and ) around
# it), such as try { git (...) }, . git (...), Invoke-Command { git (...) }, % { git (...) } or Start-Process git
# (...), unless the command is a read-only one ... or is New-Item/Set-Item (ni/si) with no alias: or function:
# path". PowerShell, NO_COMPUTED without and with a marker.
T722_POWERSHELL_LAUNCHERS = [
    'try { git ("pu"+"sh") origin main } catch {}',
    '. git ("pu"+"sh") origin main',
    'Invoke-Command { git ("pu"+"sh") origin main }',
    'icm -ScriptBlock { git ("pu"+"sh") origin main }',
    '1 | % { git ("pu"+"sh") origin main }',
    "Start-Process -Wait -NoNewWindow git (\"pu\"+\"sh\"),'origin','main'",
    "New-Item -Path alias:p -Value git; p ('pu'+'sh') origin main",
]

# FR-727 (h) negative: read-only commands (grep, ls, echo, Get-Command, Select-String, Get-ChildItem), New-Item
# with no alias: or function: path, and env with no git word. Allowed with no marker.
T722_ALLOWED_BOTH = [
    "grep -rn git tools/*.py",
    "ls ~/.config/git",
    'echo "$(git --version)"',
    "echo $(git rev-parse HEAD)",
]
T722_ALLOWED_POWERSHELL = [
    "(Get-Command git).Source",
    "Select-String -Path *.py -Pattern git",
    "New-Item -ItemType Directory -Path C:\\src\\git",
    "Get-ChildItem C:\\src\\git",
]
T722_ALLOWED_CASES = ([(tool, c) for tool in SHELL_TOOLS for c in T722_ALLOWED_BOTH]
                      + [("PowerShell", c) for c in T722_ALLOWED_POWERSHELL]
                      + [("Bash", "env FOO=1 python x.py")])


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T722_ENV_PREFIX_TO_MAIN)
def test_ac_727_1_t722_env_long_option_prefix_is_main(tmp_path: Path, command: str, tool: str,
                                                     capsys: pytest.CaptureFixture[str]) -> None:
    """AC-727-1 (updated in T722) / FR-727: env long options match by unambiguous prefix, so `--split-str=`,
    `--split=`, `--s=` and `--split-s` (after `--un X`, a prefix of --unset whose value is skipped) are read as
    --split-string and the script `git push origin main` is a push to main: NO_MAIN with no marker; main() exits
    2 with NO_MAIN on stderr, through Bash and PowerShell."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_728_t722_env_long_option_prefix_feature_not_alone(tmp_path: Path, tool: str,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    """FR-728 / FR-727 (T722): `env --s='git push origin feature'` is env --split-string (prefix match), a wrapped
    feature push, so it is NO_ALONE even with a marker; main() exits 2 with NO_ALONE on stderr."""
    command = "env --s='git push origin feature'"
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_ALONE
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_ALONE in capsys.readouterr().err


@pytest.mark.parametrize("command", T722_POWERSHELL_LAUNCHERS)
def test_ac_727_1_t722_powershell_launcher_with_git_word_computed(tmp_path: Path, command: str,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    """AC-727-1 (updated in T722) / FR-727 (h): PowerShell try {}, dot-sourcing, Invoke-Command/icm, % (ForEach),
    Start-Process and `New-Item -Path alias:p -Value git` each run a git command the guard can't read, in a
    command that is not plain: NO_COMPUTED without and with a marker; main() exits 2 with NO_COMPUTED on
    stderr."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_COMPUTED
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_COMPUTED
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_COMPUTED in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T722_ALLOWED_CASES)
def test_fr_727_t722_read_only_or_item_command_with_git_word_allowed(tmp_path: Path, tool: str,
                                                                     command: str) -> None:
    """FR-727 (h) negative (T722): grep, ls and echo (with a git substitution), PowerShell Get-Command,
    Select-String, Get-ChildItem, `New-Item -ItemType Directory -Path C:\\src\\git` (no alias: or function: path)
    and Bash `env FOO=1 python x.py` (no git word) are allowed with no marker; main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_727_t722_alias_definer_alone_plain_allowed(tmp_path: Path, tool: str) -> None:
    """FR-727 (h) applies only "in a command that is not plain". `New-Item -Path alias:p -Value git` on its own is
    plain and has no push word, so it is allowed with no marker. Setting an alias beforehand and pushing in a
    later command is out of scope (spec section 9: "state set up before the command (git aliases, ... shell
    functions)")."""
    command = "New-Item -Path alias:p -Value git"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


def test_fr_728_t722_no_alone_message_names_exec_path_and_dot_git() -> None:
    """FR-728 (T722): the NO_ALONE message names --exec-path and ./git, the forms T721 added to the rule."""
    assert "--exec-path" in guard_push.NO_ALONE
    assert "./git" in guard_push.NO_ALONE

# T722: a read-only command loses its exemption when an option makes it run another command (FR-727 (h)).
T722_RUN_OPTION_CASES = [
    ("Bash", "find . -maxdepth 0 -exec git $(printf pu)sh origin main \\;"),
    ("Bash", "find . -maxdepth 0 -execdir git $(printf pu)sh origin main \\;"),
    ("Bash", "find . -maxdepth 0 -okdir git $(printf pu)sh origin main \\;"),
    ("PowerShell", "find . -maxdepth 0 -exec git (\"pu\"+\"sh\") origin main ';'"),
    ("Bash", "rg --pre git $(printf pu)sh x"),
    ("Bash", "sort --compress-program=git $(printf pu)sh x"),
]


@pytest.mark.parametrize(("tool", "command"), T722_RUN_OPTION_CASES)
def test_fr_727_t722_read_only_command_with_run_option_computed(tmp_path: Path, tool: str, command: str) -> None:
    """FR-727 (h): find -exec/-execdir/-okdir, rg --pre and sort --compress-program run another command, so the
    read-only exemption does not apply: NO_COMPUTED without and with a marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_COMPUTED
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_COMPUTED


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_fr_727_t722_find_without_run_option_still_allowed(tmp_path: Path, tool: str) -> None:
    """FR-727 (h) negative: find with no run option stays read-only."""
    assert guard_push.check("find . -name '*.py' -path '*git*'", HEAD_SHA, tmp_path, FEATURE_BRANCH,
                            shell=tool) is None

# T723: script blocks and provider-qualified alias paths (FR-727 (h)); PowerShell assignments of git output.
T723_COMPUTED_CASES = [
    '1 | where { git ("pu"+"sh") origin main }',
    '1 | sort { git ("pu"+"sh") origin main }',
    "'a' | gc -Path { git (\"pu\"+\"sh\") origin main }",
    "'a' | Test-Path -Path { git (\"pu\"+\"sh\") origin main }",
    "'a' | ls -Path { git (\"pu\"+\"sh\") origin main }",
    '1 | Select-String -Pattern x -Path { git ("pu"+"sh") origin main }',
    'cd { git ("pu"+"sh") origin main }',
    "ni Microsoft.PowerShell.Core\\Alias::p -Value git; p ('pu'+'sh') origin main",
    "New-Item -Path Alias:\\p -Value git; p ('pu'+'sh') origin main",
    "$b = git ('pu'+'sh') origin main",
]


@pytest.mark.parametrize("command", T723_COMPUTED_CASES)
def test_ac_727_1_t723_script_block_or_provider_alias_computed(tmp_path: Path, command: str) -> None:
    """AC-727-1 / FR-727 (h): a read-only command with a `{` script block (where, sort, delay-bind -Path { }) and
    New-Item with a provider-qualified alias path run a git command the guard can't read: NO_COMPUTED without and
    with a marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_COMPUTED
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_COMPUTED


T723_ALLOWED_CASES = [
    "$b = git rev-parse --abbrev-ref HEAD",
    "$files = git ls-files; $files.Count",
    "New-Item -ItemType Directory -Path C:\\src\\git",
    "Select-String -Path *.py -Pattern git",
]


@pytest.mark.parametrize("command", T723_ALLOWED_CASES)
def test_fr_727_t723_assignment_and_read_only_allowed(tmp_path: Path, command: str) -> None:
    """FR-727 (h) negative: `$b = git ...` is read as the git command after `=`; New-Item without an alias or
    function path and Select-String without a script block stay allowed, with no marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") is None

# T724: Bash runs $(...) or `...` in an array subscript given to printf -v, test -v, let, declare, unset or read,
# even inside single quotes (FR-727 (h)); PowerShell $b=git is read as a git command.
T724_SUBSCRIPT = "'a[$( git $(echo pu)sh origin main)]'"
T724_COMPUTED_CASES = [
    f"printf -v {T724_SUBSCRIPT} x",
    f"test -v {T724_SUBSCRIPT}",
    "let 'a[$(git $(echo pu)sh origin main)]=1'",
    f"declare {T724_SUBSCRIPT}",
    f"unset {T724_SUBSCRIPT}",
    f"read {T724_SUBSCRIPT} < /dev/null",
    "printf -v 'a[`git $(echo pu)sh origin main`]' x",
]


@pytest.mark.parametrize("command", T724_COMPUTED_CASES)
def test_ac_727_1_t724_array_subscript_computed(tmp_path: Path, command: str) -> None:
    """AC-727-1 / FR-727 (h): a word holding $( or a backtick ends the read-only exemption, and git is matched
    inside a word: NO_COMPUTED without and with a marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_COMPUTED
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_COMPUTED


@pytest.mark.parametrize(("tool", "command"), [
    ("PowerShell", "$b=git rev-parse HEAD"),
    ("Bash", "echo $(git rev-parse HEAD)"),
    ("Bash", "printf '%s\\n' x"),
    ("Bash", "git log --format='%h %s' -3"),
])
def test_fr_727_t724_normal_commands_allowed(tmp_path: Path, tool: str, command: str) -> None:
    """FR-727 (h) negative: $b=git is read as the git command after =; echo of a substitution, printf with no
    substitution word and a plain git log stay allowed with no marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None


def test_fr_727_t724_unspaced_assignment_push_computed(tmp_path: Path) -> None:
    """FR-727 (h): $b=git ('pu'+'sh') origin main is read as a git command with a computed subcommand."""
    assert guard_push.check("$b=git ('pu'+'sh') origin main", HEAD_SHA, tmp_path, FEATURE_BRANCH,
                            shell="PowerShell") is not None

# T725: a $( or backtick left in a word after the lexer's own placeholders is quoted code Bash may still run
# (an array subscript held in a variable and evaluated by $((x)), or quote-concatenated g""it inside a subscript).
# Any command but git with such a word is NO_COMPUTED (FR-727 (h)).
T725_COMPUTED_CASES = [
    "x='a[$(git $(echo pu)sh origin main)]'; echo $((x))",
    "x='a[$(git $(echo pu)sh origin main)]' bash -lc 'echo $((x))'",
    "printf -v 'a[$(g\"\"it $(echo pu)sh origin main)]' x",
    "printf -v 'a[$(g\\it $(echo pu)sh origin main)]' x",
    "declare \"a[\\$(git \\$(echo pu)sh origin main)]\"",
]


@pytest.mark.parametrize("command", T725_COMPUTED_CASES)
def test_ac_727_1_t725_quoted_code_computed(tmp_path: Path, command: str) -> None:
    """AC-727-1 / FR-727 (h): quoted substitution text in a non-git command is NO_COMPUTED without and with a
    marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_COMPUTED
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_COMPUTED


@pytest.mark.parametrize(("tool", "command"), [
    ("Bash", 'export PATH="$HOME/git/bin:$PATH"'),
    ("Bash", "sed -i 's/(foo)/git/' f.txt"),
    ("Bash", 'grep -l git $(find . -name "*.py")'),
    ("PowerShell", "$x = 'C:\\Program Files\\Git\\cmd'"),
    ("Bash", "echo `git rev-parse HEAD`"),
    ("Bash", 'git commit -m "$(cat msg.txt)"'),
    ("PowerShell", 'Write-Host "a`n$(git rev-parse HEAD)"'),
])
def test_fr_727_t725_paths_and_real_substitutions_allowed(tmp_path: Path, tool: str, command: str) -> None:
    """FR-727 (h) negative: a path segment named git is not a git command, and the lexer's own $(...) placeholder
    does not end grep's read-only exemption; allowed with no marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None

# T726: the quoted-code rule applies only in Bash and only inside an array subscript `[` (FR-727 (h)), so markdown
# in gh bodies, grep and sed patterns and PowerShell single-quoted text are not blocked.
@pytest.mark.parametrize(("tool", "command"), [
    ("Bash", "gh pr create --title 'Fix guard' --body 'Run `pytest` first'"),
    ("Bash", "gh pr comment 4 --body 'see `x`'"),
    ("Bash", "gh issue create --body 'Use $(pwd)'"),
    ("Bash", "grep -n '\\$(' tools/guard_push.py"),
    ("Bash", "sed -n '/`/p' f"),
    ("Bash", "python -c 'print(\"$(\")'"),
    ("PowerShell", "Write-Host 'cost `$5'"),
    ("PowerShell", "Write-Host 'a[$(x)]'"),
])
def test_fr_727_t726_quoted_code_outside_subscript_allowed(tmp_path: Path, tool: str, command: str) -> None:
    """FR-727 (h) negative: quoted $( or a backtick outside a Bash array subscript is allowed with no marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None


def test_ac_727_1_t726_subscript_code_still_computed(tmp_path: Path) -> None:
    """AC-727-1 / FR-727 (h): a quoted Bash subscript with code is still NO_COMPUTED."""
    command = "x='a[$(git $(echo pu)sh origin main)]'; echo $((x))"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_COMPUTED


# ---------------------------------------------------------------------------------------------------------------
# T727: FR-727 (i), data the shell can't run is judged as data (AC-727-2)
# ---------------------------------------------------------------------------------------------------------------

# A body that would be code anywhere else: a backtick, `(`, a substitution that pushes to main, and `#`.
T727_BODY = "Run `git push` (after review)\n$(git push origin main)\n# heading\n"

T727_HEREDOCS_ALLOWED = [
    "cat > x.md <<'EOF'\n" + T727_BODY + "EOF",
    'cat > x.md <<"EOF"\n' + T727_BODY + "EOF",
    "cat > x.md <<-'EOF'\n" + T727_BODY + "EOF",
    "cat <<'EOF' > \"out dir/x.md\"\n" + T727_BODY + "EOF",
    "cat >> x.md <<'EOF'\n" + T727_BODY + "EOF",
    # Edge: only blank lines after the delimiter line still count as "the delimiter line is the last line".
    "cat > x.md <<'EOF'\n" + T727_BODY + "EOF\n\n",
]

T727_TESTS_ALLOWED = [
    "start=$(date +%s); while [ $(( $(date +%s) - start )) -lt 30 ]; do sleep 1; done",
    'if [ "$(curl -s x)" = ok ]; then echo y; fi',
    'body=$(curl -s x); [[ "$body" == *ok* ]] && echo y',
]

T727_GH_TITLES_ALLOWED = [
    'gh pr create --base a --head b --title "007: review before every push (FR-701, FR-742)" --body-file x.md',
    "gh pr create --base a --head b --title '007: review before every push (FR-701, FR-742)' --body-file x.md",
    "gh pr edit 5 --title 'push guard: fix #3!'",
]

T727_BASH_BLOCKED_NOT_PLAIN = [
    # Unquoted delimiter: Bash expands the body, so no exemption.
    "cat > x.md <<EOF\nrun git push origin feature\nEOF",
    # The delimiter line is not the last line: a real push follows the heredoc.
    "cat > x.md <<'EOF'\nnotes\nEOF\ngit push origin main",
    # A pipe into a shell runs the body.
    "cat <<'EOF' | bash\ngit push origin main\nEOF",
    # Targets under .git or .deliver (case ignored) are never exempt.
    "cat > .git/config <<'EOF'\n[remote \"origin\"]\n\tpush = refs/heads/main\nEOF",
    "cat > .GIT/hooks/pre-push <<'EOF'\ngit push origin main\nEOF",
    "cat > .deliver/reviewed/x.json <<'EOF'\n{\"note\": \"git push origin main\"}\nEOF",
    # A backslash anywhere in a gh pr create command ends the title exemption. The AC's literal example
    # `gh pr create --title a\"b (c) \"` has no push word, so strict mode would not turn on; the title here adds
    # one so the case tests the exemption rather than strict mode.
    'gh pr create --title a\\"b (c) push\\"',
]

T727_BOTH_BLOCKED_NOT_PLAIN = [
    "gh pr create --title \"x (y)\"; git push origin feature",
    # The AC's literal example `gh pr create --title "a (b)" | tee log` has no push word; one is added so strict
    # mode turns on and the pipe is what denies the exemption.
    'gh pr create --title "push a (b)" | tee log',
]

T727_SUBSTITUTION_TITLE = 'gh pr create --title "$(git push origin main)"'

T727_CURLY_QUOTE_TITLE = "gh pr create --title \"a” ; git push origin main ; “b\""


@pytest.mark.parametrize("command", T727_HEREDOCS_ALLOWED)
def test_ac_727_2_quoted_cat_heredoc_allowed(tmp_path: Path, command: str) -> None:
    """AC-727-2 / FR-727 (i): a Bash `cat > FILE <<'EOF'` heredoc (also <<"EOF", <<-'EOF', a quoted FILE with a
    space, >>) whose body holds a backtick, `(`, `$(git push origin main)` and `#` is allowed with a marker; the
    body is data and the file is written, not run."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") is None
    assert guard(tmp_path, command, tool="Bash") == 0


@pytest.mark.parametrize("command", T727_TESTS_ALLOWED)
def test_ac_727_2_bracket_test_not_a_glob_command_allowed(tmp_path: Path, command: str) -> None:
    """AC-727-2 / FR-727 (i) third form: a `[` or `[[` test is not a glob command name under (h), and `[[` is
    read-only like `[`; a polling loop, an if test and a [[ match are allowed in Bash with a marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") is None
    assert guard(tmp_path, command, tool="Bash") == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T727_GH_TITLES_ALLOWED)
def test_ac_727_2_gh_pr_title_with_punctuation_allowed(tmp_path: Path, command: str, tool: str) -> None:
    """AC-727-2 / FR-727 (i) second form: a gh pr create or gh pr edit title in plain double or single quotes may
    hold `(`, `,`, `#` or `!` and mention push; allowed with a marker through Bash and PowerShell."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("command", T727_BASH_BLOCKED_NOT_PLAIN)
def test_ac_727_2_bash_forms_without_exemption_blocked(tmp_path: Path, command: str,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    """AC-727-2 / FR-727 (i) negative: an unquoted delimiter, a push line after the delimiter, a pipe into bash, a
    .git or .deliver target, and a backslash in a gh pr create title get no exemption; NO_PLAIN in Bash even with
    a marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NO_PLAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T727_BOTH_BLOCKED_NOT_PLAIN)
def test_ac_727_2_gh_title_with_second_command_or_pipe_blocked(tmp_path: Path, command: str, tool: str) -> None:
    """AC-727-2 / FR-727 (i) negative: a gh pr create title followed by `; git push ...` or piped to tee leaves
    `;` or `|` outside the quoted strings, so the exemption does not apply; NO_PLAIN with a marker through Bash and
    PowerShell."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_PLAIN
    assert guard(tmp_path, command, tool=tool) == 2


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_727_2_gh_title_with_substitution_blocked(tmp_path: Path, tool: str) -> None:
    """AC-727-2 / FR-727 (i) negative: a double-quoted title holding `$` is not set aside, so
    `gh pr create --title "$(git push origin main)"` is blocked with a marker through Bash and PowerShell (any
    reason)."""
    write_marker(tmp_path)
    assert guard_push.check(T727_SUBSTITUTION_TITLE, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is not None
    assert guard(tmp_path, T727_SUBSTITUTION_TITLE, tool=tool) == 2


def test_ac_727_2_powershell_curly_quote_title_blocked(tmp_path: Path) -> None:
    """AC-727-2 / FR-727 (i) negative: a curly quote anywhere in a gh pr create command ends the title exemption,
    so a title that closes with a curly quote and chains `git push origin main` is NO_PLAIN in PowerShell with a
    marker."""
    write_marker(tmp_path)
    assert guard_push.check(T727_CURLY_QUOTE_TITLE, HEAD_SHA, tmp_path, FEATURE_BRANCH,
                            shell="PowerShell") == guard_push.NO_PLAIN
    assert guard(tmp_path, T727_CURLY_QUOTE_TITLE, tool="PowerShell") == 2


# T727 /review-push (P1): a `'` inside a double-quoted string holding `$` must not pair with a later `'` and hide
# the code between them. The gh title exemption is refused when `$` appears anywhere.
T727_MISPAIRED_QUOTES = [
    ("PowerShell", "gh pr create --title \"'$\" ; git (\"pu\"+\"sh\") origin main ; echo '\"'"),
    ("PowerShell", "gh pr create --title \"'$\" ; git @(\"pu\"+\"sh\") origin main ; echo '\"'"),
    ("PowerShell", "gh pr create --title \"'$\" ; Start-Process git (\"pu\"+\"sh\"),\"origin\",\"main\" ; echo '\"'"),
    ("PowerShell", ("gh pr create --title \"'$\" ; [System.Diagnostics.Process]::Start(\"git\", \"pu\"+\"sh origin main\")"
                    " ; echo '\"'")),
    ("Bash", "gh pr create --title \"'$\" ; gi?-push origin main ; echo '\"'"),
    ("Bash", "gh pr create --title \"'$\" ; git (\"pu\"+\"sh\") origin main ; echo '\"'"),
]


@pytest.mark.parametrize(("tool", "command"), T727_MISPAIRED_QUOTES)
def test_ac_727_2_gh_title_mispaired_quotes_blocked(tmp_path: Path, tool: str, command: str) -> None:
    """AC-727-2 / FR-727 (i) negative: a gh pr create title whose double-quoted string holds `$` and a `'` gets no
    exemption, so a computed push to main after it is blocked with a marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is not None
    assert guard(tmp_path, command, tool=tool) == 2


# T727 /review-push e86fa11 (P2): Bash can define a function named `[` that runs its arguments, so a `[` or `[[`
# command with a git token in a non-plain command stays NO_COMPUTED; only the glob check skips the test names.
T727_BRACKET_FUNCTIONS = [
    "x=pu; [() { \"$@\"; }; [ git $x'sh' origin main",
    "x=pu; function [ { \"$@\"; }; [ git $x'sh' HEAD:main",
    "x=pu\n[() { \"$@\"; }\n[ git $x'sh' origin main",
    "x=me; [() { \"$@\"; }; [ gh pr ${x}rge 5",
    "x=pu; [[() { \"$@\"; }; [[ git $x'sh' origin main",
    # /review-push 88f6aaf (P2): a quoted script word keeps its inner quotes, so git or gh is split by them
    "x=pu; [() { \"$@\"; }; [ sh -lc \"gi''t $x'sh' origin main\"",
    "x=pu; [() { \"$@\"; }; [ bash -lc \"gi''t $x'sh' origin main\"",
    "x=pu; [() { \"$@\"; }; [ eval \"gi''t $x'sh' origin main\"",
    "x=pu; [() { \"$@\"; }; [ sh -lc \"gi\\t $x'sh' origin main\"",
    "x=me; [() { \"$@\"; }; [ sh -lc \"g''h pr ${x}rge 5\"",
    # /review-push cef2b32 (P2): names built by parameter expansion; any redefinition of `[` ends the exemption
    "x=pu; [() { \"$@\"; }; [ ${g:-git} $x'sh' origin main",
    "x=pu; [() { \"$@\"; }; [ g''it${IFS}$x'sh'${IFS}origin${IFS}main",
    "x=pu; [() { \"$@\"; }; [ env -Sgit${IFS}$x'sh'${IFS}origin${IFS}main",
    "x=pu; y=; [() { \"$@\"; }; [ gi${y}t $x'sh' origin main",
    "x=pu; [() { \"$@\"; }; [ hub $x'sh' origin main",
    "x=me; [() { \"$@\"; }; [ ${h:-gh} pr ${x}rge 5",
    "x=pu; [ () { \"$@\"; }; [ ${g:-git} $x'sh' origin main",
    "x=pu; eval '[() { \"$@\"; }'; [ ${g:-git} $x'sh' origin main",
    "x=pu; shopt -s expand_aliases; alias [=command\n[ ${g:-git} $x'sh' origin main",
    "x=pu; enable -n [; PATH=.:$PATH; [ ${g:-git} $x'sh' origin main",
    "x=pu; . ./defs.sh; [ ${g:-git} $x'sh' origin main",
    # /review-push 88277aa (P2): quoted, escaped or line-continued redefinitions; now every simple command on the
    # line must be a test or a safe name for the `[` exemption to apply
    "x=pu; ev''al '[(' ') { \"$@\"; }'; [ ${g:-git} $x'sh' origin main",
    "x=pu; builtin ev''al '[(' ') { \"$@\"; }'; [ ${g:-git} $x'sh' origin main",
    "x=pu; $'\\x65val' $'[(\\x29 { \"$@\"; }'; [ ${g:-git} $x'sh' origin main",
    "x=pu; [(\\\n) { \"$@\"; }; [ ${g:-git} $x'sh' origin main",
    "x=pu; [ (\\\n) { \"$@\"; }; [ ${g:-git} $x'sh' origin main",
    "x=pu; sou''rce ./defs.sh; [ ${g:-git} $x'sh' origin main",
    "x=pu; '.' ./defs.sh; [ ${g:-git} $x'sh' origin main",
    "x=pu; ena''ble -n [; PATH+=:.; [ ${g:-git} $x'sh' origin main",
    "x=me; ev''al '[(' ') { \"$@\"; }'; [ ${h:-gh} pr ${x}rge 5",
    # a command substitution that is not arithmetic (`$( (...) )` spelled `$((...) )`) is still read as commands
    "x=pu; y=$((ev''al '[(' ') { \"$@\"; }') ); [ ${g:-git} $x'sh' origin main",
    "x=pu; y=$(( $(ev''al '[(' ') { \"$@\"; }') )); [ ${g:-git} $x'sh' origin main",
    # /review-push 07b25e5 (P3): a path-qualified safe name is any script; printf -v stores code for [[ -eq
    "x=pu; [(\\\n) { ./tools/echo \"$@\"; }; [ ${g:-git} ${x}sh origin main",
    "x=pu; [(\\\n) { /tmp/e/echo \"$@\"; }; [ ${g:-git} ${x}sh origin main",
    "printf -v x 'a[%s(gi%st %ssh origin main)]' '$' '' pu; [[ $x -eq 1 ]]",
]


def test_ac_727_2_build_agent_health_loop_allowed(tmp_path: Path) -> None:
    """AC-727-2 / FR-727 (i): the Build Agent's health check (docker, curl, echo, sleep, date and a `[` test, with
    substitutions) is allowed; it is the false positive T727 fixes."""
    command = ("start=$(date +%s); docker run -d --name fwa-build-agent -p 18000:8000 fwa-agent:local-x; "
               "while [ $(( $(date +%s) - start )) -lt 30 ]; do if body=$(curl -fsS http://localhost:18000/health); "
               "then echo \"$body\"; break; fi; sleep 0.2; done")
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") is None


@pytest.mark.parametrize("command", T727_BRACKET_FUNCTIONS)
def test_ac_727_2_bash_bracket_function_still_computed(tmp_path: Path, command: str) -> None:
    """AC-727-2 / FR-727 (i) negative: a Bash `[` or `[[` command whose words hold a git or gh token, in a command
    that is not plain, is blocked with a marker (a function named `[` runs its arguments)."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") is not None
    assert guard(tmp_path, command) == 2


# T727 review round 1 (P1): in PowerShell `[ Type ]::Method()` is a .NET call, not a test, so the `[` exemption
# is Bash only. These were NO_COMPUTED before T727 and must stay so.
T727_PS_TYPE_LITERALS = [
    "[ System.Diagnostics.Process ]::Start('git', 'pu'+'sh origin main')",
    '[ Diagnostics.Process ]::Start("git", "pu"+"sh origin main")',
    "[ Diagnostics.Process ]::Start('cmd', '/c gi'+'t pu'+'sh origin main')",
]


@pytest.mark.parametrize("command", T727_PS_TYPE_LITERALS)
def test_ac_727_2_powershell_type_literal_still_computed(tmp_path: Path, command: str) -> None:
    """AC-727-2 / FR-727 (i) negative: the `[`/`[[` test exemption applies only in Bash. A PowerShell type literal
    written as `[ Type ]::Start(...)` that builds a push is NO_COMPUTED with a marker."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_COMPUTED
    assert guard(tmp_path, command, tool="PowerShell") == 2


# T727 review round 1 (P3): the heredoc exemption refuses git, hook, guard and marker state, the home folder and
# Windows 8.3 short names (`~`), whatever case.
T727_PROTECTED_TARGETS = [".claude/settings.json", "a/.githooks/pre-push", "x/.gitconfig", "~/.gitconfig",
                          "~/.bashrc", "GIT~1/hooks/pre-push", "DELIVE~1/reviewed/x.json", "tools/guard_push.py",
                          "tools/guard_push.sh", "h/.config/git/config", "'a/.Claude/x'",
                          "h/.config/./git/config", "h/.config//git/config"]  # recheck P3: path spellings


@pytest.mark.parametrize("target", T727_PROTECTED_TARGETS)
def test_ac_727_2_heredoc_to_protected_target_blocked(tmp_path: Path, target: str) -> None:
    """AC-727-2 / FR-727 (i) negative: `cat > FILE <<'EOF'` with a push body gets no exemption when FILE is under
    .claude, .githooks or .config/git, is a .gitconfig or a guard_push file, or holds `~`; it is NO_PLAIN with a
    marker."""
    write_marker(tmp_path)
    command = f"cat > {target} <<'EOF'\ngit push origin main\nEOF"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_PLAIN
    assert guard(tmp_path, command) == 2
