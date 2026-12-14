"""Tests for tools/post_review.py (spec 004-deliver-pipeline, FR-421 to FR-428, plan section 3).

Written before the implementation (Constitution Article VII). Until tools/post_review.py exists this module fails
at import with ModuleNotFoundError, which is expected.

All inputs are synthetic: file paths under src/fwa_agent/, a placeholder repo name and placeholder reviewer logins.
No GitHub call is made: GitHub is replaced by a fake (main) or an injected recording runner (GitHub class).
Severity lists that decide the verdict come from a config file written to tmp_path and read with load_config
(FR-428), never from constants in the test.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import post_review as pr_mod
import pytest

ROOT = Path(__file__).resolve().parents[2]
REAL_CONFIG_PATH = ROOT / ".claude" / "deliver.json"
TOOL_PATH = ROOT / "tools" / "post_review.py"

REPO = "example-org/example-repo"
PR = 7
ARTICLE_VIII_LINE = "A person must review and merge this PR. Agent findings are advice (Article VIII)."

RULE_FILE = "src/fwa_agent/rules/r1_duplicates.py"
OTHER_FILE = "src/fwa_agent/scoring.py"
BINARY_FILE = "docs/diagram.png"

# Two hunks. New-side lines: 10 ctx, 11 add, 12 add, 13 ctx, 14 ctx | 41 ctx, 42 add, 43 ctx, 44 ctx.
RULE_PATCH = (
    "@@ -10,4 +10,5 @@ class DuplicateRule:\n"
    "     def apply(self, claims):\n"
    "-        seen = set()\n"
    "+        seen: set[str] = set()\n"
    "+        window = self.config[\"window_days\"]\n"
    "         for claim in claims:\n"
    "             key = claim.key()\n"
    "@@ -40,3 +41,4 @@ class DuplicateRule:\n"
    "     def explain(self):\n"
    "+        return self.reason\n"
    "     # end\n"
    "     pass"
)
RULE_PATCH_LINES = {10, 11, 12, 13, 14, 41, 42, 43, 44}


# ---------------------------------------------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------------------------------------------


def finding(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "severity": "P2",
        "title": "Synthetic finding",
        "file": RULE_FILE,
        "line": 12,
        "what": "Synthetic description of the defect.",
        "defect_lines": ["window = self.config[\"window_days\"]"],
        "fix": "Synthetic suggested fix.",
    }
    base.update(overrides)
    return base


def findings_json(*items: dict[str, Any]) -> str:
    return json.dumps({"findings": list(items)})


def build_json(overall: str = "PASS", gates: list[tuple[str, str]] | None = None) -> str:
    gates = gates if gates is not None else [("lint", "PASS"), ("tests", "PASS"), ("security", "PASS")]
    return json.dumps(
        {
            "overall": overall,
            "sha": "0123456789abcdef0123456789abcdef01234567",
            "gates": [{"gate": g, "result": r, "evidence": f"synthetic evidence for {g}"} for g, r in gates],
        }
    )


def write_config(tmp_path: Path, **overrides: Any) -> Path:
    data: dict[str, Any] = {
        "block_on": ["P0", "P1"],
        "reviewers": ["reviewer-one", "reviewer-two"],
        "blocked_label": "blocked",
        "max_implement_attempts": 3,
        "canonical_repo": REPO,
    }
    data.update(overrides)
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def cfg(tmp_path: Path) -> Any:
    return pr_mod.load_config(write_config(tmp_path))


def non_blocking_severities(config: Any) -> list[str]:
    return [s for s in pr_mod.SEVERITIES if s not in config.block_on]


# ---------------------------------------------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------------------------------------------


class FakeGitHub:
    """Stands in for post_review.GitHub in main(); records every method call."""

    def __init__(self, repo: str, patches: dict[str, str | None] | None = None) -> None:
        self.repo = repo
        self.patches = patches if patches is not None else {RULE_FILE: RULE_PATCH}
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def pr_patches(self, pr: int) -> dict[str, str | None]:
        self.calls.append(("pr_patches", (pr,)))
        return dict(self.patches)

    def post_review(self, pr: int, payload: dict) -> None:
        self.calls.append(("post_review", (pr, payload)))

    def mark_blocked(self, pr: int, label: str) -> None:
        self.calls.append(("mark_blocked", (pr, label)))

    def mark_clean(self, pr: int, label: str, reviewers: tuple[str, ...]) -> None:
        self.calls.append(("mark_clean", (pr, label, tuple(reviewers))))

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def args_of(self, name: str) -> tuple[Any, ...]:
        matches = [a for n, a in self.calls if n == name]
        assert len(matches) == 1, f"expected one {name} call, got {len(matches)}: {self.names()}"
        return matches[0]


class Factory:
    def __init__(self, patches: dict[str, str | None] | None = None) -> None:
        self.patches = patches
        self.instances: list[FakeGitHub] = []

    def __call__(self, repo: str) -> FakeGitHub:
        gh = FakeGitHub(repo, self.patches)
        self.instances.append(gh)
        return gh

    def all_calls(self) -> list[str]:
        return [name for gh in self.instances for name in gh.names()]

    def only(self) -> FakeGitHub:
        assert len(self.instances) == 1, f"expected one GitHub instance, got {len(self.instances)}"
        return self.instances[0]


class RecordingRunner:
    """Injected Runner for post_review.GitHub: records (args, stdin) and returns canned stdout."""

    def __init__(self, stdout: str = "") -> None:
        self.stdout = stdout
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args: list[str], stdin: str | None = None) -> str:
        self.calls.append((args, stdin))
        return self.stdout


def run_main(
    tmp_path: Path,
    findings_text: str,
    build_text: str,
    factory: Factory,
    *extra: str,
    config_path: Path | None = None,
) -> int:
    f = tmp_path / "findings.json"
    b = tmp_path / "build.json"
    f.write_text(findings_text, encoding="utf-8")
    b.write_text(build_text, encoding="utf-8")
    config_path = config_path or write_config(tmp_path)
    argv = ["--repo", REPO, "--pr", str(PR), "--findings", str(f), "--build", str(b), "--config", str(config_path)]
    return pr_mod.main([*argv, *extra], github_factory=factory)


def review_for(findings_text: str, build_text: str, config: Any, patches: dict[str, str | None] | None = None) -> dict:
    patches = patches if patches is not None else {RULE_FILE: RULE_PATCH}
    return pr_mod.build_review(pr_mod.parse_findings(findings_text), pr_mod.parse_build(build_text), patches, config)


# ---------------------------------------------------------------------------------------------------------------
# FR-428: settings come from .claude/deliver.json
# ---------------------------------------------------------------------------------------------------------------


def test_fr_428_load_config_reads_every_setting(tmp_path: Path) -> None:
    """FR-428: block_on, reviewers, blocked_label and max_implement_attempts come from the settings file."""
    path = write_config(tmp_path, block_on=["P2"], reviewers=["reviewer-x"], blocked_label="needs-fix",
                        max_implement_attempts=5)
    c = pr_mod.load_config(path)
    assert c.block_on == frozenset({"P2"})
    assert c.reviewers == ("reviewer-x",)
    assert c.blocked_label == "needs-fix"
    assert c.max_implement_attempts == 5
    assert c.canonical_repo == REPO


def test_fr_428_real_deliver_json_has_expected_types() -> None:
    """FR-428: the checked-in .claude/deliver.json loads, and each setting has the type plan section 3 defines."""
    c = pr_mod.load_config(REAL_CONFIG_PATH)
    assert isinstance(c.block_on, frozenset)
    assert c.block_on <= set(pr_mod.SEVERITIES), f"unknown severity in block_on: {c.block_on}"
    assert isinstance(c.reviewers, tuple) and all(isinstance(r, str) and r for r in c.reviewers)
    assert isinstance(c.blocked_label, str) and c.blocked_label
    assert isinstance(c.max_implement_attempts, int) and not isinstance(c.max_implement_attempts, bool)
    assert c.max_implement_attempts >= 1
    assert re.fullmatch(r"[\w.-]+/[\w.-]+", c.canonical_repo)


def test_fr_428_block_on_change_changes_verdict_without_code_change(tmp_path: Path) -> None:
    """FR-428: the same P2 finding is clean under one block_on and blocked once block_on includes P2."""
    findings = pr_mod.parse_findings(findings_json(finding(severity="P2")))
    build = pr_mod.parse_build(build_json())
    lenient = pr_mod.load_config(write_config(tmp_path, block_on=["P0", "P1"]))
    strict = pr_mod.load_config(write_config(tmp_path, block_on=["P0", "P1", "P2"]))
    assert pr_mod.is_blocked(findings, build, lenient) is False
    assert pr_mod.is_blocked(findings, build, strict) is True


def test_fr_428_empty_block_on_never_blocks_on_severity(tmp_path: Path) -> None:
    """FR-428 edge: with block_on empty, even a P0 finding does not block when every gate passes."""
    c = pr_mod.load_config(write_config(tmp_path, block_on=[]))
    findings = pr_mod.parse_findings(findings_json(*(finding(severity=s, title=s) for s in pr_mod.SEVERITIES)))
    assert pr_mod.is_blocked(findings, pr_mod.parse_build(build_json()), c) is False


def test_fr_428_main_uses_blocked_label_from_config(tmp_path: Path) -> None:
    """FR-428/FR-425: main passes the configured blocked_label to mark_blocked, not a literal."""
    factory = Factory()
    cpath = write_config(tmp_path, blocked_label="needs-fix")
    code = run_main(tmp_path, findings_json(), build_json("FAIL", [("tests", "FAIL")]), factory, config_path=cpath)
    assert code == pr_mod.EXIT_BLOCKED
    assert factory.only().args_of("mark_blocked") == (PR, "needs-fix")


# ---------------------------------------------------------------------------------------------------------------
# FR-421 / AC-421-1: input validation
# ---------------------------------------------------------------------------------------------------------------


def test_ac_421_1_constants_match_plan() -> None:
    """AC-421-1: the known severities, gate results and exit codes are those of plan section 3."""
    assert tuple(pr_mod.SEVERITIES) == ("P0", "P1", "P2", "P3")
    assert tuple(pr_mod.GATE_RESULTS) == ("PASS", "FAIL", "SKIPPED")
    assert (pr_mod.EXIT_CLEAN, pr_mod.EXIT_BAD_INPUT, pr_mod.EXIT_BLOCKED) == (0, 2, 3)
    assert issubclass(pr_mod.InputError, ValueError)


def test_ac_421_1_parse_findings_valid_input() -> None:
    """AC-421-1 (negative): a well-formed finding parses; null line becomes None, defect_lines a tuple."""
    out = pr_mod.parse_findings(findings_json(finding(line=None, defect_lines=["a", "b"])))
    assert len(out) == 1
    f = out[0]
    assert (f.severity, f.file, f.line) == ("P2", RULE_FILE, None)
    assert f.defect_lines == ("a", "b")


def test_ac_421_1_parse_findings_empty_list_allowed() -> None:
    """AC-421-1 edge (empty input): {"findings": []} is valid and gives no findings."""
    assert pr_mod.parse_findings(findings_json()) == []


def test_ac_421_1_severity_p5_rejected_and_named() -> None:
    """AC-421-1: a finding with severity P5 is rejected and the error names the problem."""
    with pytest.raises(pr_mod.InputError) as exc:
        pr_mod.parse_findings(findings_json(finding(severity="P5")))
    msg = str(exc.value)
    assert "P5" in msg or "severity" in msg


def test_ac_421_1_missing_file_rejected_and_named() -> None:
    """AC-421-1: a finding without `file` is rejected and the error names the field."""
    bad = finding()
    del bad["file"]
    with pytest.raises(pr_mod.InputError, match="file"):
        pr_mod.parse_findings(findings_json(bad))


@pytest.mark.parametrize("field", ["severity", "title", "file", "line", "what", "defect_lines", "fix"])
def test_ac_421_1_each_missing_finding_field_named(field: str) -> None:
    """AC-421-1 / FR-421 (missing fields): every required finding field (FR-413) is checked and named."""
    bad = finding()
    del bad[field]
    with pytest.raises(pr_mod.InputError, match=field):
        pr_mod.parse_findings(findings_json(bad))


def test_ac_421_1_line_wrong_type_rejected() -> None:
    """AC-421-1 / FR-421: `line` must be an int or null; a string is rejected and named."""
    with pytest.raises(pr_mod.InputError, match="line"):
        pr_mod.parse_findings(findings_json(finding(line="12")))


@pytest.mark.parametrize("text", ["", "not json", "{\"findings\": [", "[]", "{}"])
def test_ac_421_1_findings_not_valid_json_or_wrong_shape(text: str) -> None:
    """AC-421-1 / FR-421: invalid JSON, or JSON without a `findings` list, is rejected."""
    with pytest.raises(pr_mod.InputError):
        pr_mod.parse_findings(text)


def test_ac_421_1_parse_build_valid_input() -> None:
    """AC-421-1 (negative): a well-formed build report parses into gates in order."""
    b = pr_mod.parse_build(build_json("PASS", [("lint", "PASS"), ("tests", "SKIPPED")]))
    assert b.overall == "PASS"
    assert [(g.gate, g.result) for g in b.gates] == [("lint", "PASS"), ("tests", "SKIPPED")]


def test_ac_421_1_unknown_gate_result_rejected() -> None:
    """AC-421-1 / FR-421: an unknown gate result is rejected and named."""
    with pytest.raises(pr_mod.InputError) as exc:
        pr_mod.parse_build(build_json("PASS", [("lint", "MAYBE")]))
    assert "MAYBE" in str(exc.value) or "result" in str(exc.value)


@pytest.mark.parametrize("field", ["overall", "sha", "gates"])
def test_ac_421_1_missing_build_field_named(field: str) -> None:
    """AC-421-1 / FR-421: a build report lacking a required field is rejected and the field is named."""
    data = json.loads(build_json())
    del data[field]
    with pytest.raises(pr_mod.InputError, match=field):
        pr_mod.parse_build(json.dumps(data))


@pytest.mark.parametrize("field", ["gate", "result", "evidence"])
def test_ac_421_1_missing_gate_field_named(field: str) -> None:
    """AC-421-1 / FR-421: a gate entry lacking a required field is rejected and the field is named."""
    data = json.loads(build_json())
    del data["gates"][0][field]
    with pytest.raises(pr_mod.InputError, match=field):
        pr_mod.parse_build(json.dumps(data))


def test_ac_421_1_build_not_valid_json() -> None:
    """AC-421-1 / FR-421: a build file that is not valid JSON is rejected."""
    with pytest.raises(pr_mod.InputError):
        pr_mod.parse_build("{overall: PASS")


@pytest.mark.parametrize(
    "findings_text",
    [
        findings_json(finding(severity="P5")),
        findings_json({k: v for k, v in finding().items() if k != "file"}),
        "not json",
    ],
    ids=["severity_p5", "missing_file", "invalid_json"],
)
def test_ac_421_1_main_bad_findings_exit_2_posts_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], findings_text: str
) -> None:
    """AC-421-1 / FR-426: bad findings input exits 2, prints the problem, and calls no GitHub method."""
    factory = Factory()
    code = run_main(tmp_path, findings_text, build_json(), factory)
    assert code == pr_mod.EXIT_BAD_INPUT
    assert factory.all_calls() == []
    err = capsys.readouterr()
    assert (err.err + err.out).strip(), "the tool must name the problem"


def test_ac_421_1_main_p5_message_names_problem(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-421-1: the message for a P5 finding names the severity or the value."""
    run_main(tmp_path, findings_json(finding(severity="P5")), build_json(), Factory())
    out = capsys.readouterr()
    text = out.err + out.out
    assert "P5" in text or "severity" in text


