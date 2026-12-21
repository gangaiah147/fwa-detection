"""Tests for tools/ci_review.py local mode (spec 007-pre-push-review, FR-701 to FR-703, FR-711).

Acceptance criteria: AC-701-1, AC-701-2, AC-701-3, AC-711-1.

Written before the implementation (Constitution Article VII). Until task T703 adds `GitError`, `local_patches`,
`PrePushConfig`, `load_pre_push_config` and the `--local` flag, these tests fail; that is expected.

No network and no git history: git goes through an injected fake runner, the LLM through a fake opener and
GitHub through a recording factory that must never be called in local mode. All inputs are synthetic: made-up
paths, finding text and a made-up API key that is not a real secret. Severities, limits and the API key env var
are read from config (the real .claude/deliver.json copied to tmp_path), never copied into the test. When the real
file has no `pre_push` object yet, the documented default object from the T703 interface is added to the copy.
"""

from __future__ import annotations

import json
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self

import ci_review
import post_review as pr_mod
import pytest

ROOT = Path(__file__).resolve().parents[2]
REAL_CONFIG_PATH = ROOT / ".claude" / "deliver.json"

SYNTHETIC_KEY = "synthetic-test-key-NOT-A-SECRET-0123456789"
USER_PREFIX = "Review this pull request diff:\n\n"
BASE_SHA = "a" * 40
HEAD_SHA = "b" * 40
RANGE = f"{BASE_SHA}..{HEAD_SHA}"

# Used only when the real deliver.json has no pre_push object yet (interface agreed for T703).
PRE_PUSH_FALLBACK: dict[str, Any] = {"block_on": ["P0", "P1"], "on_error": "warn", "max_diff_chars": 8000,
                                     "truncation_severity": "P2", "default_base": "origin/main"}

SRC_FILE = "src/a.py"
OTHER_FILE = "tools/b.py"
DATA_FILE = "data/x.csv"

SRC_PATCH = (
    "@@ -10,4 +10,5 @@ class ExampleStep:\n"
    "     def apply(self, rows):\n"
    "-        seen = set()\n"
    "+        seen: set[str] = set()\n"
    "+        window = self.config[\"window_days\"]\n"
    "         for row in rows:\n"
    "             key = row.key()"
)
OTHER_PATCH = "@@ -1,2 +1,3 @@\n import sys\n+import os\n print(sys.argv)"
DATA_PATCH = "@@ -0,0 +1,2 @@\n+claim_id,amount\n+SYN-0001,100.00"

SKILL_TEXT = "---\nname: synthetic-skill\n---\n\n## Best practices\n\n- Synthetic skill rule.\n"
CLAUDE_MD_TEXT = "# Synthetic\n\n## Hard rules\n- Synthetic hard rule alpha.\n\n## Agents\n- Not a rule.\n"


# ---------------------------------------------------------------------------------------------------------------
# Config and builders
# ---------------------------------------------------------------------------------------------------------------


