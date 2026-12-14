"""Static checks of .claude/commands/deliver.md (spec 004-deliver-pipeline, FR-401, FR-403, FR-405, FR-406).

The coordinator is a prompt, not code, so these tests read the command file and check the order and wording
that the acceptance criteria require. Sections are the `## N. Title` headings of the file.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DELIVER_MD = ROOT / ".claude" / "commands" / "deliver.md"
HEADING = re.compile(r"^##\s+(\d+)\.\s+(.*)$", re.MULTILINE)


@cache
def text() -> str:
    assert DELIVER_MD.is_file(), f"{DELIVER_MD.relative_to(ROOT)} does not exist"
    return DELIVER_MD.read_text(encoding="utf-8")


def sections() -> list[tuple[int, str, str, int]]:
    """(step number, heading title, body, start offset) for each `## N.` section, in file order."""
    t = text()
    heads = list(HEADING.finditer(t))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(t)
        out.append((int(m.group(1)), m.group(2), t[m.end():end], m.start()))
    return out


def section_index(predicate_title: str) -> int:
    """Index of the first section whose heading contains the given words (case-insensitive)."""
    for i, (_, title, _, _) in enumerate(sections()):
        if predicate_title.lower() in title.lower():
            return i
    raise AssertionError(f"no `## N.` heading containing {predicate_title!r} in deliver.md")


def first_section_mentioning(name: str) -> int:
    """Index of the first section whose heading or body mentions `name` (case-insensitive)."""
    for i, (_, title, body, _) in enumerate(sections()):
        if name.lower() in (title + body).lower():
            return i
    raise AssertionError(f"deliver.md never mentions {name!r} in a numbered step")


# ---------------------------------------------------------------------------------------------------------------
# AC-401-1: clean tree checked before anything is written
# ---------------------------------------------------------------------------------------------------------------


def test_ac_401_1_steps_numbered_in_order() -> None:
    """AC-401-1 / AC-403-1 (structure): the `## N.` step headings are numbered in ascending order without repeats."""
    nums = [n for n, _, _, _ in sections()]
    assert nums, "deliver.md has no numbered step headings"
    assert nums == sorted(nums) and len(nums) == len(set(nums)), nums


def test_ac_401_1_porcelain_in_preconditions_section() -> None:
    """AC-401-1: `git status --porcelain` is one of the checks in the preconditions section."""
    _, _, body, _ = sections()[section_index("Preconditions")]
    assert "git status --porcelain" in body


def test_ac_401_1_preconditions_before_tests_first() -> None:
    """AC-401-1: the `git status --porcelain` precondition comes before the "Tests first" step heading."""
    t = text()
    porcelain = t.find("git status --porcelain")
    assert porcelain >= 0, "deliver.md never runs `git status --porcelain`"
    tests_first = sections()[section_index("Tests first")][3]
    assert porcelain < tests_first
    assert section_index("Preconditions") < section_index("Tests first")


def test_ac_401_1_preconditions_say_stop_before_writing() -> None:
    """AC-401-1 / FR-401: the preconditions section says to stop before writing anything."""
    _, title, body, _ = sections()[section_index("Preconditions")]
    block = (title + body).lower()
    assert "stop" in block
    assert "before writing" in block or "before any change" in block


# ---------------------------------------------------------------------------------------------------------------
# AC-403-1: test-writer, implement, code-reviewer, build-agent in that order
# ---------------------------------------------------------------------------------------------------------------


def test_ac_403_1_agent_order() -> None:
    """AC-403-1: test-writer, then the implement step, then code-reviewer, then build-agent, in that order."""
    order = [
        ("test-writer", first_section_mentioning("test-writer")),
        ("implement step", section_index("Implement")),
        ("code-reviewer", first_section_mentioning("code-reviewer")),
        ("build-agent", first_section_mentioning("build-agent")),
    ]
    idx = [i for _, i in order]
    assert idx == sorted(idx) and len(set(idx)) == len(idx), f"wrong order or shared step: {order}"


def test_ac_403_1_each_agent_in_its_own_step() -> None:
    """AC-403-1 edge: the test-writer step does not also mention code-reviewer or build-agent before them."""
    _, _, body, _ = sections()[first_section_mentioning("test-writer")]
    assert "code-reviewer" not in body.lower()
    assert "build-agent" not in body.lower()


# ---------------------------------------------------------------------------------------------------------------
# AC-406-1: never merge, approve, force-push or push to the base branch
# ---------------------------------------------------------------------------------------------------------------


def test_ac_406_1_forbids_merge_approve_force_push_base_push() -> None:
    """AC-406-1: one sentence with "never" forbids merge, approve, force-push and pushing to the base branch."""
    sentences = re.split(r"(?<=[.!?])\s+", text().replace("\n", " "))
    hits = [
        s for s in sentences
        if re.search(r"\bnever\b", s, re.IGNORECASE)
        and re.search(r"\bmerge\b", s, re.IGNORECASE)
        and re.search(r"\bapprove\b", s, re.IGNORECASE)
        and re.search(r"force-push", s, re.IGNORECASE)
        and re.search(r"push to the base branch|push to `?main`?", s, re.IGNORECASE)
    ]
    assert hits, "deliver.md must forbid merge, approve, force-push and pushing to the base branch in one rule"


def test_ac_406_1_no_forbidden_commands() -> None:
    """AC-406-1 (negative): deliver.md gives no merge, approve or force-push command to run."""
    t = text()
    assert not re.search(r"gh\s+pr\s+merge", t)
    assert not re.search(r"gh\s+pr\s+review\b[^\n]*--approve", t)
    assert not re.search(r"git\s+push\b[^\n]*(--force\b|--force-with-lease|\s-f\b)", t)


def test_ac_406_1_push_targets_feature_branch() -> None:
    """AC-406-1 edge: every `git push` in deliver.md pushes a branch placeholder, never `main` or the base."""
    pushes = re.findall(r"git push[^\n`]*", text())
    assert pushes, "deliver.md never pushes"
    for p in pushes:
        assert not re.search(r"\bmain\b|<base>", p), p


# ---------------------------------------------------------------------------------------------------------------
# FR-405: the existing PR is looked up by branch
# ---------------------------------------------------------------------------------------------------------------


def test_fr_405_pr_lookup_by_branch() -> None:
    """FR-405 (PR reuse): the PR lookup runs `gh pr view <branch> --repo ...`, with a branch placeholder before
    --repo, so the lookup finds this branch's PR and not whatever the current checkout resolves to."""
    lines = [ln for ln in text().splitlines() if "gh pr view" in ln]
    assert lines, "deliver.md has no `gh pr view` PR lookup"
    placeholder = r"(?:<[^>\s]+>|\$\{?\w+\}?|\{\w+\})"
    assert any(re.search(rf"gh pr view\s+{placeholder}\s+[^\n]*--repo", ln) for ln in lines), lines