def test_ac_421_1_main_bad_build_exit_2_posts_nothing(tmp_path: Path) -> None:
    """AC-421-1 / FR-426: a bad gate result in the build file exits 2 and calls no GitHub method."""
    factory = Factory()
    code = run_main(tmp_path, findings_json(), build_json("PASS", [("lint", "MAYBE")]), factory)
    assert code == pr_mod.EXIT_BAD_INPUT
    assert factory.all_calls() == []


def test_ac_421_1_main_missing_findings_file_exit_2(tmp_path: Path) -> None:
    """AC-421-1 / FR-426 edge: a findings path that does not exist is bad input; nothing is posted."""
    factory = Factory()
    b = tmp_path / "build.json"
    b.write_text(build_json(), encoding="utf-8")
    argv = ["--repo", REPO, "--pr", str(PR), "--findings", str(tmp_path / "absent.json"), "--build", str(b),
            "--config", str(write_config(tmp_path))]
    assert pr_mod.main(argv, github_factory=factory) == pr_mod.EXIT_BAD_INPUT
    assert factory.all_calls() == []


# ---------------------------------------------------------------------------------------------------------------
# FR-422: verdict
# ---------------------------------------------------------------------------------------------------------------


def test_ac_422_1_one_blocking_finding_blocks(cfg: Any) -> None:
    """AC-422-1: one finding whose severity is in block_on makes the verdict blocked (each block_on severity)."""
    assert cfg.block_on, "test config must define at least one blocking severity"
    build = pr_mod.parse_build(build_json())
    for sev in cfg.block_on:
        findings = pr_mod.parse_findings(findings_json(finding(severity=sev)))
        assert pr_mod.is_blocked(findings, build, cfg) is True, sev