def real_config() -> dict[str, Any]:
    with open(REAL_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def base_pre_push() -> dict[str, Any]:
    """The real pre_push object; any key it lacks yet (for example truncation_severity) comes from the fallback."""
    return {**PRE_PUSH_FALLBACK, **real_config().get("pre_push", {})}


def write_config(tmp_path: Path, pre_push_overrides: dict[str, Any] | None = None,
                 ci_overrides: dict[str, Any] | None = None, **overrides: Any) -> Path:
    data = real_config()
    data["pre_push"] = {**base_pre_push(), **(pre_push_overrides or {})}
    data["ci_review"] = {**data["ci_review"], **(ci_overrides or {})}
    data.update(overrides)
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def write_inputs(tmp_path: Path) -> tuple[Path, Path]:
    skill = tmp_path / "SKILL.md"
    claude = tmp_path / "CLAUDE.md"
    skill.write_text(SKILL_TEXT, encoding="utf-8")
    claude.write_text(CLAUDE_MD_TEXT, encoding="utf-8")
    return skill, claude


def key_env(value: str = SYNTHETIC_KEY) -> dict[str, str]:
    return {real_config()["ci_review"]["api_key_env"]: value}


def pp_blocking() -> list[str]:
    return [s for s in pr_mod.SEVERITIES if s in base_pre_push()["block_on"]]


def pp_non_blocking() -> list[str]:
    return [s for s in pr_mod.SEVERITIES if s not in base_pre_push()["block_on"]]


def file_diff(path: str, patch: str, *, old: str | None = None) -> str:
    old = old or path
    return (f"diff --git a/{old} b/{path}\n"
            f"index 1111111..2222222 100644\n"
            f"--- a/{old}\n"
            f"+++ b/{path}\n"
            f"{patch}\n")


def finding(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "severity": "P3",
        "title": "Synthetic finding title",
        "file": SRC_FILE,
        "line": 11,
        "what": "Synthetic description of the defect.",
        "defect_lines": ["seen: set[str] = set()"],
        "fix": "Synthetic suggested fix.",
    }
    base.update(overrides)
    return base


def fenced_reply(*items: dict[str, Any]) -> str:
    return "Review.\n\n```json\n" + json.dumps({"findings": list(items)}) + "\n```\n"


def exit_code(fn: Callable[[], int]) -> int:
    """Return main's exit code, whether it returns it or argparse raises SystemExit."""
    try:
        return fn()
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2


# ---------------------------------------------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def read(self) -> bytes:
        return self.body


class FakeOpener:
    def __init__(self, reply: str | None = None, *, exc: BaseException | None = None) -> None:
        self.reply = reply
        self.exc = exc
        self.calls: list[tuple[Any, Any]] = []

    def __call__(self, request: Any, timeout: Any = None, **kwargs: Any) -> FakeResponse:
        self.calls.append((request, timeout))
        if self.exc is not None:
            raise self.exc
        return FakeResponse(json.dumps({"choices": [{"message": {"role": "assistant", "content": self.reply}}]})
                            .encode("utf-8"))

    def user_content(self) -> str:
        assert len(self.calls) == 1, f"expected one LLM call, got {len(self.calls)}"
        body = json.loads(self.calls[0][0].data)
        return next(m for m in body["messages"] if m["role"] == "user")["content"]


class FakeGit:
    """Stands in for ci_review.GitRunner. Answers `git diff` with a fixed text; can fail on demand."""

    def __init__(self, diff_text: str = "", fail: bool = False) -> None:
        self.diff_text = diff_text
        self.fail = fail
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str], *rest: Any, **kwargs: Any) -> str:
        self.calls.append(list(args))
        if self.fail:
            raise ci_review.GitError("synthetic git failure")
        if args and args[0] == "diff":
            return self.diff_text
        return ""

    def diff_calls(self) -> list[list[str]]:
        return [a for a in self.calls if a and a[0] == "diff"]


class NoGitHub:
    """A github_factory that records any use; local mode must never call it (FR-702)."""

    def __init__(self) -> None:
        self.repos: list[str] = []

    def __call__(self, repo: str) -> Any:
        self.repos.append(repo)
        raise AssertionError("local mode must not create a GitHub client")


def run_local(tmp_path: Path, git: FakeGit, opener: FakeOpener, *extra: str, config_path: Path | None = None,
              env: dict[str, str] | None = None, factory: NoGitHub | None = None,
              range_args: tuple[str, ...] | None = None) -> int:
    config_path = config_path or write_config(tmp_path)
    skill, claude = write_inputs(tmp_path)
    argv = ["--local", *(range_args if range_args is not None else ("--range", RANGE)),
            "--config", str(config_path), "--skill", str(skill), "--claude-md", str(claude), *extra]
    return exit_code(lambda: ci_review.main(argv, github_factory=factory or NoGitHub(), opener=opener,
                                            env=key_env() if env is None else env, git_runner=git))


# ---------------------------------------------------------------------------------------------------------------
# New public names
# ---------------------------------------------------------------------------------------------------------------


