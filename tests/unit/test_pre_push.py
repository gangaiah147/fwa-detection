"""Tests for tools/pre_push.py, the git pre-push hook body (spec 007-pre-push-review, FR-711 to FR-714).

Acceptance criteria: AC-711-1, AC-712-1, AC-713-1, AC-714-1.

Written before the implementation (Constitution Article VII). Until task T704 adds tools/pre_push.py this module
fails at import with ModuleNotFoundError, which is expected.

No git history and no LLM: git goes through a fake runner and the local review through a fake `review` callable
that records the ranges it gets and returns a ci_review exit code. Shas are synthetic. The pre_push settings come
from the real .claude/deliver.json copied to tmp_path; when the real file has no `pre_push` object yet, the
documented default from the T703 interface is added to the copy.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pre_push
import pytest

ROOT = Path(__file__).resolve().parents[2]
REAL_CONFIG_PATH = ROOT / ".claude" / "deliver.json"

PRE_PUSH_FALLBACK: dict[str, Any] = {"block_on": ["P0", "P1"], "on_error": "warn", "max_diff_chars": 8000,
                                     "truncation_severity": "P2", "default_base": "origin/main"}

ZERO = "0" * 40
LOCAL_SHA = "a" * 40
REMOTE_SHA = "b" * 40
MERGE_BASE = "c" * 40
OTHER_LOCAL_SHA = "d" * 40
OTHER_REMOTE_SHA = "e" * 40
LOCAL_REF = "refs/heads/feat-synthetic"
REMOTE_REF = "refs/heads/feat-synthetic"
HOOK_ARGV = ["origin", "https://example.invalid/example-org/example-repo.git"]

EXIT_CLEAN, EXIT_BAD_INPUT, EXIT_BLOCKED, EXIT_LLM_ERROR = 0, 2, 3, 5


# ---------------------------------------------------------------------------------------------------------------
# Builders and fakes
# ---------------------------------------------------------------------------------------------------------------


def real_config() -> dict[str, Any]:
    with open(REAL_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def base_pre_push() -> dict[str, Any]:
    """The real pre_push object; any key it lacks yet (for example truncation_severity) comes from the fallback."""
    return {**PRE_PUSH_FALLBACK, **real_config().get("pre_push", {})}


def write_config(tmp_path: Path, pre_push_overrides: dict[str, Any] | None = None) -> Path:
    data = real_config()
    data["pre_push"] = {**base_pre_push(), **(pre_push_overrides or {})}
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def line(local_sha: str = LOCAL_SHA, remote_sha: str = REMOTE_SHA, local_ref: str = LOCAL_REF,
         remote_ref: str = REMOTE_REF) -> str:
    return f"{local_ref} {local_sha} {remote_ref} {remote_sha}\n"


def write_marker(root: Path, sha: str, allow_push: Any, raw: str | None = None) -> Path:
    folder = root / ".deliver" / "reviewed"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{sha}.json"
    text = raw if raw is not None else json.dumps(
        {"sha": sha, "verdict": "CLEAN" if allow_push else "BLOCKED", "allow_push": allow_push,
         "reviewed_at": "2026-01-01T00:00:00+00:00"})
    path.write_text(text, encoding="utf-8")
    return path


class FakeGit:
    """Answers `git merge-base` with a fixed synthetic sha; records every call."""

    def __init__(self, merge_base: str = MERGE_BASE) -> None:
        self.merge_base = merge_base
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str], *rest: Any, **kwargs: Any) -> str:
        self.calls.append(list(args))
        if args and args[0] == "merge-base":
            return self.merge_base + "\n"
        return ""


class FakeReview:
    """Stands in for the local review; returns a ci_review exit code per call (a fixed code or a per-range map)."""

    def __init__(self, code: int = EXIT_CLEAN, by_range: dict[str, int] | None = None) -> None:
        self.code = code
        self.by_range = by_range or {}
        self.ranges: list[str] = []

    def __call__(self, rng: str) -> int:
        self.ranges.append(rng)
        return self.by_range.get(rng, self.code)


def run_hook(tmp_path: Path, stdin: str, review: Callable[[str], int], *, git: FakeGit | None = None,
             config_path: Path | None = None) -> int:
    return pre_push.main(list(HOOK_ARGV), stdin=stdin, root=tmp_path,
                         config_path=config_path or write_config(tmp_path),
                         git_runner=git or FakeGit(), review=review)


# ---------------------------------------------------------------------------------------------------------------
# parse_refs and review_range (FR-712)
# ---------------------------------------------------------------------------------------------------------------


def test_fr_712_zero_sha_constant() -> None:
    """FR-712: ZERO_SHA is forty zeros."""
    assert pre_push.ZERO_SHA == ZERO


def test_fr_712_parse_refs_reads_each_field() -> None:
    """FR-712: each stdin line is <local ref> <local sha> <remote ref> <remote sha>."""
    refs = pre_push.parse_refs(line())
    assert refs == [pre_push.RefUpdate(LOCAL_REF, LOCAL_SHA, REMOTE_REF, REMOTE_SHA)]
    r = refs[0]
    assert (r.local_ref, r.local_sha, r.remote_ref, r.remote_sha) == (LOCAL_REF, LOCAL_SHA, REMOTE_REF, REMOTE_SHA)


def test_fr_712_parse_refs_multiple_lines_and_blank_lines() -> None:
    """FR-712: several lines give several updates in order; blank lines are ignored."""
    text = "\n" + line() + "\n   \n" + line(OTHER_LOCAL_SHA, OTHER_REMOTE_SHA, "refs/heads/x", "refs/heads/x")
    refs = pre_push.parse_refs(text)
    assert [r.local_sha for r in refs] == [LOCAL_SHA, OTHER_LOCAL_SHA]


def test_fr_712_parse_refs_empty_input() -> None:
    """FR-712 edge: empty stdin gives no updates."""
    assert pre_push.parse_refs("") == []


def test_ac_712_1_review_range_delete_is_none() -> None:
    """AC-712-1: a delete (local sha all zeros) has no range to review."""
    git = FakeGit()
    update = pre_push.RefUpdate("(delete)", ZERO, REMOTE_REF, REMOTE_SHA)
    assert pre_push.review_range(update, base_pre_push()["default_base"], git) is None
    assert git.calls == []


def test_ac_712_1_review_range_new_branch_uses_merge_base() -> None:
    """AC-712-1: a new remote branch (remote sha zeros) reviews merge-base(default_base, local)..local."""
    default_base = base_pre_push()["default_base"]
    git = FakeGit()
    update = pre_push.RefUpdate(LOCAL_REF, LOCAL_SHA, REMOTE_REF, ZERO)
    assert pre_push.review_range(update, default_base, git) == f"{MERGE_BASE}..{LOCAL_SHA}"
    assert ["merge-base", default_base, LOCAL_SHA] in git.calls


def test_ac_712_1_review_range_update_is_remote_dot_dot_local() -> None:
    """AC-712-1: an update line reviews remote..local and runs no merge-base."""
    git = FakeGit()
    update = pre_push.RefUpdate(LOCAL_REF, LOCAL_SHA, REMOTE_REF, REMOTE_SHA)
    assert pre_push.review_range(update, base_pre_push()["default_base"], git) == f"{REMOTE_SHA}..{LOCAL_SHA}"
    assert not any(c and c[0] == "merge-base" for c in git.calls)


# ---------------------------------------------------------------------------------------------------------------
# main: ranges (AC-712-1)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_712_1_delete_line_runs_no_review(tmp_path: Path) -> None:
    """AC-712-1: stdin with a delete line runs no review and allows the push."""
    review = FakeReview(EXIT_BLOCKED)
    assert run_hook(tmp_path, line(local_sha=ZERO, local_ref="(delete)"), review) == 0
    assert review.ranges == []


def test_ac_712_1_new_branch_reviews_merge_base_range(tmp_path: Path) -> None:
    """AC-712-1: a new-branch line reviews merge-base..local, with default_base from config."""
    review = FakeReview()
    git = FakeGit()
    assert run_hook(tmp_path, line(remote_sha=ZERO), review, git=git) == 0
    assert review.ranges == [f"{MERGE_BASE}..{LOCAL_SHA}"]
    assert ["merge-base", base_pre_push()["default_base"], LOCAL_SHA] in git.calls


def test_ac_712_1_update_line_reviews_remote_range(tmp_path: Path) -> None:
    """AC-712-1: an update line reviews remote..local."""
    review = FakeReview()
    assert run_hook(tmp_path, line(), review) == 0
    assert review.ranges == [f"{REMOTE_SHA}..{LOCAL_SHA}"]


def test_fr_712_empty_stdin_allows_push(tmp_path: Path) -> None:
    """FR-712 edge: empty stdin reviews nothing and exits 0."""
    review = FakeReview(EXIT_BLOCKED)
    assert run_hook(tmp_path, "", review) == 0
    assert review.ranges == []


def test_fr_712_several_lines_each_reviewed(tmp_path: Path) -> None:
    """FR-712: every pushed ref in one push gets its own review."""
    review = FakeReview()
    stdin = line() + line(OTHER_LOCAL_SHA, OTHER_REMOTE_SHA, "refs/heads/y", "refs/heads/y")
    assert run_hook(tmp_path, stdin, review) == 0
    assert sorted(review.ranges) == sorted([f"{REMOTE_SHA}..{LOCAL_SHA}", f"{OTHER_REMOTE_SHA}..{OTHER_LOCAL_SHA}"])


def test_fr_714_one_blocked_ref_of_several_stops_push(tmp_path: Path) -> None:
    """FR-714: if any pushed ref's review is blocked, the push stops."""
    clean_range = f"{REMOTE_SHA}..{LOCAL_SHA}"
    blocked_range = f"{OTHER_REMOTE_SHA}..{OTHER_LOCAL_SHA}"
    review = FakeReview(by_range={clean_range: EXIT_CLEAN, blocked_range: EXIT_BLOCKED})
    stdin = line() + line(OTHER_LOCAL_SHA, OTHER_REMOTE_SHA, "refs/heads/y", "refs/heads/y")
    assert run_hook(tmp_path, stdin, review) == 1