def test_ac_422_1_one_blocking_among_many_non_blocking_blocks(cfg: Any) -> None:
    """AC-422-1: a single blocking finding blocks even when every other finding is non-blocking."""
    sev_block = min(cfg.block_on)
    others = [finding(severity=s, title=f"other {s}") for s in non_blocking_severities(cfg)]
    findings = pr_mod.parse_findings(findings_json(*others, finding(severity=sev_block, title="blocking")))
    assert pr_mod.is_blocked(findings, pr_mod.parse_build(build_json()), cfg) is True


def test_ac_422_2_non_blocking_findings_all_pass_is_clean(cfg: Any) -> None:
    """AC-422-2: every finding outside block_on and every gate PASS gives clean."""
    sevs = non_blocking_severities(cfg)
    assert sevs, "test config must leave at least one severity non-blocking"
    findings = pr_mod.parse_findings(findings_json(*(finding(severity=s, title=s) for s in sevs)))
    assert pr_mod.is_blocked(findings, pr_mod.parse_build(build_json()), cfg) is False


def test_ac_422_2_no_findings_all_pass_is_clean(cfg: Any) -> None:
    """AC-422-2 edge (empty input): no findings and every gate PASS gives clean."""
    assert pr_mod.is_blocked([], pr_mod.parse_build(build_json()), cfg) is False