def test_fr_703_git_error_is_runtime_error() -> None:
    """FR-703: a failed git command raises ci_review.GitError, a RuntimeError."""
    assert issubclass(ci_review.GitError, RuntimeError)


def test_fr_701_default_git_runner_exists() -> None:
    """FR-701: ci_review exposes a default subprocess git runner, run_git."""
    assert callable(ci_review.run_git)


# ---------------------------------------------------------------------------------------------------------------
# local_patches (FR-701)
# ---------------------------------------------------------------------------------------------------------------


def test_fr_701_local_patches_runs_git_diff_with_range() -> None:
    """FR-701: local_patches calls git diff --no-color --no-ext-diff <range>."""
    git = FakeGit(file_diff(SRC_FILE, SRC_PATCH))
    ci_review.local_patches(RANGE, git)
    assert git.calls == [["diff", "--no-color", "--no-ext-diff", RANGE]]


def test_fr_701_local_patches_splits_files_from_first_hunk() -> None:
    """FR-701: each file is keyed by its b-path; the value starts at the first @@ line."""
    git = FakeGit(file_diff(SRC_FILE, SRC_PATCH) + file_diff(OTHER_FILE, OTHER_PATCH))
    patches = ci_review.local_patches(RANGE, git)
    assert list(patches) == [SRC_FILE, OTHER_FILE]
    assert patches[SRC_FILE].startswith("@@")
    assert patches[SRC_FILE].rstrip("\n") == SRC_PATCH
    assert patches[OTHER_FILE].rstrip("\n") == OTHER_PATCH
    assert "diff --git" not in patches[SRC_FILE]
    assert "+++ b/" not in patches[SRC_FILE]


def test_fr_701_local_patches_rename_with_changes_keyed_by_new_path() -> None:
    """FR-701: a renamed file with changes is keyed by its b-path (new name)."""
    text = ("diff --git a/src/old_name.py b/src/new_name.py\n"
            "similarity index 90%\n"
            "rename from src/old_name.py\n"
            "rename to src/new_name.py\n"
            "index 1111111..2222222 100644\n"
            "--- a/src/old_name.py\n"
            "+++ b/src/new_name.py\n"
            f"{OTHER_PATCH}\n")
    patches = ci_review.local_patches(RANGE, FakeGit(text))
    assert list(patches) == ["src/new_name.py"]
    assert patches["src/new_name.py"].rstrip("\n") == OTHER_PATCH


def test_fr_701_local_patches_omits_binary_and_pure_rename() -> None:
    """FR-701: files with no @@ hunk (binary, pure rename) are left out."""
    text = ("diff --git a/docs/diagram.png b/docs/diagram.png\n"
            "index 1111111..2222222 100644\n"
            "Binary files a/docs/diagram.png and b/docs/diagram.png differ\n"
            "diff --git a/docs/a.md b/docs/b.md\n"
            "similarity index 100%\n"
            "rename from docs/a.md\n"
            "rename to docs/b.md\n"
            + file_diff(SRC_FILE, SRC_PATCH))
    patches = ci_review.local_patches(RANGE, FakeGit(text))
    assert list(patches) == [SRC_FILE]


def test_fr_701_local_patches_empty_diff_is_empty_dict() -> None:
    """FR-701 edge: an empty diff gives no patches."""
    assert ci_review.local_patches(RANGE, FakeGit("")) == {}


def test_fr_703_local_patches_propagates_git_error() -> None:
    """FR-703: a failing git diff raises GitError from local_patches."""
    with pytest.raises(ci_review.GitError):
        ci_review.local_patches(RANGE, FakeGit(fail=True))


# ---------------------------------------------------------------------------------------------------------------
# pre_push config (FR-711, AC-711-1)
# ---------------------------------------------------------------------------------------------------------------


