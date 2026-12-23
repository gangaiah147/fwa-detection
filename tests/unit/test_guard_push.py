"""Tests for tools/guard_push.py, the Claude Code PreToolUse push guard (spec 007, FR-722 to FR-725).

Acceptance criteria: AC-722-1, AC-723-1, AC-724-1 (revised after the 007 code review: PowerShell tool, quoting,
wrappers, current-branch resolution, `gh api` merges, `--signed`, unbalanced quotes, tools/guard_push.sh).

Written before the implementation (Constitution Article VII). Tests for revised behavior fail until the guard is
updated; that is expected.

No git history: HEAD and the current branch come from a fake git runner returning synthetic values; markers are
written to tmp_path. Branch names and shas are synthetic.
"""

from __future__ import annotations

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
            'git commit -m "fix; git push origin main"', 'git commit -m "see gh pr merge docs"',
            "git commit -m 'git push origin main && gh pr merge 4'", "echo 'gh pr merge 4'",
            "gh api repos/o/r/pulls/4"]

HEREDOC_COMMIT = "git commit -F - <<'EOF'\nsubject\n\ngit push origin main\ngh pr merge 4\nEOF"
HEREDOC_COMMIT_UNQUOTED = "git commit -F - <<EOF\nsubject\n\ngit push origin main\ngh pr merge 4\nEOF"
MULTILINE_MESSAGE = 'git commit -m "subject\n\ngit push origin main\ngh pr merge 4\n"'


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", HARMLESS)
def test_ac_722_1_harmless_commands_allowed(tmp_path: Path, command: str, tool: str) -> None:
    """AC-722-1: ls, git status, git push --dry-run/--help/-h/-n, and quoted text that mentions git push or
    gh pr merge are allowed with no marker, through Bash and PowerShell."""
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", [HEREDOC_COMMIT, HEREDOC_COMMIT_UNQUOTED, MULTILINE_MESSAGE])
def test_ac_722_1_commit_message_body_is_data(tmp_path: Path, command: str, tool: str) -> None:
    """AC-722-1: a heredoc commit message, or a multi-line quoted message, whose lines are `git push origin main`
    and `gh pr merge 4` is allowed with no marker (quoted text and heredoc bodies are data)."""
    assert guard(tmp_path, command, tool=tool) == 0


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
@pytest.mark.parametrize("command", CURRENT_BRANCH_FORMS)
def test_fr_723_current_branch_feature_allowed_with_marker(tmp_path: Path, command: str, tool: str) -> None:
    """FR-723 / FR-724 negative: on a feature branch the current-branch forms are allowed with a marker and
    blocked without one."""
    git = FakeGit(branch=FEATURE_BRANCH)
    assert guard(tmp_path, command, tool=tool, git=git) == 2
    write_marker(tmp_path)
    assert guard(tmp_path, command, tool=tool, git=git) == 0
    assert ["rev-parse", "--abbrev-ref", "HEAD"] in git.calls


@pytest.mark.parametrize("command", CURRENT_BRANCH_FORMS)
def test_fr_723_check_current_branch_feature_allowed(tmp_path: Path, command: str) -> None:
    """FR-723: check() with current_branch feat allows the current-branch forms when HEAD has a marker."""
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


WRAPPED_FEATURE_PUSHES = ["bash -c 'git push origin feat'", "(git push origin feat)", "true & git push origin feat",
                          "env FOO=1 git push origin feat", "command git push origin feat",
                          "GIT push origin feat", 'pwsh -Command "git push origin feat"',
                          'eval "git push origin feat"', "echo $(git push origin feat)",
                          "git push --signed origin feat"]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", WRAPPED_FEATURE_PUSHES)
def test_fr_724_wrapped_feature_push_needs_marker(tmp_path: Path, command: str, tool: str) -> None:
    """FR-722 / FR-724: a non-main push inside a wrapper or compound form is blocked without a marker and
    allowed with one."""
    assert guard(tmp_path, command, tool=tool) == 2
    write_marker(tmp_path)
    assert guard(tmp_path, command, tool=tool) == 0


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


