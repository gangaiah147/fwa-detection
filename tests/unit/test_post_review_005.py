"""Tests for the spec 005 changes to tools/post_review.py (FR-507, FR-508; AC-507-1, AC-508-1, AC-508-2).

Written before the implementation (Constitution Article VII). Until task T504 lands, these fail with TypeError
(build=None, heading/footer keywords) or AttributeError (GitHub.add_label / remove_label). The 004 behavior stays
covered by tests/unit/test_post_review.py, which must keep passing unchanged.

All inputs are synthetic: a placeholder repo, file paths under src/fwa_agent/ and made-up finding text.
No GitHub call is made: the GitHub class gets an injected recording runner. Blocking severities come from a config
file read with load_config (FR-428), never from constants in the test.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import post_review as pr_mod
import pytest

ROOT = Path(__file__).resolve().parents[2]
REAL_CONFIG_PATH = ROOT / ".claude" / "deliver.json"

REPO = "example-org/example-repo"
PR = 7
RULE_FILE = "src/fwa_agent/rules/r1_duplicates.py"

# New-side lines: 10 ctx, 11 add, 12 add, 13 ctx, 14 ctx.
RULE_PATCH = (
    "@@ -10,4 +10,5 @@ class DuplicateRule:\n"
    "     def apply(self, claims):\n"
    "-        seen = set()\n"
    "+        seen: set[str] = set()\n"
    "+        window = self.config[\"window_days\"]\n"
    "         for claim in claims:\n"
    "             key = claim.key()"
)

with open(REAL_CONFIG_PATH, encoding="utf-8") as _f:
    CI_MODEL = str(json.load(_f)["ci_review"]["model"])
CI_HEADING = f"CI AI review ({CI_MODEL})"
CI_FOOTER = f"CI Review Agent ({CI_MODEL}, github-code-review skill)"


# ---------------------------------------------------------------------------------------------------------------
# Builders and fakes
# ---------------------------------------------------------------------------------------------------------------


def write_config(tmp_path: Path, **overrides: Any) -> Path:
    """The real deliver.json with canonical_repo pointed at the placeholder repo."""
    with open(REAL_CONFIG_PATH, encoding="utf-8") as f:
        data: dict[str, Any] = json.load(f)
    data["canonical_repo"] = REPO
    data.update(overrides)
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def cfg(tmp_path: Path) -> Any:
    return pr_mod.load_config(write_config(tmp_path))


def blocking(config: Any) -> list[str]:
    return [s for s in pr_mod.SEVERITIES if s in config.block_on]


def non_blocking(config: Any) -> list[str]:
    return [s for s in pr_mod.SEVERITIES if s not in config.block_on]


def make_finding(severity: str, title: str, line: int | None = 12, file: str = RULE_FILE) -> Any:
    return pr_mod.Finding(severity=severity, title=title, file=file, line=line,
                          what="Synthetic description.", defect_lines=("synthetic line",), fix="Synthetic fix.")


def passing_build() -> Any:
    return pr_mod.BuildReport(overall="PASS", sha="0" * 40,
                              gates=(pr_mod.Gate(gate="lint", result="PASS", evidence="synthetic"),))


GhPredicate = Callable[[list[str]], bool]


def is_view(a: list[str]) -> bool:
    return a[1:3] == ["pr", "view"]


def is_label_create(a: list[str]) -> bool:
    return a[1:3] == ["label", "create"]


def is_add_label(a: list[str]) -> bool:
    return a[1:3] == ["pr", "edit"] and "--add-label" in a


def is_remove_label(a: list[str]) -> bool:
    return a[1:3] == ["pr", "edit"] and "--remove-label" in a


def is_pr_ready(a: list[str]) -> bool:
    return a[1:3] == ["pr", "ready"]


def is_add_reviewer(a: list[str]) -> bool:
    return "--add-reviewer" in a


class RecordingRunner:
    """Injected runner: records args, answers `gh pr view` with the given draft state and labels."""

    def __init__(self, *, labels: tuple[str, ...] = (), is_draft: bool = False) -> None:
        self.labels = labels
        self.is_draft = is_draft
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str], stdin: str | None = None) -> str:
        self.calls.append(list(args))
        if is_view(args):
            return json.dumps({"isDraft": self.is_draft, "labels": [{"name": n} for n in self.labels]})
        return ""

    def index(self, pred: GhPredicate) -> int:
        idx = [i for i, a in enumerate(self.calls) if pred(a)]
        assert idx, f"no matching gh call in {self.calls}"
        return idx[0]

    def count(self, pred: GhPredicate) -> int:
        return sum(1 for a in self.calls if pred(a))


def body_finding_titles(body: str, findings: list[Any]) -> set[str]:
    return {f.title for f in findings if f"] {f.title}**" in body}


# ---------------------------------------------------------------------------------------------------------------
# FR-508: is_blocked with no build report
# ---------------------------------------------------------------------------------------------------------------


def test_fr_508_is_blocked_none_build_blocking_severity(cfg: Any) -> None:
    """AC-508-1 / FR-508 (positive): with build None, a finding whose severity is in block_on blocks."""
    for sev in blocking(cfg):
        assert pr_mod.is_blocked([make_finding(sev, "T")], None, cfg) is True


def test_fr_508_is_blocked_none_build_non_blocking_is_clean(cfg: Any) -> None:
    """AC-508-2 / FR-508 (negative): with build None, findings outside block_on do not block."""
    findings = [make_finding(sev, f"T-{sev}") for sev in non_blocking(cfg)]
    assert pr_mod.is_blocked(findings, None, cfg) is False


def test_fr_508_is_blocked_none_build_no_findings_is_clean(cfg: Any) -> None:
    """FR-508 (edge, empty input): no findings and no build report is clean (no gate can fail)."""
    assert pr_mod.is_blocked([], None, cfg) is False


def test_fr_508_is_blocked_none_build_one_blocking_among_many(cfg: Any) -> None:
    """FR-508 (edge): one blocking finding among many non-blocking ones still blocks."""
    findings = [make_finding(s, f"T-{i}") for i, s in enumerate(non_blocking(cfg) * 3)]
    findings.append(make_finding(blocking(cfg)[0], "T-block"))
    assert pr_mod.is_blocked(findings, None, cfg) is True


def test_fr_508_is_blocked_none_build_empty_block_on_never_blocks(tmp_path: Path) -> None:
    """FR-508 / FR-511: with block_on empty in config, even P0 does not block when build is None."""
    config = pr_mod.load_config(write_config(tmp_path, block_on=[]))
    assert pr_mod.is_blocked([make_finding(s, s) for s in pr_mod.SEVERITIES], None, config) is False


def test_fr_508_is_blocked_with_build_unchanged(cfg: Any) -> None:
    """FR-508 (regression): with a build report, a non-PASS gate still blocks with no findings (004 behavior)."""
    build = pr_mod.BuildReport(overall="PASS", sha="0" * 40,
                               gates=(pr_mod.Gate(gate="lint", result="FAIL", evidence="synthetic"),))
    assert pr_mod.is_blocked([], build, cfg) is True


# ---------------------------------------------------------------------------------------------------------------
# FR-507 / AC-507-1: build_review with no build report and a named reviewer
# ---------------------------------------------------------------------------------------------------------------


def test_ac_507_1_no_build_has_no_build_agent_section_or_gate_table(cfg: Any) -> None:
    """AC-507-1: with build None the review body has no Build Agent section and no gate table."""
    review = pr_mod.build_review([make_finding(non_blocking(cfg)[0], "T")], None, {RULE_FILE: RULE_PATCH}, cfg,
                                 heading=CI_HEADING, footer=CI_FOOTER)
    assert "### Build Agent" not in review["body"]
    assert "| Gate |" not in review["body"]
    assert "|---|---|---|" not in review["body"]


def test_ac_507_1_no_build_body_has_counts_and_article_viii(cfg: Any) -> None:
    """AC-507-1: with build None the body still has the findings counts and the Article VIII line."""
    findings = [make_finding("P2", "T-a"), make_finding("P3", "T-b"), make_finding("P3", "T-c")]
    body = pr_mod.build_review(findings, None, {RULE_FILE: RULE_PATCH}, cfg,
                               heading=CI_HEADING, footer=CI_FOOTER)["body"]
    assert "P0: 0" in body and "P1: 0" in body and "P2: 1" in body and "P3: 2" in body
    assert pr_mod.ARTICLE_VIII_LINE in body


def test_ac_507_1_heading_names_reviewer_blocked(cfg: Any) -> None:
    """AC-507-1 / FR-507: the body starts with `## {heading}: BLOCKED` when a blocking finding exists."""
    body = pr_mod.build_review([make_finding(blocking(cfg)[0], "T")], None, {RULE_FILE: RULE_PATCH}, cfg,
                               heading=CI_HEADING, footer=CI_FOOTER)["body"]
    assert body.startswith(f"## {CI_HEADING}: BLOCKED")


def test_ac_507_1_heading_names_reviewer_clean(cfg: Any) -> None:
    """AC-507-1 / FR-507: the body starts with `## {heading}: CLEAN: ready for human review` when clean."""
    body = pr_mod.build_review([], None, {RULE_FILE: RULE_PATCH}, cfg, heading=CI_HEADING, footer=CI_FOOTER)["body"]
    assert body.startswith(f"## {CI_HEADING}: CLEAN: ready for human review")


def test_ac_507_1_comment_footer_names_reviewer(cfg: Any) -> None:
    """AC-507-1 / FR-507: each inline comment body ends with the italic footer naming the reviewer and model."""
    findings = [make_finding("P2", "T-11", line=11), make_finding("P3", "T-12", line=12)]
    review = pr_mod.build_review(findings, None, {RULE_FILE: RULE_PATCH}, cfg, heading=CI_HEADING, footer=CI_FOOTER)
    assert len(review["comments"]) == 2
    for c in review["comments"]:
        assert c["body"].endswith(f"_{CI_FOOTER}_")
        assert "Code Review Agent (github-code-review skill)" not in c["body"]


def test_ac_507_1_off_diff_finding_in_body_uses_footer(cfg: Any) -> None:
    """AC-507-1: a finding not on a changed line goes to the body and carries the reviewer footer too."""
    f = make_finding("P3", "T-off-diff", line=None, file="(diff)")
    review = pr_mod.build_review([f], None, {RULE_FILE: RULE_PATCH}, cfg, heading=CI_HEADING, footer=CI_FOOTER)
    assert review["comments"] == []
    assert "T-off-diff" in review["body"]
    assert f"_{CI_FOOTER}_" in review["body"]


def test_ac_507_1_inline_plus_body_equals_all_findings(cfg: Any) -> None:
    """AC-507-1: with build None, inline comments plus body findings equal all findings; none dropped."""
    findings = [
        make_finding("P2", "T-inline-added", line=11),
        make_finding("P3", "T-inline-context", line=13),
        make_finding("P3", "T-outside-hunk", line=99),
        make_finding("P2", "T-null-line", line=None),
        make_finding("P3", "T-other-file", line=1, file="src/fwa_agent/not_in_diff.py"),
        make_finding(blocking(cfg)[0], "T-same-line-twice", line=11),
    ]
    review = pr_mod.build_review(findings, None, {RULE_FILE: RULE_PATCH}, cfg, heading=CI_HEADING, footer=CI_FOOTER)
    inline = {c["body"].split("] ", 1)[1].split("**", 1)[0] for c in review["comments"]}
    in_body = body_finding_titles(review["body"], findings)
    assert inline == {"T-inline-added", "T-inline-context", "T-same-line-twice"}
    assert in_body >= {"T-outside-hunk", "T-null-line", "T-other-file"}
    assert len(review["comments"]) + 3 == len(findings)
    assert review["event"] == "COMMENT"


def test_ac_507_1_event_is_comment_when_blocked_without_build(cfg: Any) -> None:
    """AC-507-1 / FR-507: the review event is COMMENT even when blocked (never REQUEST_CHANGES or APPROVE)."""
    review = pr_mod.build_review([make_finding(blocking(cfg)[0], "T")], None, {RULE_FILE: RULE_PATCH}, cfg,
                                 heading=CI_HEADING, footer=CI_FOOTER)
    assert review["event"] == "COMMENT"


def test_ac_507_1_empty_findings_no_comments(cfg: Any) -> None:
    """AC-507-1 (edge, empty input): no findings gives no comments and a clean body with zero counts."""
    review = pr_mod.build_review([], None, {}, cfg, heading=CI_HEADING, footer=CI_FOOTER)
    assert review["comments"] == []
    assert "P0: 0 | P1: 0 | P2: 0 | P3: 0" in review["body"]


def test_fr_507_defaults_keep_004_heading_and_footer(cfg: Any) -> None:
    """FR-507 (regression): without heading/footer the 004 heading `Agent review` and footer are kept."""
    review = pr_mod.build_review([make_finding("P3", "T", line=11)], passing_build(), {RULE_FILE: RULE_PATCH}, cfg)
    assert review["body"].startswith("## Agent review: ")
    assert "### Build Agent" in review["body"]
    assert review["comments"][0]["body"].endswith("_Code Review Agent (github-code-review skill)_")


def test_fr_507_build_with_custom_heading_keeps_gate_table(cfg: Any) -> None:
    """FR-507: a build report with a custom heading still renders the Build Agent table."""
    review = pr_mod.build_review([], passing_build(), {RULE_FILE: RULE_PATCH}, cfg,
                                 heading=CI_HEADING, footer=CI_FOOTER)
    assert review["body"].startswith(f"## {CI_HEADING}: ")
    assert "### Build Agent" in review["body"]
    assert "| Gate | Result | Evidence |" in review["body"]


# ---------------------------------------------------------------------------------------------------------------
# FR-508 / AC-508-1, AC-508-2: GitHub.add_label and GitHub.remove_label touch one label only
# ---------------------------------------------------------------------------------------------------------------


CI_LABEL = "ai-blocked-synthetic"


def test_ac_508_1_add_label_absent_creates_then_adds() -> None:
    """AC-508-1 / FR-508: label absent: pr_state, then `gh label create --force`, then `gh pr edit --add-label`."""
    runner = RecordingRunner(labels=("enhancement",))
    pr_mod.GitHub(REPO, runner=runner).add_label(PR, CI_LABEL)
    assert runner.index(is_view) < runner.index(is_label_create) < runner.index(is_add_label)
    create = runner.calls[runner.index(is_label_create)]
    assert create == ["gh", "label", "create", CI_LABEL, "--repo", REPO, "--color", pr_mod.LABEL_COLOR, "--force"]
    add = runner.calls[runner.index(is_add_label)]
    assert add == ["gh", "pr", "edit", str(PR), "--repo", REPO, "--add-label", CI_LABEL]
    assert len(runner.calls) == 3


def test_ac_508_1_add_label_present_only_reads_state() -> None:
    """AC-508-1 / FR-508: label already present: only the state read, no create or edit."""
    runner = RecordingRunner(labels=(CI_LABEL,))
    pr_mod.GitHub(REPO, runner=runner).add_label(PR, CI_LABEL)
    assert runner.count(is_view) == 1
    assert runner.count(is_label_create) == 0
    assert runner.count(is_add_label) == 0


def test_ac_508_1_add_label_lookalike_counts_as_absent() -> None:
    """AC-508-1 (edge): a lookalike label (`not-<label>`) does not count as the label being present."""
    runner = RecordingRunner(labels=(f"not-{CI_LABEL}", f"{CI_LABEL}-later"))
    pr_mod.GitHub(REPO, runner=runner).add_label(PR, CI_LABEL)
    assert runner.count(is_add_label) == 1


@pytest.mark.parametrize("is_draft", [True, False], ids=["draft", "ready"])
def test_ac_508_1_add_label_never_touches_draft_or_reviewers(is_draft: bool) -> None:
    """AC-508-1 / FR-508: add_label never runs `gh pr ready` (either way) and never requests reviewers."""
    runner = RecordingRunner(is_draft=is_draft)
    pr_mod.GitHub(REPO, runner=runner).add_label(PR, CI_LABEL)
    assert runner.count(is_pr_ready) == 0
    assert runner.count(is_add_reviewer) == 0
    assert runner.count(is_remove_label) == 0


def test_ac_508_1_add_label_touches_only_given_label(cfg: Any) -> None:
    """AC-508-1: add_label with the CI label never names the deliver `blocked_label`."""
    runner = RecordingRunner(labels=(cfg.blocked_label,))
    pr_mod.GitHub(REPO, runner=runner).add_label(PR, CI_LABEL)
    assert all(cfg.blocked_label not in a for a in runner.calls)


def test_ac_508_2_remove_label_present_removes_it() -> None:
    """FR-508: label present: pr_state then `gh pr edit --remove-label <label>`."""
    runner = RecordingRunner(labels=("enhancement", CI_LABEL))
    pr_mod.GitHub(REPO, runner=runner).remove_label(PR, CI_LABEL)
    assert runner.index(is_view) < runner.index(is_remove_label)
    assert runner.calls[runner.index(is_remove_label)] == [
        "gh", "pr", "edit", str(PR), "--repo", REPO, "--remove-label", CI_LABEL]
    assert len(runner.calls) == 2


def test_ac_508_2_remove_label_absent_no_remove_call() -> None:
    """AC-508-2: label absent: only the state read, no `--remove-label` call."""
    runner = RecordingRunner(labels=("enhancement",))
    pr_mod.GitHub(REPO, runner=runner).remove_label(PR, CI_LABEL)
    assert runner.count(is_view) == 1
    assert runner.count(is_remove_label) == 0


def test_ac_508_2_remove_label_no_labels_no_remove_call() -> None:
    """AC-508-2 (edge, empty input): a PR with no labels gets no `--remove-label` call."""
    runner = RecordingRunner(labels=())
    pr_mod.GitHub(REPO, runner=runner).remove_label(PR, CI_LABEL)
    assert runner.count(is_remove_label) == 0


def test_ac_508_2_remove_label_lookalike_no_remove_call() -> None:
    """AC-508-2 (edge): only lookalike labels present: no `--remove-label` call."""
    runner = RecordingRunner(labels=(f"not-{CI_LABEL}", f"{CI_LABEL}-later"))
    pr_mod.GitHub(REPO, runner=runner).remove_label(PR, CI_LABEL)
    assert runner.count(is_remove_label) == 0


@pytest.mark.parametrize("is_draft", [True, False], ids=["draft", "ready"])
def test_ac_508_2_remove_label_never_touches_draft_or_reviewers(is_draft: bool) -> None:
    """AC-508-1 / FR-508: remove_label never runs `gh pr ready` and never requests reviewers."""
    runner = RecordingRunner(labels=(CI_LABEL,), is_draft=is_draft)
    pr_mod.GitHub(REPO, runner=runner).remove_label(PR, CI_LABEL)
    assert runner.count(is_pr_ready) == 0
    assert runner.count(is_add_reviewer) == 0
    assert runner.count(is_add_label) == 0


def test_ac_508_2_remove_label_leaves_deliver_label(cfg: Any) -> None:
    """AC-508-1 / FR-508: removing the CI label leaves the deliver `blocked_label` alone."""
    runner = RecordingRunner(labels=(cfg.blocked_label, CI_LABEL))
    pr_mod.GitHub(REPO, runner=runner).remove_label(PR, CI_LABEL)
    assert all(cfg.blocked_label not in a for a in runner.calls)


def test_fr_508_label_gh_failure_raises_gh_error() -> None:
    """FR-508 / FR-509: a failing gh command in add_label surfaces as GhError (main maps it to exit 4)."""

    def failing(args: list[str], stdin: str | None = None) -> str:
        if is_view(args):
            return json.dumps({"isDraft": False, "labels": []})
        raise pr_mod.GhError("synthetic gh failure")

    with pytest.raises(pr_mod.GhError):
        pr_mod.GitHub(REPO, runner=failing).add_label(PR, CI_LABEL)