def test_fr_711_real_config_has_valid_pre_push() -> None:
    """FR-711: the committed .claude/deliver.json has a pre_push object that loads."""
    assert "pre_push" in real_config()
    cfg = ci_review.load_pre_push_config(REAL_CONFIG_PATH)
    raw = real_config()["pre_push"]
    assert set(cfg.block_on) == set(raw["block_on"])
    assert cfg.on_error == raw["on_error"]
    assert cfg.max_diff_chars == raw["max_diff_chars"]
    assert cfg.truncation_severity == raw["truncation_severity"]
    assert cfg.default_base == raw["default_base"]


def test_fr_711_real_config_truncation_severity_does_not_block() -> None:
    """FR-703 / FR-711 / AC-711-1: the committed pre_push.truncation_severity is a severity outside pre_push.block_on,
    so a large diff alone warns and doesn't stop a push."""
    raw = real_config()["pre_push"]
    assert raw["truncation_severity"] in pr_mod.SEVERITIES
    assert raw["truncation_severity"] not in raw["block_on"]


def test_fr_711_load_pre_push_config_reads_every_field(tmp_path: Path) -> None:
    """FR-711: load_pre_push_config returns block_on, on_error, max_diff_chars, truncation_severity, default_base."""
    raw = base_pre_push()
    cfg = ci_review.load_pre_push_config(write_config(tmp_path))
    assert isinstance(cfg, ci_review.PrePushConfig)
    assert isinstance(cfg.block_on, tuple)
    assert set(cfg.block_on) == set(raw["block_on"])
    assert cfg.on_error == raw["on_error"]
    assert cfg.max_diff_chars == raw["max_diff_chars"]
    assert cfg.truncation_severity == raw["truncation_severity"]
    assert cfg.default_base == raw["default_base"]


@pytest.mark.parametrize("severity", list(pr_mod.SEVERITIES))
def test_ac_711_1_each_truncation_severity_accepted(tmp_path: Path, severity: str) -> None:
    """AC-711-1: truncation_severity may be any of P0 to P3."""
    cfg = ci_review.load_pre_push_config(write_config(tmp_path, {"truncation_severity": severity}))
    assert cfg.truncation_severity == severity


@pytest.mark.parametrize("severity", ["P9", "", "p2", "P", 2, None, ["P2"]])
def test_ac_711_1_unknown_truncation_severity_rejected(tmp_path: Path, severity: Any) -> None:
    """AC-711-1: an unknown truncation_severity is bad input."""
    with pytest.raises(pr_mod.InputError):
        ci_review.load_pre_push_config(write_config(tmp_path, {"truncation_severity": severity}))


def test_ac_711_1_unknown_truncation_severity_local_mode_exit_2(tmp_path: Path) -> None:
    """AC-711-1: local mode with an unknown pre_push.truncation_severity exits 2 and calls no LLM."""
    opener = FakeOpener(fenced_reply())
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), opener,
                     config_path=write_config(tmp_path, {"truncation_severity": "P9"}))
    assert code == 2
    assert opener.calls == []


@pytest.mark.parametrize("on_error", ["warn", "block"])
def test_ac_711_1_on_error_warn_and_block_accepted(tmp_path: Path, on_error: str) -> None:
    """AC-711-1: on_error 'warn' and 'block' are both valid."""
    cfg = ci_review.load_pre_push_config(write_config(tmp_path, {"on_error": on_error}))
    assert cfg.on_error == on_error


def test_ac_711_1_unknown_severity_rejected(tmp_path: Path) -> None:
    """AC-711-1: a block_on with an unknown severity is bad input."""
    with pytest.raises(pr_mod.InputError):
        ci_review.load_pre_push_config(write_config(tmp_path, {"block_on": ["P0", "P9"]}))


@pytest.mark.parametrize("on_error", ["ignore", "", "WARN", 1])
def test_ac_711_1_bad_on_error_rejected(tmp_path: Path, on_error: Any) -> None:
    """AC-711-1: an on_error other than 'warn' or 'block' is bad input."""
    with pytest.raises(pr_mod.InputError):
        ci_review.load_pre_push_config(write_config(tmp_path, {"on_error": on_error}))


