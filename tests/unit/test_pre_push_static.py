"""Static checks for the committed hook, settings and docs of spec 007-pre-push-review.

Acceptance criteria: AC-715-1, AC-726-1, AC-731-1 (plus FR-725, FR-726, FR-741 and FR-742 file checks).

Written before the files exist (Constitution Article VII); until tasks T704 to T706 add them these tests fail.
They only read files; nothing is executed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
PRE_PUSH_SHIM = ROOT / ".githooks" / "pre-push"
INSTALL_HOOKS = ROOT / "tools" / "install_hooks.sh"
GUARD_SH = ROOT / "tools" / "guard_push.sh"
SETTINGS = ROOT / ".claude" / "settings.json"
COPILOT = ROOT / ".github" / "copilot-instructions.md"
REVIEW_PUSH_CMD = ROOT / ".claude" / "commands" / "review-push.md"
DELIVER_CMD = ROOT / ".claude" / "commands" / "deliver.md"
CLAUDE_MEM_DOC = ROOT / "docs" / "dev" / "claude-mem.md"
SKILLS_DIR = ROOT / ".claude" / "skills"
GITIGNORE = ROOT / ".gitignore"


def read(path: Path) -> str:
    assert path.is_file(), f"{path.relative_to(ROOT)} is missing"
    return path.read_text(encoding="utf-8")


def settings() -> dict[str, Any]:
    return json.loads(read(SETTINGS))


# ---------------------------------------------------------------------------------------------------------------
# Git hook (AC-715-1)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_715_1_pre_push_shim_calls_pre_push_py() -> None:
    """AC-715-1: .githooks/pre-push calls tools/pre_push.py."""
    assert "tools/pre_push.py" in read(PRE_PUSH_SHIM)


@pytest.mark.parametrize("interpreter", [".venv/Scripts/python.exe", ".venv/bin/python", "python3"])
def test_ac_715_1_pre_push_shim_tries_each_interpreter(interpreter: str) -> None:
    """AC-715-1: .githooks/pre-push tries .venv/Scripts/python.exe, .venv/bin/python, python3 and python."""
    assert interpreter in read(PRE_PUSH_SHIM)


def test_ac_715_1_pre_push_shim_tries_plain_python() -> None:
    """AC-715-1: plain `python` is also a candidate (a word on its own, not only inside python3 or a .venv path)."""
    assert re.search(r"(?<![\w/.])python(?![\w.])", read(PRE_PUSH_SHIM))


def test_fr_715_pre_push_shim_probes_interpreter() -> None:
    """FR-715: a candidate must run `-c ''` (skips the Windows Store stub)."""
    assert "-c" in read(PRE_PUSH_SHIM)


def test_fr_715_pre_push_shim_names_no_verify() -> None:
    """FR-715: with no working interpreter the shim stops the push with a message naming --no-verify."""
    assert "--no-verify" in read(PRE_PUSH_SHIM)


def test_fr_715_pre_push_shim_is_a_script_passing_arguments() -> None:
    """FR-715: the shim is a shell script that passes git's arguments through."""
    text = read(PRE_PUSH_SHIM)
    assert text.startswith("#!")
    assert '"$@"' in text


def test_ac_715_1_install_hooks_sets_hooks_path() -> None:
    """AC-715-1: tools/install_hooks.sh sets core.hooksPath to .githooks."""
    text = read(INSTALL_HOOKS)
    assert "core.hooksPath" in text
    assert ".githooks" in text
    assert "git config" in text


@pytest.mark.parametrize("term", ["guard_push.py", "python3", ".venv"])
def test_fr_725_guard_sh_picks_interpreter_and_runs_guard(term: str) -> None:
    """FR-725: tools/guard_push.sh runs guard_push.py with an interpreter picked as in FR-715."""
    assert term in read(GUARD_SH)


def test_fr_725_guard_sh_is_a_script() -> None:
    """FR-725: tools/guard_push.sh is a shell script."""
    assert read(GUARD_SH).startswith("#!")


def test_fr_713_markers_are_git_ignored() -> None:
    """FR-713 / plan: the .deliver/ marker folder is git-ignored."""
    assert ".deliver/" in read(GITIGNORE).splitlines()


# ---------------------------------------------------------------------------------------------------------------
# Claude Code settings (AC-726-1, FR-741)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_726_1_settings_is_valid_json_object() -> None:
    """AC-726-1: .claude/settings.json is valid JSON with an object at the top."""
    assert isinstance(settings(), dict)