# ---------------------------------------------------------------------------------------------------------------
# Reviewed markers (FR-713, AC-713-1)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_713_1_marker_allow_push_true_skips_review(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-713-1: a marker with allow_push true skips the review, says so, and exits 0."""
    write_marker(tmp_path, LOCAL_SHA, True)
    review = FakeReview(EXIT_BLOCKED)
    assert run_hook(tmp_path, line(), review) == 0
    assert review.ranges == []
    out = capsys.readouterr()
    assert (out.out + out.err).strip(), "the hook must say it skipped the review (FR-713)"


def test_ac_713_1_marker_allow_push_false_runs_review(tmp_path: Path) -> None:
    """AC-713-1: a marker with allow_push false does not skip the review."""
    write_marker(tmp_path, LOCAL_SHA, False)
    review = FakeReview()
    assert run_hook(tmp_path, line(), review) == 0
    assert review.ranges == [f"{REMOTE_SHA}..{LOCAL_SHA}"]


def test_fr_713_marker_for_other_sha_runs_review(tmp_path: Path) -> None:
    """FR-713 negative: a marker for a different commit does not skip this commit's review."""
    write_marker(tmp_path, OTHER_LOCAL_SHA, True)
    review = FakeReview()
    run_hook(tmp_path, line(), review)
    assert review.ranges == [f"{REMOTE_SHA}..{LOCAL_SHA}"]