@pytest.mark.parametrize("value", [0, -1])
def test_ac_711_1_max_diff_chars_below_one_rejected(tmp_path: Path, value: int) -> None:
    """AC-711-1: max_diff_chars below 1 is bad input (0 is just below the minimum)."""
    with pytest.raises(pr_mod.InputError):
        ci_review.load_pre_push_config(write_config(tmp_path, {"max_diff_chars": value}))


def test_ac_711_1_max_diff_chars_exactly_one_accepted(tmp_path: Path) -> None:
    """AC-711-1 edge: max_diff_chars of exactly 1 (the minimum) is accepted."""
    cfg = ci_review.load_pre_push_config(write_config(tmp_path, {"max_diff_chars": 1}))
    assert cfg.max_diff_chars == 1


def test_fr_711_missing_pre_push_object_rejected(tmp_path: Path) -> None:
    """FR-711: a config with no pre_push object is bad input."""
    data = real_config()
    data.pop("pre_push", None)
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(pr_mod.InputError):
        ci_review.load_pre_push_config(path)


def test_fr_711_pre_push_not_object_rejected(tmp_path: Path) -> None:
    """FR-711: a pre_push value that is not an object is bad input."""
    path = write_config(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["pre_push"] = ["P0"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(pr_mod.InputError):
        ci_review.load_pre_push_config(path)


@pytest.mark.parametrize("field", sorted(PRE_PUSH_FALLBACK))
def test_fr_711_each_missing_pre_push_field_rejected(tmp_path: Path, field: str) -> None:
    """FR-711: every pre_push field is required."""
    path = write_config(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["pre_push"][field]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(pr_mod.InputError):
        ci_review.load_pre_push_config(path)


def test_ac_711_1_bad_pre_push_in_local_mode_exit_2(tmp_path: Path) -> None:
    """AC-711-1: local mode with a bad pre_push object exits 2 and calls no LLM."""
    opener = FakeOpener(fenced_reply())
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), opener,
                     config_path=write_config(tmp_path, {"on_error": "ignore"}))
    assert code == 2
    assert opener.calls == []


# ---------------------------------------------------------------------------------------------------------------
# main --local (AC-701-1)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_701_1_clean_findings_exit_0_no_github(tmp_path: Path) -> None:
    """AC-701-1: --local --range A..B with {"findings": []} returns 0 and makes no GitHub call."""
    factory = NoGitHub()
    opener = FakeOpener(fenced_reply())
    git = FakeGit(file_diff(SRC_FILE, SRC_PATCH))
    assert run_local(tmp_path, git, opener, factory=factory) == 0
    assert factory.repos == []
    assert len(opener.calls) == 1
    assert git.diff_calls() and RANGE in git.diff_calls()[0]


def test_ac_701_1_p1_finding_exit_3_no_github(tmp_path: Path) -> None:
    """AC-701-1: a P1 finding returns 3 (P1 is in pre_push.block_on) and makes no GitHub call."""
    assert "P1" in base_pre_push()["block_on"], "AC-701-1 assumes P1 blocks in pre_push.block_on"
    factory = NoGitHub()
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)),
                     FakeOpener(fenced_reply(finding(severity="P1"))), factory=factory)
    assert code == 3
    assert factory.repos == []


@pytest.mark.parametrize("severity", pp_blocking())
def test_fr_703_each_blocking_severity_exit_3(tmp_path: Path, severity: str) -> None:
    """FR-703: any severity in pre_push.block_on blocks (exit 3)."""
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)),
                     FakeOpener(fenced_reply(finding(severity=severity))))
    assert code == 3


@pytest.mark.parametrize("severity", pp_non_blocking())
def test_fr_703_non_blocking_severity_exit_0(tmp_path: Path, severity: str) -> None:
    """FR-703 negative: a severity outside pre_push.block_on does not block (exit 0)."""
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)),
                     FakeOpener(fenced_reply(finding(severity=severity))))
    assert code == 0