def guard_entries() -> list[dict[str, Any]]:
    entries = settings()["hooks"]["PreToolUse"]
    assert isinstance(entries, list)
    return [e for e in entries if isinstance(e, dict)
            and any("guard_push.sh" in h.get("command", "") for h in e.get("hooks", []) if isinstance(h, dict))]


def test_ac_726_1_pre_tool_use_runs_guard_sh() -> None:
    """AC-726-1 / FR-726: a PreToolUse entry runs tools/guard_push.sh."""
    assert guard_entries(), settings()["hooks"]["PreToolUse"]


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_ac_726_1_guard_matcher_covers_tool(tool: str) -> None:
    """AC-726-1: the matcher of the guard_push.sh entry covers both Bash and PowerShell."""
    matchers = [str(e.get("matcher", "")) for e in guard_entries()]
    assert any(tool in [m.strip() for m in matcher.split("|")] for matcher in matchers), matchers


def test_fr_726_guard_hook_does_not_call_bare_python() -> None:
    """FR-725 / FR-726 negative: the hook command goes through guard_push.sh, not `python guard_push.py`."""
    for entry in guard_entries():
        for hook in entry.get("hooks", []):
            assert not re.match(r"\s*python3?\s", hook.get("command", "")), hook


def test_ac_726_1_claude_mem_marketplace_listed() -> None:
    """AC-726-1 / FR-741: marketplace thedotmack points at GitHub thedotmack/claude-mem."""
    source = settings()["extraKnownMarketplaces"]["thedotmack"]["source"]
    assert source == {"source": "github", "repo": "thedotmack/claude-mem"}


def test_ac_726_1_claude_mem_plugin_not_enabled() -> None:
    """AC-726-1 / FR-741: the committed settings do not enable claude-mem@thedotmack (absent or false)."""
    plugins = settings().get("enabledPlugins", {})
    assert isinstance(plugins, dict)
    assert plugins.get("claude-mem@thedotmack", False) is False


def test_fr_741_no_claude_mem_files_in_skills() -> None:
    """FR-741: no claude-mem files are copied into .claude/skills/."""
    hits = [p for p in SKILLS_DIR.rglob("*") if "claude-mem" in p.name.lower() or "claude_mem" in p.name.lower()]
    assert hits == []


# ---------------------------------------------------------------------------------------------------------------
# Slash commands (FR-726)
# ---------------------------------------------------------------------------------------------------------------


def test_fr_726_review_push_command_runs_reviewer_and_marks() -> None:
    """FR-726: /review-push runs the code-reviewer agent and calls mark_reviewed.py."""
    text = read(REVIEW_PUSH_CMD)
    assert "code-reviewer" in text
    assert "mark_reviewed.py" in text


def test_fr_726_deliver_command_marks_with_allow_blocked() -> None:
    """FR-726: /deliver calls mark_reviewed.py --allow-blocked."""
    text = read(DELIVER_CMD)
    assert "mark_reviewed.py" in text
    assert "--allow-blocked" in text


# ---------------------------------------------------------------------------------------------------------------
# Copilot instructions (AC-731-1)
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("pattern", [r"synthetic", r"\bden(y|ies|ied)\b", r"\bhold", r"\bapprov", r"\bLLM\b",
                                     r"rule_id", r"config_version", r"fraud_label"])
def test_ac_731_1_copilot_instructions_name_hard_rules(pattern: str) -> None:
    """AC-731-1: .github/copilot-instructions.md names each CLAUDE.md hard rule (deny/hold/approve in any form)."""
    assert re.search(pattern, read(COPILOT), re.IGNORECASE), pattern


@pytest.mark.parametrize("severity", ["P0", "P1", "P2", "P3"])
def test_ac_731_1_copilot_instructions_name_severities(severity: str) -> None:
    """AC-731-1: .github/copilot-instructions.md names P0 to P3."""
    assert severity in read(COPILOT)


# ---------------------------------------------------------------------------------------------------------------
# claude-mem doc (FR-742)
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("term", ["install", "telemetry", "<private>", "PHI", "settings.local.json"])
def test_fr_742_claude_mem_doc_covers_topics(term: str) -> None:
    """FR-741 / FR-742: docs/dev/claude-mem.md covers install, telemetry, <private> tags, the PHI warning and
    enabling the plugin in your own settings.local.json."""
    assert term.lower() in read(CLAUDE_MEM_DOC).lower()