@pytest.mark.parametrize("result", ["FAIL", "SKIPPED"])
def test_ac_422_3_no_findings_one_gate_not_pass_blocks(cfg: Any, result: str) -> None:
    """AC-422-3: no findings and one gate FAIL or SKIPPED gives blocked."""
    build = pr_mod.parse_build(build_json("PASS", [("lint", "PASS"), ("tests", result), ("security", "PASS")]))
    assert pr_mod.is_blocked([], build, cfg) is True


def test_ac_422_3_overall_not_pass_blocks(cfg: Any) -> None:
    """AC-422-3 / FR-422: build overall not PASS blocks even when every listed gate passes."""
    assert pr_mod.is_blocked([], pr_mod.parse_build(build_json("FAIL")), cfg) is True


# ---------------------------------------------------------------------------------------------------------------
# FR-423 / AC-423-1: commentable lines from the PR diff
# ---------------------------------------------------------------------------------------------------------------


def test_ac_423_1_commentable_added_and_context_lines() -> None:
    """AC-423-1: added and context lines on the new side are commentable, across multiple hunks."""
    assert pr_mod.commentable_lines(RULE_PATCH) == RULE_PATCH_LINES


def test_ac_423_1_deleted_lines_not_commentable() -> None:
    """AC-423-1: deleted lines have no new-side line, so they add nothing and do not shift numbering."""
    patch = "@@ -5,3 +5,1 @@\n keep\n-gone one\n-gone two"
    assert pr_mod.commentable_lines(patch) == {5}