def test_fr_703_uses_pre_push_block_on_not_top_level(tmp_path: Path) -> None:
    """FR-703: local mode blocks by pre_push.block_on, not the top-level block_on."""
    sev_top_only, sev_pp = "P2", "P0"
    path = write_config(tmp_path, {"block_on": [sev_pp]}, block_on=[sev_pp, sev_top_only])
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)),
                     FakeOpener(fenced_reply(finding(severity=sev_top_only))), config_path=path)
    assert code == 0


def test_fr_703_uses_pre_push_max_diff_chars(tmp_path: Path) -> None:
    """FR-703: the prompt diff is cut at pre_push.max_diff_chars, not ci_review.max_diff_chars."""
    pp_max = 40
    path = write_config(tmp_path, {"max_diff_chars": pp_max}, {"max_diff_chars": 1_000_000})
    opener = FakeOpener(fenced_reply())
    run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH) + file_diff(OTHER_FILE, OTHER_PATCH)),
              opener, config_path=path)
    content = opener.user_content()
    assert content.startswith(USER_PREFIX)
    assert len(content) - len(USER_PREFIX) <= pp_max


def test_fr_703_truncation_adds_finding_with_configured_severity(tmp_path: Path,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    """FR-703: a cut diff adds the truncation finding at pre_push.truncation_severity."""
    trunc_sev = base_pre_push()["truncation_severity"]
    path = write_config(tmp_path, {"max_diff_chars": 40})
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH) + file_diff(OTHER_FILE, OTHER_PATCH)),
                     FakeOpener(fenced_reply()), config_path=path)
    err = capsys.readouterr().err
    assert "truncated" in err.lower()
    assert trunc_sev in err
    assert code == (3 if trunc_sev in base_pre_push()["block_on"] else 0)


def test_fr_703_truncation_uses_pre_push_not_ci_review_severity(tmp_path: Path,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """FR-703: the truncation finding takes pre_push.truncation_severity; ci_review.truncation_severity is ignored.
    A non-blocking pre_push severity with a blocking ci_review severity gives exit 0."""
    pp_sev, ci_sev = pp_non_blocking()[0], pp_blocking()[0]
    path = write_config(tmp_path, {"max_diff_chars": 40, "truncation_severity": pp_sev},
                        {"truncation_severity": ci_sev})
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH) + file_diff(OTHER_FILE, OTHER_PATCH)),
                     FakeOpener(fenced_reply()), config_path=path)
    err = capsys.readouterr().err
    assert code == 0
    assert "truncated" in err.lower()
    assert pp_sev in err


def test_fr_703_blocking_truncation_severity_exit_3(tmp_path: Path) -> None:
    """FR-703: when pre_push.truncation_severity is in pre_push.block_on, a cut diff alone blocks (exit 3),
    even when ci_review.truncation_severity would not block."""
    pp_sev, ci_sev = pp_blocking()[0], pp_non_blocking()[0]
    path = write_config(tmp_path, {"max_diff_chars": 40, "truncation_severity": pp_sev},
                        {"truncation_severity": ci_sev})
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH) + file_diff(OTHER_FILE, OTHER_PATCH)),
                     FakeOpener(fenced_reply()), config_path=path)
    assert code == 3