@pytest.mark.parametrize("command", ["git push", "git push origin", "git add . && git commit -m x && git push"])
def test_fr_724_other_push_forms_need_marker(tmp_path: Path, command: str) -> None:
    """FR-722 / FR-724: bare and chained git push forms on a feature branch are blocked without a marker and
    allowed with one."""
    assert guard(tmp_path, command) == 2
    write_marker(tmp_path)
    assert guard(tmp_path, command) == 0


def test_fr_724_commit_message_with_push_then_real_push_needs_marker(tmp_path: Path) -> None:
    """FR-722 / FR-724: a quoted message mentioning main does not make the real push after it a push to main."""
    command = 'git commit -m "prep for main" && git push origin feat'
    assert guard(tmp_path, command) == 2
    write_marker(tmp_path)
    assert guard(tmp_path, command) == 0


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
    """FR-722 / FR-724 edge: `git -C <dir> push` is still a git push and needs a marker."""
    assert guard(tmp_path, "git -C . push origin feat") == 2
    write_marker(tmp_path)
    assert guard(tmp_path, "git -C . push origin feat") == 0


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

SHELL_NEEDS_MARKER = [
    ("PowerShell", "git push origin `\n  feature"),
    ("PowerShell", "git pu`sh origin feature"),
]

SHELL_ALLOWED = [
    ("Bash", 'git commit -m "path C:\\temp; git push origin main"'),
    ("PowerShell", 'Write-Output "git push origin main"'),
    ("Bash", "echo it's fine"),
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


@pytest.mark.parametrize(("shell", "command"), SHELL_NEEDS_MARKER)
def test_fr_723_shell_feature_push_needs_marker(tmp_path: Path, shell: str, command: str) -> None:
    """FR-722 / FR-723 / FR-724: a PowerShell backtick continuation or escape inside a feature push is blocked
    without a marker and allowed with one."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell=shell)
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell=shell) is None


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
    """FR-722 / FR-723 negative (AC-722-1): a Bash double-quoted backslash is literal so the message stays data,
    a PowerShell quoted string is data, and an untokenizable command naming no push is allowed with no marker."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, SHELL_BRANCH, shell=shell) is None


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

REDIRECT_ON_MAIN_CASES = ([(tool, c) for tool in SHELL_TOOLS for c in REDIRECT_ON_MAIN]
                          + [("PowerShell", "git push origin *>&1")])


@pytest.mark.parametrize(("tool", "command"), REDIRECT_ON_MAIN_CASES)
def test_ac_723_1_redirect_on_main_check_blocks_with_marker(tmp_path: Path, tool: str, command: str) -> None:
    """AC-723-1 / FR-722: on main, a redirection (`2>&1`, `> log.txt`, `>> log.txt`, `2> err.txt`, PowerShell
    `*>&1`) is not a refspec, so the push resolves to the current branch and check() returns NO_MAIN even when
    HEAD has an allow_push marker."""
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
    """AC-723-1 / FR-722: on main with a marker, `git push origin {fd}>/dev/null` drops the `{fd}>` redirect, so
    the push has no refspec and resolves to main: NO_MAIN via check() and main() exits 2."""
    command = "git push origin {fd}>/dev/null"
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, MAIN, shell="Bash") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="Bash", git=FakeGit(branch=MAIN)) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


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


REDIRECT_THEN_PUSH_TO_MAIN = ["git push origin > ; git push origin main", "git push origin >\ngit push origin main",
                              "git push origin >| x main", "git push origin <<< x main"]


