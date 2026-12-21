"""Tests for tools/mark_reviewed.py (spec 007-pre-push-review, FR-721, AC-721-1).

Written before the implementation (Constitution Article VII). Until task T705 adds tools/mark_reviewed.py this
module fails at import with ModuleNotFoundError, which is expected.

No git history: HEAD comes from a fake git runner returning a synthetic sha. Findings are synthetic. Which
severities block is read from the top-level `block_on` of the real .claude/deliver.json copied to tmp_path.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import mark_reviewed
import post_review as pr_mod
import pytest

ROOT = Path(__file__).resolve().parents[2]
REAL_CONFIG_PATH = ROOT / ".claude" / "deliver.json"
HEAD_SHA = "f" * 40


def real_config() -> dict[str, Any]:
    with open(REAL_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def blocking() -> list[str]:
    return [s for s in pr_mod.SEVERITIES if s in real_config()["block_on"]]


def non_blocking() -> list[str]:
    return [s for s in pr_mod.SEVERITIES if s not in real_config()["block_on"]]


def write_config(tmp_path: Path) -> Path:
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(real_config()), encoding="utf-8")
    return path


def finding(severity: str) -> dict[str, Any]:
    return {"severity": severity, "title": "Synthetic finding", "file": "src/a.py", "line": 3,
            "what": "Synthetic defect.", "defect_lines": ["x = 1"], "fix": "Synthetic fix."}


def write_findings(tmp_path: Path, *items: dict[str, Any], raw: str | None = None) -> Path:
    path = tmp_path / "findings.json"
    path.write_text(raw if raw is not None else json.dumps({"findings": list(items)}), encoding="utf-8")
    return path


class FakeGit:
    def __init__(self, head: str = HEAD_SHA) -> None:
        self.head = head
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str], *rest: Any, **kwargs: Any) -> str:
        self.calls.append(list(args))
        if list(args) == ["rev-parse", "HEAD"]:
            return self.head + "\n"
        return ""


def marker_path(root: Path, sha: str = HEAD_SHA) -> Path:
    return root / ".deliver" / "reviewed" / f"{sha}.json"


def run(tmp_path: Path, findings_path: Path, *extra: str, git: FakeGit | None = None) -> int:
    root = tmp_path / "repo"
    root.mkdir(exist_ok=True)
    argv = ["--findings", str(findings_path), "--config", str(write_config(tmp_path)), *extra]
    try:
        return mark_reviewed.main(argv, root=root, git_runner=git or FakeGit())
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2


def read_marker(tmp_path: Path) -> dict[str, Any]:
    return json.loads(marker_path(tmp_path / "repo").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------------------------


def test_ac_721_1_clean_findings_clean_allow_true(tmp_path: Path) -> None:
    """AC-721-1: clean findings write verdict CLEAN, allow_push true."""
    git = FakeGit()
    assert run(tmp_path, write_findings(tmp_path), git=git) == 0
    marker = read_marker(tmp_path)
    assert marker["verdict"] == "CLEAN"
    assert marker["allow_push"] is True
    assert marker["sha"] == HEAD_SHA
    assert ["rev-parse", "HEAD"] in git.calls


def test_ac_721_1_p1_blocked_allow_false(tmp_path: Path) -> None:
    """AC-721-1: a P1 finding writes BLOCKED, allow_push false."""
    assert "P1" in real_config()["block_on"], "AC-721-1 assumes P1 is in top-level block_on"
    assert run(tmp_path, write_findings(tmp_path, finding("P1"))) == 0
    marker = read_marker(tmp_path)
    assert (marker["verdict"], marker["allow_push"]) == ("BLOCKED", False)


def test_ac_721_1_p1_with_allow_blocked_true(tmp_path: Path) -> None:
    """AC-721-1: a P1 finding with --allow-blocked writes BLOCKED, allow_push true."""
    assert run(tmp_path, write_findings(tmp_path, finding("P1")), "--allow-blocked") == 0
    marker = read_marker(tmp_path)
    assert (marker["verdict"], marker["allow_push"]) == ("BLOCKED", True)


def test_ac_721_1_clean_with_allow_blocked_still_clean(tmp_path: Path) -> None:
    """AC-721-1: --allow-blocked on clean findings still records CLEAN, allow_push true."""
    assert run(tmp_path, write_findings(tmp_path), "--allow-blocked") == 0
    marker = read_marker(tmp_path)
    assert (marker["verdict"], marker["allow_push"]) == ("CLEAN", True)


@pytest.mark.parametrize("severity", blocking())
def test_fr_721_each_blocking_severity_blocked(tmp_path: Path, severity: str) -> None:
    """FR-721: every severity in top-level block_on gives BLOCKED, allow_push false."""
    run(tmp_path, write_findings(tmp_path, finding(severity)))
    marker = read_marker(tmp_path)
    assert (marker["verdict"], marker["allow_push"]) == ("BLOCKED", False)


@pytest.mark.parametrize("severity", non_blocking())
def test_fr_721_non_blocking_severity_clean(tmp_path: Path, severity: str) -> None:
    """FR-721 negative: a severity outside block_on gives CLEAN, allow_push true."""
    run(tmp_path, write_findings(tmp_path, finding(severity)))
    marker = read_marker(tmp_path)
    assert (marker["verdict"], marker["allow_push"]) == ("CLEAN", True)


def test_fr_721_marker_has_exact_fields(tmp_path: Path) -> None:
    """FR-721: the marker holds sha, verdict, allow_push and an ISO reviewed_at."""
    run(tmp_path, write_findings(tmp_path))
    marker = read_marker(tmp_path)
    assert set(marker) == {"sha", "verdict", "allow_push", "reviewed_at"}
    assert isinstance(marker["reviewed_at"], str)
    datetime.fromisoformat(marker["reviewed_at"])


def test_fr_721_marker_keyed_by_head_sha(tmp_path: Path) -> None:
    """FR-721: the file name is the HEAD sha, so a new commit needs a new review."""
    other = "e" * 40
    run(tmp_path, write_findings(tmp_path), git=FakeGit(other))
    assert marker_path(tmp_path / "repo", other).is_file()
    assert not marker_path(tmp_path / "repo", HEAD_SHA).exists()


def test_fr_721_rerun_overwrites_marker(tmp_path: Path) -> None:
    """FR-721 edge: a second review of the same commit replaces the first marker."""
    run(tmp_path, write_findings(tmp_path))
    assert read_marker(tmp_path)["allow_push"] is True
    run(tmp_path, write_findings(tmp_path, finding(blocking()[0])))
    assert read_marker(tmp_path)["allow_push"] is False


@pytest.mark.parametrize("raw", ["not json at all", "", '{"findings": "nope"}', "[]",
                                 '{"findings": [{"severity": "P9"}]}'])
def test_ac_721_1_invalid_findings_exit_2_no_file(tmp_path: Path, raw: str) -> None:
    """AC-721-1: invalid findings JSON (bad syntax, empty, wrong shape) exits 2 and writes no marker."""
    assert run(tmp_path, write_findings(tmp_path, raw=raw)) == 2
    reviewed = tmp_path / "repo" / ".deliver" / "reviewed"
    assert not reviewed.exists() or list(reviewed.iterdir()) == []


def test_ac_721_1_invalid_findings_keeps_old_marker(tmp_path: Path) -> None:
    """AC-721-1 edge: a failed run does not overwrite an earlier marker for the same commit."""
    run(tmp_path, write_findings(tmp_path, finding(blocking()[0])))
    before = marker_path(tmp_path / "repo").read_text(encoding="utf-8")
    assert run(tmp_path, write_findings(tmp_path, raw="not json")) == 2
    assert marker_path(tmp_path / "repo").read_text(encoding="utf-8") == before