def test_ac_423_1_new_file_hunk() -> None:
    """AC-423-1: a new file (old side 0,0) gives lines 1..n."""
    assert pr_mod.commentable_lines("@@ -0,0 +1,3 @@\n+a\n+b\n+c") == {1, 2, 3}


def test_ac_423_1_hunk_header_without_counts() -> None:
    """AC-423-1 edge: a header with omitted counts ("@@ -3 +3 @@") is a one-line hunk."""
    assert pr_mod.commentable_lines("@@ -3 +3 @@\n-old\n+new") == {3}


def test_ac_423_1_no_newline_marker_ignored() -> None:
    """AC-423-1 edge: "\\ No newline at end of file" is not a line and does not advance numbering."""
    patch = "@@ -1,2 +1,3 @@\n a\n-b\n\\ No newline at end of file\n+b\n+c\n\\ No newline at end of file"
    assert pr_mod.commentable_lines(patch) == {1, 2, 3}


@pytest.mark.parametrize("patch", [None, ""])
def test_ac_423_1_missing_patch_has_no_lines(patch: str | None) -> None:
    """AC-423-1 edge (missing field): binary or too-large files have no patch, so nothing is commentable."""
    assert pr_mod.commentable_lines(patch) == set()


# ---------------------------------------------------------------------------------------------------------------
# FR-423 / AC-423-1 / AC-423-2: placement in build_review
# ---------------------------------------------------------------------------------------------------------------


def placement_findings() -> str:
    return findings_json(
        finding(title="T-added-line", line=12),
        finding(title="T-context-line", line=43),
        finding(title="T-line-outside-hunk", line=200),
        finding(title="T-deleted-only-region", line=30),
        finding(title="T-file-not-in-diff", file=OTHER_FILE, line=5),
        finding(title="T-null-line", line=None),
        finding(title="T-binary-file", file=BINARY_FILE, line=1),
    )


PLACEMENT_PATCHES: dict[str, str | None] = {RULE_FILE: RULE_PATCH, BINARY_FILE: None}
INLINE_TITLES = {"T-added-line", "T-context-line"}
BODY_TITLES = {"T-line-outside-hunk", "T-deleted-only-region", "T-file-not-in-diff", "T-null-line", "T-binary-file"}


def test_ac_423_1_inline_comment_on_added_line(cfg: Any) -> None:
    """AC-423-1 (positive): a finding on an added line becomes an inline comment on that path and line, RIGHT side."""
    review = review_for(findings_json(finding(title="T-added-line", line=12)), build_json(), cfg)
    assert review["event"] == "COMMENT"
    assert len(review["comments"]) == 1
    c = review["comments"][0]
    assert (c["path"], c["line"], c["side"]) == (RULE_FILE, 12, "RIGHT")
    assert "T-added-line" in c["body"]


def test_ac_423_1_inline_and_body_placement(cfg: Any) -> None:
    """AC-423-1: added/context lines go inline; outside-hunk, other file, null line and no-patch go to the body."""
    review = review_for(placement_findings(), build_json(), cfg, PLACEMENT_PATCHES)
    inline = {t for c in review["comments"] for t in INLINE_TITLES | BODY_TITLES if t in c["body"]}
    assert inline == INLINE_TITLES
    for c in review["comments"]:
        assert c["path"] == RULE_FILE and c["line"] in RULE_PATCH_LINES and c["side"] == "RIGHT"
    for t in BODY_TITLES:
        assert t in review["body"], f"{t} missing from review body"