def test_fr_713_is_reviewed_true_only_with_allow_push_true(tmp_path: Path) -> None:
    """FR-713: is_reviewed is true only for an existing marker with allow_push true."""
    assert pre_push.is_reviewed(tmp_path, LOCAL_SHA) is False
    write_marker(tmp_path, LOCAL_SHA, False)
    assert pre_push.is_reviewed(tmp_path, LOCAL_SHA) is False
    write_marker(tmp_path, LOCAL_SHA, True)
    assert pre_push.is_reviewed(tmp_path, LOCAL_SHA) is True


@pytest.mark.parametrize("raw", ["not json", "{}", '{"allow_push": "true"}', '{"allow_push": 1}', "[]"])
def test_fr_713_is_reviewed_false_for_bad_marker(tmp_path: Path, raw: str) -> None:
    """FR-713 edge: a corrupt marker, or allow_push missing or not the JSON value true, does not count."""
    write_marker(tmp_path, LOCAL_SHA, None, raw=raw)
    assert pre_push.is_reviewed(tmp_path, LOCAL_SHA) is False


def test_fr_713_marker_skip_with_new_branch(tmp_path: Path) -> None:
    """FR-713: the marker skip also applies to a new remote branch."""
    write_marker(tmp_path, LOCAL_SHA, True)
    review = FakeReview(EXIT_BLOCKED)
    assert run_hook(tmp_path, line(remote_sha=ZERO), review) == 0
    assert review.ranges == []