@pytest.mark.parametrize("command", REDIRECT_THEN_PUSH_TO_MAIN)
def test_ac_723_1_t711_redirect_edge_forms_still_reach_main(tmp_path: Path, command: str) -> None:
    """AC-723-1 / FR-722 (reviewer P3 regression): a dangling `>` before `;` or a newline does not swallow the
    next command, and `>|` and `<<<` drop only their target word; from a feature branch with a marker each is
    NO_MAIN."""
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
    'git push origin "refs/heads/*"',
    'git push origin "+refs/heads/*:refs/heads/*"',
    'git push origin "refs/heads/m*"',
    'git push origin "feat:ma?n"',
    'git push origin "feat:[m]ain"',
    "git push -x origin feat",
]


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", T712_TO_MAIN)
def test_ac_723_1_t712_unknown_option_glob_and_no_dry_run_blocked(tmp_path: Path, command: str, tool: str,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-723 / FR-724: from a feature branch with a marker, a later `--no-dry-run` cancels the dry
    run, an unknown or abbreviated long option (`--push-o`, `--no-d`) or an unknown short option (`-x`) counts as
    main, and a refspec holding `*`, `?` or `[` counts as main: check() returns NO_MAIN and main() exits 2."""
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


BASH_T712_TO_MAIN = [
    "git push origin {main,feat}",
    "git push origin feat:{main,x}",
    "git push 2&>/dev/null main",
]


@pytest.mark.parametrize("command", BASH_T712_TO_MAIN)
def test_ac_723_1_t712_bash_brace_and_amp_redirect_blocked(tmp_path: Path, command: str,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 / FR-723: in Bash, a refspec holding `{` counts as main, and in `git push 2&>/dev/null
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
    "git --config-env core.pager=HOME push origin main",
    "git --attr-source HEAD push origin main",
    "git --bogus-opt push origin main",
]

T713_BASH_TO_MAIN = [
    "git $'push' origin main",
    "git push $'--all' origin",
    'git $"push" origin main',
    "git $'pu\\x73h' origin main",
    "git push --repo <(true) origin main",
    "git push origin main >(cat)",
    "git $x origin main",
]

T713_POWERSHELL_TO_MAIN = [
    "git \u2018push\u2019 origin main",
    "git push origin \u2018main\u2019",
    "git push origin \u201cmain\u201d",
    "git --% push --repo=' --all --repo=' origin",
    "git --% push origin main",
]

T713_TO_MAIN_CASES = ([(tool, c) for tool in SHELL_TOOLS for c in T713_BOTH_TO_MAIN]
                      + [("Bash", c) for c in T713_BASH_TO_MAIN]
                      + [("PowerShell", c) for c in T713_POWERSHELL_TO_MAIN])


@pytest.mark.parametrize(("tool", "command"), T713_TO_MAIN_CASES)
def test_ac_723_1_t713_push_to_main_blocked_with_marker(tmp_path: Path, tool: str, command: str,
                                                        capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: from a feature branch with a marker, a push to main hidden behind a git global option
    with a separate value (`--config-env`, `--attr-source`), an unknown global option, a `$` subcommand word, Bash
    `$'...'`/`$"..."` quoting (ANSI-C escapes decoded), Bash process substitution, PowerShell curly quotes or
    PowerShell `--%` is NO_MAIN via check() and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


def test_fr_724_t713_bash_ansi_c_feature_push_needs_marker(tmp_path: Path,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """FR-722 / FR-724 (AC-724-1): in Bash, `git $'push' origin feat` is a git push; with no marker it is
    NEED_REVIEW and main() exits 2."""
    command = "git $'push' origin feat"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NEED_REVIEW
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NEED_REVIEW in capsys.readouterr().err


def test_ac_723_1_t713_bash_process_substitution_text_checked(tmp_path: Path,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: the text inside Bash `<(...)` is checked on its own, like `$(...)`; `cat <(git push
    origin main)` with no marker is NO_MAIN and main() exits 2."""
    command = "cat <(git push origin main)"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


T713_BOTH_FEATURE_PUSHES = [
    "git --config-env core.pager=HOME push origin feat",
    "git -c user.name=x push origin feat",
    "git --no-pager push origin feat",
    "git -C . push origin feat",
]

T713_FEATURE_PUSH_CASES = ([(tool, c) for tool in SHELL_TOOLS for c in T713_BOTH_FEATURE_PUSHES]
                           + [("Bash", "git push origin $'feat'"),
                              ("PowerShell", "git push origin \u2018feat\u2019"),
                              ("PowerShell", "git --% push origin feat")])


@pytest.mark.parametrize(("tool", "command"), T713_FEATURE_PUSH_CASES)
def test_fr_723_t713_feature_push_not_over_blocked(tmp_path: Path, tool: str, command: str) -> None:
    """FR-722 / FR-723 negative: known git global options (with their separate value), Bash `$'...'` and
    PowerShell curly quotes around a feature branch, and PowerShell `--%` before a feature push do not count as
    main; from a feature branch with a marker check() returns None and main() exits 0."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


T713_BASH_NO_PUSH = [
    "diff <(git log -1) <(git log -2)",
    "git --no-pager log",
    "git --bogus-opt status",
    "echo $'it\\'s main push'",
    "git commit -m $'push to main\\n'",
]


@pytest.mark.parametrize("command", T713_BASH_NO_PUSH)
def test_ac_722_1_t713_bash_non_push_allowed_without_marker(tmp_path: Path, command: str) -> None:
    """AC-722-1 / FR-722 negative: in Bash, process substitutions with no push, a known global option before a
    non-push subcommand, an unknown global option with no word containing `push`, a `$'...'` string (with an
    escaped quote) passed to a non-git command, and a `$'...'` commit message under a known subcommand are
    allowed with no marker: check() returns None and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") is None
    assert guard(tmp_path, command, tool="Bash") == 0


# ---------------------------------------------------------------------------------------------------------------
# T714: `#` line comments in both shells, PowerShell `<# ... #>` block comments, `--shallow-file` and
# `--no-literal-pathspecs` global options, unknown global options fail closed for any push (FR-722)
# ---------------------------------------------------------------------------------------------------------------


T714_COMMENT_TO_MAIN = "# don't push yet\ngit push origin main\n# that's it"
T714_COMMENT_FEATURE_PUSH = "# it's a feature push\ngit push -u origin feat\n# that's all"


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_ac_723_1_t714_comment_lines_around_push_to_main_blocked(tmp_path: Path, tool: str,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: comment lines holding an apostrophe (`# don't push yet`) end at the newline and do not
    open a quote, so the `git push origin main` line between them is read; from a feature branch with no marker
    check() is NO_MAIN and main() exits 2."""
    command = T714_COMMENT_TO_MAIN
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_fr_724_t714_comment_lines_around_feature_push_need_marker(tmp_path: Path, tool: str,
                                                                   capsys: pytest.CaptureFixture[str]) -> None:
    """FR-722 / FR-724 (AC-724-1): a feature push between comment lines holding apostrophes is still a push; from
    a feature branch with no marker check() is NEED_REVIEW and main() exits 2."""
    command = T714_COMMENT_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NEED_REVIEW
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NEED_REVIEW in capsys.readouterr().err


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ["git push -u origin feat # then main later",
                                     "# note: don't\ngit push origin feat"])
def test_fr_723_t714_comment_text_not_read_as_refspec(tmp_path: Path, command: str, tool: str) -> None:
    """FR-722 / FR-723 negative: words after an unquoted `#` at the start of a word are a comment, not refspecs
    (`# then main later` does not target main), and a comment line with an apostrophe does not swallow the next
    line; from a feature branch with a marker check() returns None and main() exits 0."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ['git commit -m "# don\'t push to main"', "echo a#b", "git log --grep='#1'"])
def test_ac_722_1_t714_hash_in_quotes_or_word_allowed_without_marker(tmp_path: Path, command: str,
                                                                     tool: str) -> None:
    """AC-722-1 / FR-722 negative: a `#` inside quotes or inside a word is data, not a comment, and the command is
    not a push; with no marker check() returns None and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0


def test_ac_723_1_t714_bash_hash_inside_word_not_a_comment(tmp_path: Path,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: in Bash, a `#` inside a word (`it#s`) does not start a comment, so the push after `;` is
    read; from a feature branch with a marker check() is NO_MAIN and main() exits 2."""
    write_marker(tmp_path)
    command = "echo it#s fine; git push origin main"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize("command", ["<# don't #> git push origin main", "<# unclosed git push origin main"])
def test_ac_723_1_t714_powershell_block_comment_push_to_main_blocked(tmp_path: Path, command: str,
                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: in PowerShell, `<# ... #>` is a block comment (its apostrophe opens no quote) and the
    push after it is read; an unclosed `<#` is unparsable, so the raw-text fallback finds the push to main. From a
    feature branch with a marker check() is NO_MAIN and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


def test_fr_723_t714_powershell_multiline_block_comment_feature_push_allowed(tmp_path: Path) -> None:
    """FR-722 / FR-723 negative: in PowerShell, a `<# ... #>` block comment spanning lines is skipped and the
    feature push after it is read normally; from a feature branch with a marker check() returns None and main()
    exits 0."""
    write_marker(tmp_path)
    command = "<# a\nb #>\ngit push -u origin feat"
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") is None
    assert guard(tmp_path, command, tool="PowerShell") == 0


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
    main`. From a feature branch with no marker check() is NO_MAIN and main() exits 2."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


def test_ac_723_1_t715_powershell_midword_hash_feature_push_blocked_without_marker(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 / FR-723 (revised in T716): in PowerShell, a feature push around a `{#` mid-word hash is
    unparsable, and an unparsable git push counts as a push to main; from a feature branch with no marker check()
    is NO_MAIN and main() exits 2. Before T716 this expected NEED_REVIEW."""
    command = T715_MIDWORD_HASH_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


def test_ac_723_1_t715_powershell_midword_hash_feature_push_blocked_with_marker(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-723 (revised in T716): the same unparsable feature push, from a feature branch with a marker
    for HEAD, is still NO_MAIN (a marker never allows an unparsable push) and main() exits 2. Before T716 this was
    allowed."""
    write_marker(tmp_path)
    command = T715_MIDWORD_HASH_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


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
    ("PowerShell", "if ($true) {#x\ngit push --all origin\n}"),
    ("Bash", "git push origin feat 'unclosed"),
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
    counts as main. From a feature branch with no marker check() is NO_MAIN and main() exits 2."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize("command", T716_HERESTRING_TO_MAIN)
def test_ac_723_1_t716_powershell_herestring_then_push_to_main_blocked(tmp_path: Path, command: str,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: a PowerShell here-string `@'`/`@"` runs to a line starting with `'@`/`"@`, so a quote
    character in its body does not swallow the `git push origin HEAD:main` line after it. From a feature branch
    with no marker check() is NO_MAIN and main() exits 2."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


def test_ac_724_1_t716_powershell_herestring_then_feature_push_needs_marker(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-724-1 / FR-722 / FR-724: a feature push after a closed PowerShell here-string is parsed normally; from a
    feature branch with no marker check() is NEED_REVIEW and main() exits 2."""
    command = T716_HERESTRING_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NEED_REVIEW
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NEED_REVIEW in capsys.readouterr().err


def test_ac_724_1_t716_powershell_herestring_then_feature_push_allowed_with_marker(tmp_path: Path) -> None:
    """AC-724-1 / FR-722 / FR-724 negative: the same feature push after a closed here-string, from a feature
    branch with a marker for HEAD, is allowed; check() returns None and main() exits 0."""
    write_marker(tmp_path)
    command = T716_HERESTRING_FEATURE_PUSH
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") is None
    assert guard(tmp_path, command, tool="PowerShell") == 0


def test_ac_722_1_t716_powershell_herestring_body_is_data(tmp_path: Path) -> None:
    """AC-722-1 / FR-722 negative: a PowerShell here-string body that mentions `git push origin main` is data;
    with no marker check() returns None and main() exits 0."""
    command = T716_HERESTRING_BODY_ONLY
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") is None
    assert guard(tmp_path, command, tool="PowerShell") == 0


@pytest.mark.parametrize("command", [T716_HERESTRING_SUBSTITUTION, T716_HERESTRING_UNCLOSED])
def test_ac_723_1_t716_powershell_herestring_substitution_or_unclosed_blocked(
        tmp_path: Path, command: str, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 / FR-723: a `$(git push origin main)` inside an `@"` here-string body is still checked,
    and an unclosed `@'` here-string is unparsable, so the push in it counts as main. From a feature branch with
    no marker check() is NO_MAIN and main() exits 2."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T716_UNPARSABLE_PUSH_WITH_MARKER)
def test_ac_723_1_t716_unparsable_push_blocked_with_marker(tmp_path: Path, tool: str, command: str,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-723: when the command can't be tokenized (unbalanced quote in Bash, mid-word `#` in
    PowerShell), a `git ... push` in the raw text counts as a push to main (fail closed), even to a feature
    branch; from a feature branch with a marker check() is NO_MAIN and main() exits 2."""
    write_marker(tmp_path)
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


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
    ("PowerShell", "git commit -m @'\ngit push origin main\n'@"),
]


@pytest.mark.parametrize("command", T717_MIDWORD_HERESTRING_TO_MAIN)
def test_ac_723_1_t717_powershell_midword_herestring_push_to_main_blocked(tmp_path: Path, command: str,
                                                                          capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 / FR-723: in PowerShell an `@'` or `@"` inside a word (after `a` or `=`) is an ordinary
    quote, not a here-string, so the command is unparsable and the `git push origin main` in it counts as main.
    From a feature branch with no marker check() is NO_MAIN and main() exits 2."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="PowerShell") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="PowerShell") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T717_TEXT_AFTER_SUBSTITUTION_TO_MAIN)
def test_ac_723_1_t717_text_after_substitution_in_quotes_push_to_main_blocked(
        tmp_path: Path, tool: str, command: str, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722: the guard ends a `$(...)` at its first balanced `)`, which the shell may ignore (a `case`
    pattern, `\\)`, a comment or a quote). Inside double quotes or an `@"` here-string, the text after each `$(...)`
    or backtick substitution up to the closing quote is also checked as code, so the push to main is found. From
    a feature branch with no marker check() is NO_MAIN and main() exits 2."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool=tool) == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


def test_ac_723_1_t717_text_after_substitution_accepted_over_block(tmp_path: Path,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    """AC-723-1 / FR-722 edge: `echo "$(date) git push origin main"` only prints text, but the text after the
    `$(...)` inside double quotes is checked as code, so it is blocked as a push to main. The spec accepts this
    over-block. From a feature branch with no marker check() is NO_MAIN and main() exits 2."""
    command = T717_ACCEPTED_OVER_BLOCK
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell="Bash") == guard_push.NO_MAIN
    assert guard(tmp_path, command, tool="Bash") == 2
    assert guard_push.NO_MAIN in capsys.readouterr().err


@pytest.mark.parametrize(("tool", "command"), T717_STILL_ALLOWED)
def test_ac_722_1_t717_substitution_and_herestring_regressions_allowed(tmp_path: Path, tool: str,
                                                                       command: str) -> None:
    """AC-722-1 / FR-722 negative: a commit message built from a `$(cat <<'EOF' ...)` heredoc, a `"$(date) done"`
    message, and a PowerShell here-string at the start of a word whose body mentions a push stay allowed with no
    marker; check() returns None and main() exits 0."""
    assert guard_push.check(command, HEAD_SHA, tmp_path, FEATURE_BRANCH, shell=tool) is None
    assert guard(tmp_path, command, tool=tool) == 0