def test_ac_423_2_inline_plus_body_equals_findings(cfg: Any) -> None:
    """AC-423-2: inline comments plus findings listed in the body equal the number of findings; none dropped."""
    review = review_for(placement_findings(), build_json(), cfg, PLACEMENT_PATCHES)
    all_titles = INLINE_TITLES | BODY_TITLES
    body_listed = {t for t in all_titles if t in review["body"]}
    assert len(review["comments"]) + len(body_listed) == len(all_titles)
    assert body_listed.isdisjoint(INLINE_TITLES), "inline findings must not be counted twice in the body"


def test_ac_423_2_no_findings_no_comments(cfg: Any) -> None:
    """AC-423-2 edge (empty input): no findings gives zero inline comments and a body that still exists."""
    review = review_for(findings_json(), build_json(), cfg)
    assert review["comments"] == []
    assert review["event"] == "COMMENT"
    assert review["body"].strip()


def test_ac_423_2_same_line_multiple_findings(cfg: Any) -> None:
    """AC-423-2 edge (same line, several findings): each finding is kept, none merged away."""
    review = review_for(
        findings_json(finding(title="T-one", line=11), finding(title="T-two", line=11)), build_json(), cfg
    )
    titles = [t for t in ("T-one", "T-two") if any(t in c["body"] for c in review["comments"]) or t in review["body"]]
    assert titles == ["T-one", "T-two"]


def test_ac_423_1_event_is_comment_when_blocked(cfg: Any) -> None:
    """FR-423: the review event is COMMENT even when the verdict is blocked (the tool never approves or rejects)."""
    sev = min(cfg.block_on)
    review = review_for(findings_json(finding(severity=sev)), build_json("FAIL"), cfg)
    assert review["event"] == "COMMENT"


# ---------------------------------------------------------------------------------------------------------------
# FR-424 / AC-424-1: review body
# ---------------------------------------------------------------------------------------------------------------


def test_ac_424_1_body_blocked_has_verdict_gates_article_viii(cfg: Any) -> None:
    """AC-424-1: the body shows the verdict, every gate with its result, and the Article VIII line."""
    gates = [("lint", "PASS"), ("tests", "FAIL"), ("security", "SKIPPED")]
    review = review_for(findings_json(), build_json("FAIL", gates), cfg)
    body = review["body"]
    assert "BLOCKED" in body.upper()
    lines = body.splitlines()
    for gate, result in gates:
        assert any(gate in ln and result in ln for ln in lines), f"gate {gate} with {result} not on one body line"
    assert ARTICLE_VIII_LINE in body


def test_ac_424_1_body_clean_has_verdict(cfg: Any) -> None:
    """AC-424-1: a clean review body states the clean verdict and the Article VIII line."""
    body = review_for(findings_json(), build_json(), cfg)["body"]
    assert "CLEAN" in body.upper()
    assert ARTICLE_VIII_LINE in body


def test_ac_424_1_body_has_severity_counts_and_block_on(cfg: Any) -> None:
    """FR-424: the body shows the count per severity and the block_on setting.

    Expects each severity and its count on the same line (for example a table row "| P1 | 2 |" or "P1: 2").
    """
    sevs = list(pr_mod.SEVERITIES)
    items = [finding(severity=sevs[1], title="c1"), finding(severity=sevs[1], title="c2"),
             finding(severity=sevs[3], title="c3")]
    body = review_for(findings_json(*items), build_json(), cfg)["body"]
    expected = {sevs[0]: 0, sevs[1]: 2, sevs[2]: 0, sevs[3]: 1}
    for sev, n in expected.items():
        assert re.search(rf"\b{sev}\b[^\n\d]*\b{n}\b", body), f"count {n} for {sev} not found in body"
    assert "block_on" in body
    for sev in cfg.block_on:
        assert sev in body


# ---------------------------------------------------------------------------------------------------------------
# FR-425 / FR-426 / AC-426-1: main() exit codes and GitHub actions
# ---------------------------------------------------------------------------------------------------------------


def test_ac_426_1_blocked_exit_3_marks_blocked(tmp_path: Path) -> None:
    """AC-426-1 / FR-425: blocked exits 3, posts one review, then mark_blocked; mark_clean is not called."""
    factory = Factory()
    code = run_main(tmp_path, findings_json(finding(severity="P0")), build_json(), factory)
    assert code == pr_mod.EXIT_BLOCKED == 3
    gh = factory.only()
    assert gh.repo == REPO
    names = gh.names()
    assert names.count("post_review") == 1
    assert "mark_clean" not in names
    assert gh.args_of("mark_blocked") == (PR, "blocked")
    assert names.index("post_review") < names.index("mark_blocked")
    pr_num, payload = gh.args_of("post_review")
    assert pr_num == PR and payload["event"] == "COMMENT"


def test_ac_426_1_gate_fail_exit_3(tmp_path: Path) -> None:
    """AC-426-1 / AC-422-3: no findings but a failed gate exits 3 through main."""
    factory = Factory()
    code = run_main(tmp_path, findings_json(), build_json("FAIL", [("tests", "FAIL")]), factory)
    assert code == pr_mod.EXIT_BLOCKED
    assert "mark_blocked" in factory.only().names()