# ---------------------------------------------------------------------------------------------------------------
# Exit mapping (FR-714, AC-714-1)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_714_1_review_clean_allows_push(tmp_path: Path) -> None:
    """AC-714-1 negative: review exit 0 lets the push through (hook exit 0)."""
    assert run_hook(tmp_path, line(), FakeReview(EXIT_CLEAN)) == 0


def test_ac_714_1_review_blocked_stops_push(tmp_path: Path) -> None:
    """AC-714-1: review exit 3 gives hook exit 1."""
    assert run_hook(tmp_path, line(), FakeReview(EXIT_BLOCKED)) == 1


def test_ac_714_1_review_llm_error_warn_allows(tmp_path: Path) -> None:
    """AC-714-1: review exit 5 with on_error 'warn' gives hook exit 0."""
    path = write_config(tmp_path, {"on_error": "warn"})
    assert run_hook(tmp_path, line(), FakeReview(EXIT_LLM_ERROR), config_path=path) == 0


def test_ac_714_1_review_llm_error_warn_prints_warning(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """FR-714: an LLM error under on_error 'warn' prints a warning."""
    path = write_config(tmp_path, {"on_error": "warn"})
    run_hook(tmp_path, line(), FakeReview(EXIT_LLM_ERROR), config_path=path)
    assert capsys.readouterr().err.strip()


def test_ac_714_1_review_llm_error_block_stops(tmp_path: Path) -> None:
    """AC-714-1: review exit 5 with on_error 'block' gives hook exit 1."""
    path = write_config(tmp_path, {"on_error": "block"})
    assert run_hook(tmp_path, line(), FakeReview(EXIT_LLM_ERROR), config_path=path) == 1


@pytest.mark.parametrize("on_error", ["warn", "block"])
def test_ac_714_1_review_bad_input_always_stops(tmp_path: Path, on_error: str) -> None:
    """AC-714-1: review exit 2 gives hook exit 1, whatever on_error says."""
    path = write_config(tmp_path, {"on_error": on_error})
    assert run_hook(tmp_path, line(), FakeReview(EXIT_BAD_INPUT), config_path=path) == 1


def test_ac_714_1_uses_real_on_error(tmp_path: Path) -> None:
    """AC-714-1: with the committed on_error, exit 5 maps to 0 for warn and 1 for block."""
    expected = 0 if base_pre_push()["on_error"] == "warn" else 1
    assert run_hook(tmp_path, line(), FakeReview(EXIT_LLM_ERROR)) == expected


# ---------------------------------------------------------------------------------------------------------------
# Bad config (AC-711-1)
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("override", [{"block_on": ["P9"]}, {"on_error": "ignore"}, {"max_diff_chars": 0},
                                      {"truncation_severity": "P9"}])
def test_ac_711_1_bad_pre_push_config_stops_push(tmp_path: Path, override: dict[str, Any]) -> None:
    """AC-711-1: a bad pre_push object stops the push (hook exit 1) and runs no review."""
    review = FakeReview()
    assert run_hook(tmp_path, line(), review, config_path=write_config(tmp_path, override)) == 1
    assert review.ranges == []


def test_ac_711_1_missing_pre_push_object_stops_push(tmp_path: Path) -> None:
    """AC-711-1: a config with no pre_push object stops the push."""
    data = real_config()
    data.pop("pre_push", None)
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    review = FakeReview()
    assert run_hook(tmp_path, line(), review, config_path=path) == 1
    assert review.ranges == []