def test_ac_711_1_committed_config_cut_diff_clean_exit_0(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-711-1: with the committed .claude/deliver.json unchanged, a diff longer than pre_push.max_diff_chars and an
    LLM reply of {"findings": []} returns 0; the truncation finding is reported at pre_push.truncation_severity."""
    raw = real_config()["pre_push"]
    added = "".join(f"+        value_{i} = self.config[\"synthetic_key_{i}\"]\n" for i in range(400))
    patch = f"@@ -1,1 +1,{400 + 1} @@\n def synthetic():\n{added}".rstrip("\n")
    assert len(patch) > 2 * raw["max_diff_chars"], "fixture diff must exceed the committed max_diff_chars"
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, patch)), FakeOpener(fenced_reply()),
                     config_path=REAL_CONFIG_PATH)
    err = capsys.readouterr().err
    assert code == 0
    assert "truncated" in err.lower()
    assert raw["truncation_severity"] in err


def test_fr_703_diff_within_limit_has_no_truncation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """FR-703 negative: a diff under pre_push.max_diff_chars adds no truncation finding."""
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), FakeOpener(fenced_reply()))
    assert code == 0
    assert "truncated" not in capsys.readouterr().err.lower()


def test_fr_702_findings_and_verdict_printed_to_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """FR-702: each finding (severity, file:line, title, fix) and the verdict go to stderr."""
    sev = pp_blocking()[0]
    f = finding(severity=sev, title="Synthetic local title", fix="Synthetic local fix", line=11)
    run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), FakeOpener(fenced_reply(f)))
    err = capsys.readouterr().err
    assert sev in err
    assert f"{SRC_FILE}:11" in err
    assert "Synthetic local title" in err
    assert "Synthetic local fix" in err
    assert "BLOCKED" in err


def test_fr_702_clean_verdict_printed_to_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """FR-702: a clean review prints the CLEAN verdict to stderr."""
    run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), FakeOpener(fenced_reply()))
    assert "CLEAN" in capsys.readouterr().err


def test_fr_701_base_means_three_dot_range(tmp_path: Path) -> None:
    """FR-701: --local --base REF reviews REF...HEAD."""
    ref = base_pre_push()["default_base"]
    git = FakeGit(file_diff(SRC_FILE, SRC_PATCH))
    code = run_local(tmp_path, git, FakeOpener(fenced_reply()), range_args=("--base", ref))
    assert code == 0
    assert git.diff_calls()
    assert f"{ref}...HEAD" in git.diff_calls()[0]


def test_fr_701_excluded_paths_dropped_from_prompt(tmp_path: Path) -> None:
    """FR-701: ci_review.exclude_paths applies in local mode."""
    assert any(p.startswith("data/") for p in real_config()["ci_review"]["exclude_paths"])
    opener = FakeOpener(fenced_reply())
    run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH) + file_diff(DATA_FILE, DATA_PATCH)), opener)
    content = opener.user_content()
    assert SRC_FILE in content
    assert DATA_FILE not in content
    assert "SYN-0001" not in content


def test_fr_703_only_excluded_files_exit_0_no_llm(tmp_path: Path) -> None:
    """FR-703: nothing to review after exclusions exits 0 without calling the LLM."""
    opener = FakeOpener(fenced_reply(finding(severity=pp_blocking()[0])))
    code = run_local(tmp_path, FakeGit(file_diff(DATA_FILE, DATA_PATCH)), opener)
    assert code == 0
    assert opener.calls == []


def test_fr_703_empty_diff_exit_0_no_llm(tmp_path: Path) -> None:
    """FR-703 edge: an empty diff exits 0 without calling the LLM."""
    opener = FakeOpener(fenced_reply(finding(severity=pp_blocking()[0])))
    assert run_local(tmp_path, FakeGit(""), opener) == 0
    assert opener.calls == []


def test_fr_701_same_file_multiple_hunks_numbered(tmp_path: Path) -> None:
    """FR-701: one file with several hunks reaches the prompt with new-side line numbers (same as CI)."""
    patch = SRC_PATCH + "\n@@ -40,2 +41,3 @@\n     def explain(self):\n+        return self.reason\n     pass"
    opener = FakeOpener(fenced_reply())
    run_local(tmp_path, FakeGit(file_diff(SRC_FILE, patch)), opener)
    content = opener.user_content()
    assert "   11 | +        seen: set[str] = set()" in content
    assert "   42 | +        return self.reason" in content


# ---------------------------------------------------------------------------------------------------------------
# Errors (AC-701-2)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_701_2_missing_key_exit_5_no_llm(tmp_path: Path) -> None:
    """AC-701-2: --local without the API key env var (named in config) returns 5 and calls no LLM."""
    opener = FakeOpener(fenced_reply())
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), opener, env={})
    assert code == 5
    assert opener.calls == []


def test_ac_701_2_blank_key_exit_5_no_llm(tmp_path: Path) -> None:
    """AC-701-2 edge: a blank API key counts as missing."""
    opener = FakeOpener(fenced_reply())
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), opener, env=key_env("   "))
    assert code == 5
    assert opener.calls == []


def test_ac_701_2_failing_git_diff_exit_2(tmp_path: Path) -> None:
    """AC-701-2: a failing git diff returns 2 and calls no LLM."""
    opener = FakeOpener(fenced_reply())
    assert run_local(tmp_path, FakeGit(fail=True), opener) == 2
    assert opener.calls == []


def test_fr_703_llm_http_error_exit_5(tmp_path: Path) -> None:
    """FR-703: an LLM error returns 5."""
    opener = FakeOpener(exc=urllib.error.URLError("synthetic network failure"))
    assert run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), opener) == 5


def test_fr_703_llm_reply_without_findings_exit_5(tmp_path: Path) -> None:
    """FR-703: an LLM reply with no findings JSON returns 5."""
    assert run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), FakeOpener("no json here")) == 5


def test_fr_702_key_never_printed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """FR-702: the API key never appears in local-mode output, even on an LLM error."""
    opener = FakeOpener(exc=urllib.error.URLError(f"synthetic failure {SYNTHETIC_KEY}"))
    run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), opener)
    out = capsys.readouterr()
    assert SYNTHETIC_KEY not in out.err
    assert SYNTHETIC_KEY not in out.out


def test_fr_701_local_without_range_or_base_exit_2(tmp_path: Path) -> None:
    """FR-701: --local needs one of --range or --base (bad input, exit 2)."""
    opener = FakeOpener(fenced_reply())
    git = FakeGit(file_diff(SRC_FILE, SRC_PATCH))
    assert run_local(tmp_path, git, opener, range_args=()) == 2
    assert opener.calls == []


def test_fr_701_local_with_both_range_and_base_exit_2(tmp_path: Path) -> None:
    """FR-701: --range and --base together are bad input (exit 2)."""
    opener = FakeOpener(fenced_reply())
    code = run_local(tmp_path, FakeGit(file_diff(SRC_FILE, SRC_PATCH)), opener,
                     range_args=("--range", RANGE, "--base", base_pre_push()["default_base"]))
    assert code == 2
    assert opener.calls == []


# ---------------------------------------------------------------------------------------------------------------
# Without --local (AC-701-3)
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("drop", ["--repo", "--pr"])
def test_ac_701_3_without_local_repo_and_pr_required(tmp_path: Path, drop: str) -> None:
    """AC-701-3: without --local, --repo and --pr are still required (exit 2, no GitHub, no LLM)."""
    config_path = write_config(tmp_path, canonical_repo="example-org/example-repo")
    skill, claude = write_inputs(tmp_path)
    args = {"--repo": "example-org/example-repo", "--pr": "7"}
    args.pop(drop)
    argv = [*(x for kv in args.items() for x in kv), "--config", str(config_path),
            "--skill", str(skill), "--claude-md", str(claude)]
    factory = NoGitHub()
    opener = FakeOpener(fenced_reply())
    git = FakeGit(file_diff(SRC_FILE, SRC_PATCH))
    code = exit_code(lambda: ci_review.main(argv, github_factory=factory, opener=opener, env=key_env(),
                                            git_runner=git))
    assert code == 2
    assert factory.repos == []
    assert opener.calls == []
    assert git.calls == []


def test_ac_701_3_without_local_range_does_not_replace_pr(tmp_path: Path) -> None:
    """AC-701-3 edge: --range without --local does not switch to local mode; --repo/--pr still required."""
    config_path = write_config(tmp_path)
    skill, claude = write_inputs(tmp_path)
    argv = ["--range", RANGE, "--config", str(config_path), "--skill", str(skill), "--claude-md", str(claude)]
    opener = FakeOpener(fenced_reply())
    git = FakeGit(file_diff(SRC_FILE, SRC_PATCH))
    code = exit_code(lambda: ci_review.main(argv, github_factory=NoGitHub(), opener=opener, env=key_env(),
                                            git_runner=git))
    assert code == 2
    assert opener.calls == []