def test_ac_426_1_clean_exit_0_marks_clean_with_reviewers(tmp_path: Path) -> None:
    """AC-426-1 / FR-425: clean exits 0 and calls mark_clean with the reviewers from config; not mark_blocked."""
    factory = Factory()
    cpath = write_config(tmp_path, reviewers=["reviewer-one", "reviewer-two"])
    code = run_main(tmp_path, findings_json(finding(severity="P3")), build_json(), factory, config_path=cpath)
    assert code == pr_mod.EXIT_CLEAN == 0
    gh = factory.only()
    names = gh.names()
    assert "mark_blocked" not in names
    assert names.count("post_review") == 1
    assert gh.args_of("mark_clean") == (PR, "blocked", ("reviewer-one", "reviewer-two"))
    assert names.index("post_review") < names.index("mark_clean")


def test_ac_426_1_main_posts_review_built_from_pr_patches(tmp_path: Path) -> None:
    """FR-423 via main: the posted payload places findings using the PR's patches from GitHub."""
    factory = Factory(patches={RULE_FILE: RULE_PATCH})
    run_main(tmp_path, findings_json(finding(title="T-inline", line=11), finding(title="T-body", line=999)), build_json(),
             factory)
    gh = factory.only()
    assert ("pr_patches", (PR,)) in gh.calls
    _, payload = gh.args_of("post_review")
    assert [(c["path"], c["line"]) for c in payload["comments"]] == [(RULE_FILE, 11)]
    assert "T-body" in payload["body"]


def test_fr_425_dry_run_posts_and_marks_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """FR-425 / plan section 3: --dry-run prints the payload and verdict and calls no posting or marking method."""
    factory = Factory()
    code = run_main(tmp_path, findings_json(finding(severity="P0")), build_json(), factory, "--dry-run")
    assert code in (pr_mod.EXIT_CLEAN, pr_mod.EXIT_BLOCKED)
    for name in factory.all_calls():
        assert name == "pr_patches", f"--dry-run must not call {name}"
    out = capsys.readouterr().out
    assert "COMMENT" in out


def test_fr_427_token_never_printed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-427: the GitHub token in the environment is not printed on dry-run or bad input."""
    token = "synthetic-token-value-not-real-0000"
    monkeypatch.setenv("GH_TOKEN", token)
    monkeypatch.setenv("GITHUB_TOKEN", token)
    run_main(tmp_path, findings_json(finding()), build_json(), Factory(), "--dry-run")
    run_main(tmp_path, "not json", build_json(), Factory())
    out = capsys.readouterr()
    assert token not in out.out and token not in out.err


# ---------------------------------------------------------------------------------------------------------------
# FR-425 / FR-427 / AC-427-1: GitHub class with an injected runner
# ---------------------------------------------------------------------------------------------------------------


def assert_gh_call(args: list[str]) -> None:
    assert isinstance(args, list), f"gh args must be a list, got {type(args).__name__}"
    assert all(isinstance(a, str) for a in args), args
    assert args and args[0] == "gh", args
    assert "--repo" in args or any(a.startswith(f"repos/{REPO}/") for a in args), f"repo not targeted: {args}"
    if "--repo" in args:
        assert args[args.index("--repo") + 1] == REPO


def follows(args: list[str], flag: str, value: str) -> bool:
    return flag in args and args.index(flag) + 1 < len(args) and args[args.index(flag) + 1] == value


def test_ac_427_1_post_review_sends_payload_on_stdin() -> None:
    """AC-427-1 / FR-423: post_review calls `gh api -X POST repos/{repo}/pulls/{pr}/reviews --input -` with JSON on stdin."""
    runner = RecordingRunner()
    payload = {"event": "COMMENT", "body": "synthetic body", "comments": []}
    pr_mod.GitHub(REPO, runner=runner).post_review(PR, payload)
    assert len(runner.calls) == 1
    args, stdin = runner.calls[0]
    assert_gh_call(args)
    assert "api" in args
    assert follows(args, "-X", "POST")
    assert f"repos/{REPO}/pulls/{PR}/reviews" in args
    assert follows(args, "--input", "-")
    assert stdin is not None and json.loads(stdin) == payload
    assert "synthetic body" not in " ".join(args), "payload must go through stdin, not argv"


def test_ac_427_1_pr_patches_parses_json_lines() -> None:
    """AC-427-1 / plan section 3: pr_patches parses one JSON object per line into {filename: patch}, null kept."""
    stdout = (
        json.dumps({"filename": RULE_FILE, "patch": RULE_PATCH}) + "\n"
        + json.dumps({"filename": BINARY_FILE, "patch": None}) + "\n"
        + json.dumps({"filename": OTHER_FILE, "patch": "@@ -1 +1 @@\n-a\n+b"}) + "\n\n"
    )
    runner = RecordingRunner(stdout)
    patches = pr_mod.GitHub(REPO, runner=runner).pr_patches(PR)
    assert patches == {RULE_FILE: RULE_PATCH, BINARY_FILE: None, OTHER_FILE: "@@ -1 +1 @@\n-a\n+b"}
    args, _ = runner.calls[0]
    assert_gh_call(args)
    assert "api" in args and "--paginate" in args
    assert f"repos/{REPO}/pulls/{PR}/files" in args
    assert "--jq" in args


def test_ac_427_1_pr_patches_empty_output() -> None:
    """AC-427-1 edge (empty input): a PR with no files gives an empty dict."""
    assert pr_mod.GitHub(REPO, runner=RecordingRunner("")).pr_patches(PR) == {}


def test_fr_425_mark_blocked_commands() -> None:
    """FR-425: mark_blocked adds the label then returns the PR to draft (`gh pr ready --undo`)."""
    runner = RecordingRunner()
    pr_mod.GitHub(REPO, runner=runner).mark_blocked(PR, "blocked")
    calls = [args for args, _ in runner.calls]
    for args in calls:
        assert_gh_call(args)
    add = [i for i, a in enumerate(calls) if a[1:3] == ["pr", "edit"] and follows(a, "--add-label", "blocked")]
    undo = [i for i, a in enumerate(calls) if a[1:3] == ["pr", "ready"] and "--undo" in a]
    assert add and undo, calls
    assert str(PR) in calls[add[0]] and str(PR) in calls[undo[0]]
    assert add[0] < undo[0]
    assert not any("--remove-label" in a for a in calls)


def test_fr_425_mark_blocked_ensures_label_exists_before_adding() -> None:
    """FR-425 / plan section 3: `gh label create {label} --repo {repo} --force` runs before the label is added."""
    runner = RecordingRunner()
    pr_mod.GitHub(REPO, runner=runner).mark_blocked(PR, "needs-fix")
    calls = [args for args, _ in runner.calls]
    create = [i for i, a in enumerate(calls) if a[1:3] == ["label", "create"] and "needs-fix" in a]
    add = [i for i, a in enumerate(calls) if follows(a, "--add-label", "needs-fix")]
    assert create and add and create[0] < add[0], calls
    assert "--force" in calls[create[0]]


def test_fr_425_mark_clean_commands() -> None:
    """FR-425: mark_clean removes the label, marks the PR ready and requests the configured reviewers."""
    runner = RecordingRunner()
    pr_mod.GitHub(REPO, runner=runner).mark_clean(PR, "blocked", ("reviewer-one", "reviewer-two"))
    calls = [args for args, _ in runner.calls]
    for args in calls:
        assert_gh_call(args)
        assert "--add-label" not in args
    assert any(a[1:3] == ["pr", "edit"] and follows(a, "--remove-label", "blocked") and str(PR) in a for a in calls)
    assert any(a[1:3] == ["pr", "ready"] and "--undo" not in a and str(PR) in a for a in calls)
    assert any(follows(a, "--add-reviewer", "reviewer-one,reviewer-two") for a in calls)


def test_fr_425_mark_clean_no_reviewers_requests_none() -> None:
    """FR-425 edge (empty reviewers): no `--add-reviewer` with an empty value; label removal and ready still run."""
    runner = RecordingRunner()
    pr_mod.GitHub(REPO, runner=runner).mark_clean(PR, "blocked", ())
    calls = [args for args, _ in runner.calls]
    for a in calls:
        if "--add-reviewer" in a:
            assert a[a.index("--add-reviewer") + 1].strip(), a
    assert any(follows(a, "--remove-label", "blocked") for a in calls)
    assert any(a[1:3] == ["pr", "ready"] and "--undo" not in a for a in calls)


def test_ac_427_1_source_has_no_shell() -> None:
    """AC-427-1: tools/post_review.py never uses shell=True or os.system, and calls subprocess.run."""
    src = TOOL_PATH.read_text(encoding="utf-8")
    assert "shell=True" not in src
    assert "os.system" not in src
    assert "os.popen" not in src
    assert "subprocess.run" in src


def test_ac_427_1_run_gh_passes_list_without_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-427-1: the default runner hands subprocess.run a list of args and never shell=True."""
    seen: list[tuple[Any, dict[str, Any]]] = []

    def fake_run(args: Any, *a: Any, **kw: Any) -> subprocess.CompletedProcess:
        seen.append((args, kw))
        return subprocess.CompletedProcess(args, 0, stdout="synthetic-out", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    out = pr_mod.run_gh(["gh", "--version"], None)
    assert len(seen) == 1
    args, kw = seen[0]
    assert isinstance(args, list) and args == ["gh", "--version"]
    assert kw.get("shell", False) is False
    assert "synthetic-out" in out
