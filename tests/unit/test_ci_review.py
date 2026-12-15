"""Tests for tools/ci_review.py (spec 005-ci-ai-review, FR-501 to FR-514, AC-501-1 to AC-514-1).

Written before the implementation (Constitution Article VII). Until task T505 adds tools/ci_review.py this module
fails at import with ModuleNotFoundError, which is expected.

No network: the LLM HTTP call goes through an injected fake opener and GitHub through a fake object or the real
post_review.GitHub class with a recording runner. All inputs are synthetic: placeholder repo, made-up file paths
and finding text, and a made-up API key that is not a real secret. The model name comes from config.
Limits, labels, exclusions and blocking severities are read from config (the real .claude/deliver.json copied to
tmp_path), never copied into the test.
"""

from __future__ import annotations

import ast
import http.client
import io
import json
import sys
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self

import ci_review
import post_review as pr_mod
import pytest

ROOT = Path(__file__).resolve().parents[2]
REAL_CONFIG_PATH = ROOT / ".claude" / "deliver.json"
REAL_SKILL_PATH = ROOT / ".claude" / "skills" / "github-code-review" / "SKILL.md"
REAL_CLAUDE_MD = ROOT / "CLAUDE.md"
TOOL_PATH = ROOT / "tools" / "ci_review.py"

REPO = "example-org/example-repo"
PR = 7
SYNTHETIC_KEY = "synthetic-test-key-NOT-A-SECRET-0123456789"
USER_PREFIX = "Review this pull request diff:\n\n"

SRC_FILE = "src/a.py"
DATA_FILE = "data/x.csv"
BINARY_FILE = "docs/diagram.png"

# New-side lines: 10 ctx, 11 add, 12 add, 13 ctx, 14 ctx | 41 ctx, 42 add, 43 ctx, 44 ctx.
SRC_PATCH = (
    "@@ -10,4 +10,5 @@ class ExampleStep:\n"
    "     def apply(self, rows):\n"
    "-        seen = set()\n"
    "+        seen: set[str] = set()\n"
    "+        window = self.config[\"window_days\"]\n"
    "         for row in rows:\n"
    "             key = row.key()\n"
    "@@ -40,3 +41,4 @@ class ExampleStep:\n"
    "     def explain(self):\n"
    "+        return self.reason\n"
    "     # end\n"
    "     pass"
)
SRC_PATCH_NUMBERED = [
    "@@ -10,4 +10,5 @@ class ExampleStep:",
    "   10 |      def apply(self, rows):",
    "      | -        seen = set()",
    "   11 | +        seen: set[str] = set()",
    "   12 | +        window = self.config[\"window_days\"]",
    "   13 |          for row in rows:",
    "   14 |              key = row.key()",
    "@@ -40,3 +41,4 @@ class ExampleStep:",
    "   41 |      def explain(self):",
    "   42 | +        return self.reason",
    "   43 |      # end",
    "   44 |      pass",
]
DATA_PATCH = "@@ -0,0 +1,2 @@\n+claim_id,amount\n+SYN-0001,100.00"

SKILL_TEXT = (
    "---\n"
    "name: synthetic-review-skill\n"
    "description: front matter that must not reach the prompt\n"
    "---\n"
    "\n"
    "## Best practices\n"
    "\n"
    "- Synthetic skill rule: use type hints.\n"
    "\n"
    "---\n"
    "\n"
    "Synthetic text after a horizontal rule.\n"
)
CLAUDE_MD_TEXT = (
    "# Project context: synthetic\n"
    "\n"
    "Intro paragraph that is not a hard rule.\n"
    "\n"
    "## Hard rules\n"
    "- Synthetic hard rule alpha: synthetic data only.\n"
    "\n"
    "### Synthetic sub-heading\n"
    "- Synthetic hard rule beta inside a sub-heading.\n"
    "\n"
    "## Agents\n"
    "- Synthetic agent text that must not reach the prompt.\n"
)


# ---------------------------------------------------------------------------------------------------------------
# Config and file builders
# ---------------------------------------------------------------------------------------------------------------


def real_config() -> dict[str, Any]:
    with open(REAL_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def write_config(tmp_path: Path, ci_overrides: dict[str, Any] | None = None, **overrides: Any) -> Path:
    """The real deliver.json, canonical_repo set to the placeholder repo, with optional overrides."""
    data = real_config()
    data["canonical_repo"] = REPO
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


def configs(path: Path) -> tuple[Any, Any]:
    return ci_review.load_ci_config(path)


def blocking(deliver_cfg: Any) -> list[str]:
    return [s for s in pr_mod.SEVERITIES if s in deliver_cfg.block_on]


def non_blocking(deliver_cfg: Any) -> list[str]:
    return [s for s in pr_mod.SEVERITIES if s not in deliver_cfg.block_on]


def finding(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "severity": "P3",
        "title": "Synthetic finding",
        "file": SRC_FILE,
        "line": 11,
        "what": "Synthetic description of the defect.",
        "defect_lines": ["seen: set[str] = set()"],
        "fix": "Synthetic suggested fix.",
    }
    base.update(overrides)
    return base


def fenced_reply(*items: dict[str, Any]) -> str:
    return "Here is my review.\n\n```json\n" + json.dumps({"findings": list(items)}, indent=2) + "\n```\n"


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
    """Stands in for urllib.request.urlopen. Records (request, timeout); returns a chat-completions reply."""

    def __init__(self, reply: str | None = None, *, raw: bytes | None = None, exc: BaseException | None = None) -> None:
        self.reply = reply
        self.raw = raw
        self.exc = exc
        self.calls: list[tuple[Any, Any]] = []

    def __call__(self, request: Any, timeout: Any = None, **kwargs: Any) -> FakeResponse:
        self.calls.append((request, timeout))
        if self.exc is not None:
            raise self.exc
        if self.raw is not None:
            return FakeResponse(self.raw)
        return FakeResponse(json.dumps({"choices": [{"message": {"role": "assistant", "content": self.reply}}]})
                            .encode("utf-8"))

    def only(self) -> tuple[Any, Any]:
        assert len(self.calls) == 1, f"expected one HTTP call, got {len(self.calls)}"
        return self.calls[0]

    def body(self) -> dict[str, Any]:
        return json.loads(self.only()[0].data)

    def user_content(self) -> str:
        return next(m for m in self.body()["messages"] if m["role"] == "user")["content"]


class FakeGitHub:
    """Stands in for post_review.GitHub in ci_review.main; records every method call in order."""

    def __init__(self, repo: str, patches: dict[str, str | None], fail_on: str | None = None) -> None:
        self.repo = repo
        self.patches = patches
        self.fail_on = fail_on
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def _record(self, name: str, args: tuple[Any, ...]) -> None:
        self.calls.append((name, args))
        if self.fail_on == name:
            raise pr_mod.GhError("synthetic gh failure")

    def pr_patches(self, pr: int) -> dict[str, str | None]:
        self._record("pr_patches", (pr,))
        return dict(self.patches)

    def pr_state(self, pr: int) -> tuple[bool, frozenset[str]]:
        self._record("pr_state", (pr,))
        return False, frozenset()

    def post_review(self, pr: int, payload: dict[str, Any]) -> None:
        self._record("post_review", (pr, payload))

    def add_label(self, pr: int, label: str) -> None:
        self._record("add_label", (pr, label))

    def remove_label(self, pr: int, label: str) -> None:
        self._record("remove_label", (pr, label))

    def mark_blocked(self, pr: int, label: str) -> None:
        self._record("mark_blocked", (pr, label))

    def mark_clean(self, pr: int, label: str, reviewers: tuple[str, ...]) -> None:
        self._record("mark_clean", (pr, label, tuple(reviewers)))

    def names(self) -> list[str]:
        return [n for n, _ in self.calls]

    def args_of(self, name: str) -> tuple[Any, ...]:
        matches = [a for n, a in self.calls if n == name]
        assert len(matches) == 1, f"expected one {name} call, got {len(matches)}: {self.names()}"
        return matches[0]


class Factory:
    def __init__(self, patches: dict[str, str | None] | None = None, fail_on: str | None = None) -> None:
        self.patches = patches if patches is not None else {SRC_FILE: SRC_PATCH}
        self.fail_on = fail_on
        self.instances: list[FakeGitHub] = []

    def __call__(self, repo: str) -> FakeGitHub:
        gh = FakeGitHub(repo, self.patches, self.fail_on)
        self.instances.append(gh)
        return gh

    def all_calls(self) -> list[str]:
        return [n for gh in self.instances for n in gh.names()]

    def only(self) -> FakeGitHub:
        assert len(self.instances) == 1, f"expected one GitHub instance, got {len(self.instances)}"
        return self.instances[0]

    def payloads(self) -> list[dict[str, Any]]:
        return [a[1] for gh in self.instances for n, a in gh.calls if n == "post_review"]


GhPredicate = Callable[[list[str]], bool]


def is_view(a: list[str]) -> bool:
    return a[1:3] == ["pr", "view"]


def is_files(a: list[str]) -> bool:
    return any(x.endswith(f"/pulls/{PR}/files") for x in a)


def is_reviews_post(a: list[str]) -> bool:
    return any(x.endswith(f"/pulls/{PR}/reviews") for x in a)


def is_label_create(a: list[str]) -> bool:
    return a[1:3] == ["label", "create"]


def is_add_label(a: list[str]) -> bool:
    return a[1:3] == ["pr", "edit"] and "--add-label" in a


def is_remove_label(a: list[str]) -> bool:
    return a[1:3] == ["pr", "edit"] and "--remove-label" in a


def is_pr_ready(a: list[str]) -> bool:
    return a[1:3] == ["pr", "ready"]


class RecordingRunner:
    """Runner for the real post_review.GitHub: answers the files call and `gh pr view`, records everything."""

    def __init__(self, patches: dict[str, str | None], labels: tuple[str, ...] = ()) -> None:
        self.patches_stdout = "".join(json.dumps({"filename": k, "patch": v}) + "\n" for k, v in patches.items())
        self.labels = labels
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args: list[str], stdin: str | None = None) -> str:
        self.calls.append((list(args), stdin))
        if is_view(args):
            return json.dumps({"isDraft": True, "labels": [{"name": n} for n in self.labels]})
        if is_files(args):
            return self.patches_stdout
        return ""

    def args_list(self) -> list[list[str]]:
        return [a for a, _ in self.calls]

    def index(self, pred: GhPredicate) -> int:
        idx = [i for i, a in enumerate(self.args_list()) if pred(a)]
        assert idx, f"no matching gh call in {self.args_list()}"
        return idx[0]

    def count(self, pred: GhPredicate) -> int:
        return sum(1 for a in self.args_list() if pred(a))


def run_main(tmp_path: Path, factory: Callable[[str], Any], opener: Any, *extra: str,
             config_path: Path | None = None, env: dict[str, str] | None = None, repo: str = REPO,
             skill: Path | None = None, claude_md: Path | None = None) -> int:
    config_path = config_path or write_config(tmp_path)
    default_skill, default_claude = write_inputs(tmp_path)
    if env is None:
        env = {real_config()["ci_review"]["api_key_env"]: SYNTHETIC_KEY}
    argv = ["--repo", repo, "--pr", str(PR), "--config", str(config_path),
            "--skill", str(skill or default_skill), "--claude-md", str(claude_md or default_claude), *extra]
    return ci_review.main(argv, github_factory=factory, opener=opener, env=env)


def key_env(value: str = SYNTHETIC_KEY) -> dict[str, str]:
    return {real_config()["ci_review"]["api_key_env"]: value}


# ---------------------------------------------------------------------------------------------------------------
# Constants and config (FR-509, FR-511)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_509_1_exit_code_constants_match_spec() -> None:
    """AC-509-1 / FR-509: clean 0, bad input 2, blocked 3, gh failure 4, LLM failure 5."""
    assert (ci_review.EXIT_CLEAN, ci_review.EXIT_BAD_INPUT, ci_review.EXIT_BLOCKED,
            ci_review.EXIT_GH_ERROR, ci_review.EXIT_LLM_ERROR) == (0, 2, 3, 4, 5)


def test_fr_511_load_ci_config_reads_every_field() -> None:
    """FR-511: load_ci_config returns the deliver settings and every ci_review field from the real config."""
    raw = real_config()["ci_review"]
    deliver_cfg, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    assert deliver_cfg == pr_mod.load_config(REAL_CONFIG_PATH)
    assert cfg.endpoint == raw["endpoint"]
    assert cfg.model == raw["model"]
    assert cfg.api_key_env == raw["api_key_env"]
    assert cfg.max_tokens == raw["max_tokens"]
    assert cfg.temperature == raw["temperature"]
    assert cfg.timeout_seconds == raw["timeout_seconds"]
    assert cfg.max_diff_chars == raw["max_diff_chars"]
    assert cfg.blocked_label == raw["blocked_label"]
    assert cfg.exclude_paths == tuple(raw["exclude_paths"])
    assert isinstance(cfg.exclude_paths, tuple)
    assert cfg.truncation_severity == raw["truncation_severity"]


def test_fr_511_ci_label_differs_from_deliver_label() -> None:
    """FR-508 / FR-511: the CI label and the deliver label are different labels, so neither clears the other."""
    deliver_cfg, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    assert cfg.blocked_label != deliver_cfg.blocked_label


def test_fr_511_missing_ci_review_object_named(tmp_path: Path) -> None:
    """FR-511 / AC-509-1: a config without `ci_review` raises InputError naming it."""
    data = real_config()
    del data["ci_review"]
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(pr_mod.InputError, match="ci_review"):
        ci_review.load_ci_config(path)


@pytest.mark.parametrize("field", sorted(real_config()["ci_review"]))
def test_fr_511_each_missing_ci_field_named(tmp_path: Path, field: str) -> None:
    """FR-511: every ci_review field is required and a missing one is named in the error."""
    data = real_config()
    del data["ci_review"][field]
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(pr_mod.InputError, match=field):
        ci_review.load_ci_config(path)


@pytest.mark.parametrize(
    ("field", "bad"),
    [("endpoint", 123), ("model", None), ("max_tokens", "8000"), ("timeout_seconds", "300"),
     ("max_diff_chars", [1]), ("blocked_label", 5), ("exclude_paths", "data/*"), ("exclude_paths", [1, 2]),
     ("api_key_env", ["X"]), ("temperature", "hot"), ("truncation_severity", 1),
     ("truncation_severity", ["P1"])],
)
def test_fr_511_wrong_type_ci_field_named(tmp_path: Path, field: str, bad: Any) -> None:
    """FR-511: a ci_review field with the wrong type raises InputError naming the field."""
    data = real_config()
    data["ci_review"][field] = bad
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(pr_mod.InputError, match=field):
        ci_review.load_ci_config(path)


def test_fr_511_ci_review_not_an_object(tmp_path: Path) -> None:
    """FR-511 (edge): `ci_review` that is not an object is rejected."""
    data = real_config()
    data["ci_review"] = ["not", "an", "object"]
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(pr_mod.InputError, match="ci_review"):
        ci_review.load_ci_config(path)


# AC-511-1: label clash and truncation severity


def write_raw(tmp_path: Path, data: dict[str, Any]) -> Path:
    path = tmp_path / "deliver.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_ac_511_1_real_truncation_severity_is_valid() -> None:
    """AC-511-1 (positive): the repo config's truncation_severity is one of P0 to P3."""
    _, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    assert cfg.truncation_severity in pr_mod.SEVERITIES


@pytest.mark.parametrize("severity", list(pr_mod.SEVERITIES))
def test_ac_511_1_each_valid_truncation_severity_accepted(tmp_path: Path, severity: str) -> None:
    """AC-511-1 (positive): every severity P0 to P3 is accepted and read as given."""
    data = real_config()
    data["ci_review"]["truncation_severity"] = severity
    _, cfg = ci_review.load_ci_config(write_raw(tmp_path, data))
    assert cfg.truncation_severity == severity


@pytest.mark.parametrize("bad", ["P9", "P4", "p1", "", " P1", "HIGH"],
                         ids=["p9", "p4", "lowercase", "empty", "leading_space", "word"])
def test_ac_511_1_invalid_truncation_severity_named(tmp_path: Path, bad: str) -> None:
    """AC-511-1 (negative): a truncation_severity that is not P0 to P3 raises InputError naming the field."""
    data = real_config()
    data["ci_review"]["truncation_severity"] = bad
    with pytest.raises(pr_mod.InputError, match="truncation_severity"):
        ci_review.load_ci_config(write_raw(tmp_path, data))


def test_ac_511_1_missing_truncation_severity_named(tmp_path: Path) -> None:
    """AC-511-1 (missing field): a config without truncation_severity raises InputError naming it."""
    data = real_config()
    del data["ci_review"]["truncation_severity"]
    with pytest.raises(pr_mod.InputError, match="truncation_severity"):
        ci_review.load_ci_config(write_raw(tmp_path, data))


def test_ac_511_1_ci_label_equal_to_deliver_label_rejected(tmp_path: Path) -> None:
    """AC-511-1 / US-503: ci_review.blocked_label equal to the top-level blocked_label raises InputError naming
    blocked_label."""
    data = real_config()
    data["ci_review"]["blocked_label"] = data["blocked_label"]
    with pytest.raises(pr_mod.InputError, match="blocked_label"):
        ci_review.load_ci_config(write_raw(tmp_path, data))


def test_ac_511_1_ci_label_equal_with_custom_names_rejected(tmp_path: Path) -> None:
    """AC-511-1 (edge): the clash check compares the configured values, not the default names."""
    data = real_config()
    data["blocked_label"] = "synthetic-shared-label"
    data["ci_review"]["blocked_label"] = "synthetic-shared-label"
    with pytest.raises(pr_mod.InputError, match="blocked_label"):
        ci_review.load_ci_config(write_raw(tmp_path, data))


def test_ac_511_1_distinct_custom_labels_accepted(tmp_path: Path) -> None:
    """AC-511-1 (negative): distinct custom labels load."""
    data = real_config()
    data["blocked_label"] = "synthetic-deliver-label"
    data["ci_review"]["blocked_label"] = "synthetic-ci-label"
    deliver_cfg, cfg = ci_review.load_ci_config(write_raw(tmp_path, data))
    assert (deliver_cfg.blocked_label, cfg.blocked_label) == ("synthetic-deliver-label", "synthetic-ci-label")


@pytest.mark.parametrize("mutate", ["label_clash", "severity_p9", "severity_missing"])
def test_ac_511_1_main_bad_config_exit_2_nothing_called(tmp_path: Path, mutate: str) -> None:
    """AC-511-1: a label clash or a bad truncation_severity exits 2 with no gh and no HTTP call."""
    if mutate == "label_clash":
        config_path = write_config(tmp_path, {"blocked_label": real_config()["blocked_label"]})
    elif mutate == "severity_p9":
        config_path = write_config(tmp_path, {"truncation_severity": "P9"})
    else:
        data = real_config()
        data["canonical_repo"] = REPO
        del data["ci_review"]["truncation_severity"]
        config_path = write_raw(tmp_path, data)
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener, config_path=config_path) == ci_review.EXIT_BAD_INPUT
    assert factory.all_calls() == []
    assert opener.calls == []


def test_fr_505_tool_uses_standard_library_only() -> None:
    """FR-505: tools/ci_review.py imports only the standard library and post_review."""
    tree = ast.parse(TOOL_PATH.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module.split(".")[0])
    allowed = set(sys.stdlib_module_names) | {"post_review", "__future__"}
    assert modules <= allowed, f"non-stdlib imports: {sorted(modules - allowed)}"


# ---------------------------------------------------------------------------------------------------------------
# FR-501 / AC-501-1: exclusions and files without a patch
# ---------------------------------------------------------------------------------------------------------------


def test_ac_501_1_keep_file_spec_example() -> None:
    """AC-501-1: data/x.csv is dropped, src/a.py is kept, a file with no patch is dropped (config exclusions)."""
    _, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    assert ci_review.keep_file(DATA_FILE, DATA_PATCH, cfg.exclude_paths) is False
    assert ci_review.keep_file(SRC_FILE, SRC_PATCH, cfg.exclude_paths) is True
    assert ci_review.keep_file(BINARY_FILE, None, cfg.exclude_paths) is False


@pytest.mark.parametrize("patch", [None, ""], ids=["none", "empty"])
def test_ac_501_1_keep_file_no_patch_dropped(patch: str | None) -> None:
    """AC-501-1 (edge, missing field): a file with a None or empty patch is dropped even with no exclusions."""
    assert ci_review.keep_file(SRC_FILE, patch, ()) is False


@pytest.mark.parametrize(
    ("path", "kept"),
    [
        ("data/x.csv", False),
        ("data/sub/deep.txt", False),  # fnmatch `*` also matches `/`
        ("samples/s.jsonl", False),
        ("src/fwa_agent/rows.csv", False),
        ("src/a.py", True),
        ("docs/data/readme.md", True),  # `data/*` anchors at the start of the path
        ("src/data.py", True),
    ],
)
def test_ac_501_1_keep_file_fnmatch_semantics(path: str, kept: bool) -> None:
    """AC-501-1 / FR-501: patterns match with fnmatch.fnmatch on the whole path."""
    patterns = ("data/*", "samples/*", "*.csv", "*.jsonl")
    assert ci_review.keep_file(path, SRC_PATCH, patterns) is kept


def test_ac_501_1_keep_file_no_patterns_keeps_any_patched_file() -> None:
    """AC-501-1 (edge, empty input): with no exclusion patterns every file with a patch is kept."""
    assert ci_review.keep_file(DATA_FILE, DATA_PATCH, ()) is True


# AC-512-1: case-insensitive, full path and basename


AC_512_PATTERNS = (".env*", "data/*", "*.csv")


@pytest.mark.parametrize("path", ["config/.env", "DATA/x.CSV", "sub/Y.Csv"])
def test_ac_512_1_spec_examples_dropped(path: str) -> None:
    """AC-512-1: with `.env*`, `data/*` and `*.csv`, config/.env, DATA/x.CSV and sub/Y.Csv are dropped."""
    assert ci_review.keep_file(path, SRC_PATCH, AC_512_PATTERNS) is False


def test_ac_512_1_envelope_kept() -> None:
    """AC-512-1 (negative): src/envelope.py is kept; `.env*` needs the leading dot in the file name."""
    assert ci_review.keep_file("src/envelope.py", SRC_PATCH, AC_512_PATTERNS) is True


@pytest.mark.parametrize(
    ("path", "kept"),
    [
        (".env", False),
        (".ENV.local", False),
        ("deploy/overlays/dev/.env.synthetic", False),
        ("Config/.Env", False),
        ("src/fwa_agent/env.py", True),
        ("docs/environment.md", True),
        ("src/a.py", True),
        ("src/data/readme.md", True),  # basename `readme.md` does not match `data/*`
        ("src/data.py", True),
        ("Data/sub/deep.txt", False),
        ("reports/SUMMARY.CSV", False),
        ("src/csv_reader.py", True),
    ],
)
def test_ac_512_1_case_insensitive_full_path_and_basename(path: str, kept: bool) -> None:
    """AC-512-1 / FR-512: each pattern matches case-insensitively against the full path and the file name."""
    assert ci_review.keep_file(path, SRC_PATCH, AC_512_PATTERNS) is kept


def test_ac_512_1_pattern_case_is_ignored() -> None:
    """AC-512-1 (edge): an upper-case pattern still matches a lower-case path."""
    assert ci_review.keep_file("config/.env", SRC_PATCH, (".ENV*",)) is False
    assert ci_review.keep_file("rows.csv", SRC_PATCH, ("*.CSV",)) is False


def test_ac_512_1_real_config_drops_nested_env() -> None:
    """AC-512-1: the repo's exclude_paths drop a nested .env file and keep src/envelope.py."""
    _, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    assert ci_review.keep_file("config/.env", SRC_PATCH, cfg.exclude_paths) is False
    assert ci_review.keep_file("src/envelope.py", SRC_PATCH, cfg.exclude_paths) is True


def test_ac_512_1_main_nested_env_never_reaches_prompt(tmp_path: Path) -> None:
    """AC-512-1: in main, config/.env and DATA/x.CSV are dropped before the prompt; src/envelope.py is sent."""
    env_patch = "@@ -0,0 +1 @@\n+SYNTHETIC_SETTING=placeholder-value"
    factory = Factory({"config/.env": env_patch, "DATA/x.CSV": DATA_PATCH, "src/envelope.py": SRC_PATCH})
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener) == ci_review.EXIT_CLEAN
    user = opener.user_content()
    assert "### src/envelope.py" in user
    assert "config/.env" not in user and "placeholder-value" not in user
    assert "DATA/x.CSV" not in user and "SYN-0001" not in user


def test_ac_501_1_main_only_kept_file_reaches_prompt(tmp_path: Path) -> None:
    """AC-501-1: with data/x.csv, src/a.py and a no-patch file in the PR, only src/a.py reaches the prompt."""
    factory = Factory({DATA_FILE: DATA_PATCH, SRC_FILE: SRC_PATCH, BINARY_FILE: None})
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener) == ci_review.EXIT_CLEAN
    user = opener.user_content()
    assert f"### {SRC_FILE}" in user
    assert DATA_FILE not in user and "SYN-0001" not in user
    assert BINARY_FILE not in user
    system = next(m for m in opener.body()["messages"] if m["role"] == "system")["content"]
    assert DATA_FILE not in system


def test_ac_501_1_main_prompt_equals_build_prompt_of_kept(tmp_path: Path) -> None:
    """AC-501-1 / FR-502: the messages sent are exactly build_prompt over the kept patches."""
    config_path = write_config(tmp_path)
    skill, claude = write_inputs(tmp_path)
    factory = Factory({DATA_FILE: DATA_PATCH, SRC_FILE: SRC_PATCH, BINARY_FILE: None})
    opener = FakeOpener(fenced_reply())
    run_main(tmp_path, factory, opener, config_path=config_path, skill=skill, claude_md=claude)
    _, cfg = configs(config_path)
    expected, truncated, cut = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT,
                                                      cfg.max_diff_chars)
    assert truncated is False
    assert cut == []
    assert opener.body()["messages"] == expected


@pytest.mark.parametrize(
    "patches",
    [{DATA_FILE: DATA_PATCH, BINARY_FILE: None}, {}, {BINARY_FILE: None}],
    ids=["all_excluded", "no_files", "only_binary"],
)
def test_ac_509_1_empty_diff_exit_0_nothing_posted(tmp_path: Path, patches: dict[str, str | None],
                                                   capsys: pytest.CaptureFixture[str]) -> None:
    """AC-509-1 / FR-509: empty diff after exclusions exits 0, makes no HTTP call, posts nothing, sets no label."""
    factory = Factory(patches)
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener) == ci_review.EXIT_CLEAN
    assert opener.calls == []
    assert factory.all_calls() == ["pr_patches"]
    out = capsys.readouterr()
    assert (out.out + out.err).strip(), "the tool should print a message saying there is nothing to review"


# ---------------------------------------------------------------------------------------------------------------
# FR-502 / AC-502-1: prompt content
# ---------------------------------------------------------------------------------------------------------------


def test_ac_502_1_strip_front_matter_removes_leading_block() -> None:
    """AC-502-1: the leading `---` front matter block is removed; later `---` rules are kept."""
    out = ci_review.strip_front_matter(SKILL_TEXT)
    assert "name: synthetic-review-skill" not in out
    assert "front matter that must not reach the prompt" not in out
    assert "Synthetic skill rule: use type hints." in out
    assert "Synthetic text after a horizontal rule." in out
    assert "---" in out, "a horizontal rule after the front matter must survive"


def test_ac_502_1_strip_front_matter_without_block_unchanged() -> None:
    """AC-502-1 (negative): text with no leading front matter is returned unchanged."""
    text = "## Heading\n\nBody.\n\n---\n\nMore.\n"
    assert ci_review.strip_front_matter(text) == text


def test_ac_502_1_strip_front_matter_empty_input() -> None:
    """AC-502-1 (edge, empty input): empty text stays empty."""
    assert ci_review.strip_front_matter("") == ""


def test_ac_502_1_strip_front_matter_real_skill() -> None:
    """AC-502-1: the real github-code-review skill loses its front matter and keeps its body."""
    text = REAL_SKILL_PATH.read_text(encoding="utf-8")
    out = ci_review.strip_front_matter(text)
    assert not out.lstrip().startswith("---")
    assert "name: github-code-review" not in out
    assert "## Best practices" in out


def test_ac_502_1_hard_rules_section_only() -> None:
    """AC-502-1: hard_rules returns the `## Hard rules` section up to the next `## ` heading, sub-headings included."""
    out = ci_review.hard_rules(CLAUDE_MD_TEXT)
    assert "Synthetic hard rule alpha" in out
    assert "Synthetic hard rule beta inside a sub-heading." in out
    assert "Synthetic agent text" not in out
    assert "Intro paragraph" not in out


def test_ac_502_1_hard_rules_last_section_runs_to_end() -> None:
    """AC-502-1 (edge): when Hard rules is the last section, it runs to the end of the file."""
    text = "# T\n\n## Other\nx\n\n## Hard rules\n- Synthetic final rule.\n"
    assert "Synthetic final rule." in ci_review.hard_rules(text)


@pytest.mark.parametrize("text", ["# T\n\n## Agents\n- x\n", "", "### Hard rules\n- not level two\n"],
                         ids=["other_sections", "empty", "wrong_level"])
def test_ac_502_1_hard_rules_absent_raises(text: str) -> None:
    """AC-502-1 (missing field): no `## Hard rules` section raises InputError."""
    with pytest.raises(pr_mod.InputError):
        ci_review.hard_rules(text)


def test_ac_502_1_hard_rules_real_claude_md() -> None:
    """AC-502-1: the real CLAUDE.md has a Hard rules section that excludes the Agents section."""
    out = ci_review.hard_rules(REAL_CLAUDE_MD.read_text(encoding="utf-8"))
    assert "Synthetic data only" in out
    assert "**Code Review Agent**" not in out


def test_ac_502_1_number_patch_exact() -> None:
    """AC-502-1: added and context rows carry the new-side number; removed rows and hunk headers do not."""
    assert ci_review.number_patch(SRC_PATCH).split("\n") == SRC_PATCH_NUMBERED


def _numbers(numbered: str) -> set[int]:
    out = set()
    for row in numbered.split("\n"):
        head = row[:5].strip()
        if row[5:8] == " | " and head:
            out.add(int(head))
    return out


@pytest.mark.parametrize(
    "patch",
    [
        SRC_PATCH,
        SRC_PATCH.replace("\n", "\r\n"),
        "@@ -0,0 +1,3 @@\n+a\n+b\n+c",
        "@@ -1 +1 @@\n-old\n+new\n\\ No newline at end of file",
        "@@ -5,3 +5,3 @@\n ctx\n\n+added after a bare empty context row",
    ],
    ids=["two_hunks", "crlf", "new_file", "no_newline_marker", "bare_empty_context"],
)
def test_ac_502_1_number_patch_matches_commentable_lines(patch: str) -> None:
    """AC-502-1: the numbers shown equal post_review.commentable_lines, so findings point at commentable lines."""
    numbered = ci_review.number_patch(patch)
    assert len(numbered.split("\n")) == len(patch.split("\n")), "one output row per patch row"
    assert _numbers(numbered) == pr_mod.commentable_lines(patch)


def test_ac_502_1_number_patch_removed_and_marker_rows_blank() -> None:
    """AC-502-1: `-` and `\\` rows get a blank number column."""
    rows = ci_review.number_patch("@@ -1 +1 @@\n-old\n+new\n\\ No newline at end of file").split("\n")
    assert rows[1] == f"{'':>5} | -old"
    assert rows[2] == f"{1:>5} | +new"
    assert rows[3] == f"{'':>5} | \\ No newline at end of file"


def test_ac_502_1_build_prompt_system_message() -> None:
    """AC-502-1 / FR-502: one system message with the skill (no front matter), the Hard rules and the contract."""
    messages, _, _ = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, 10**6)
    assert [m["role"] for m in messages] == ["system", "user"]
    system = messages[0]["content"]
    assert ci_review.strip_front_matter(SKILL_TEXT).strip() in system
    assert "name: synthetic-review-skill" not in system
    assert ci_review.hard_rules(CLAUDE_MD_TEXT).strip() in system
    assert "Synthetic agent text" not in system
    assert "findings" in system and "P0" in system and "P3" in system
    assert "json" in system.lower()


def test_ac_502_1_build_prompt_user_message_exact() -> None:
    """AC-502-1 / FR-502: the user message is the prefix plus `### path` sections of numbered patches."""
    other = "src/b.py"
    other_patch = "@@ -0,0 +1,2 @@\n+x = 1\n+y = 2"
    messages, truncated, cut = ci_review.build_prompt({SRC_FILE: SRC_PATCH, other: other_patch},
                                                      SKILL_TEXT, CLAUDE_MD_TEXT, 10**6)
    assert cut == []
    diff = (f"### {SRC_FILE}\n{ci_review.number_patch(SRC_PATCH)}"
            f"\n\n### {other}\n{ci_review.number_patch(other_patch)}")
    assert messages[1]["content"] == USER_PREFIX + diff
    assert truncated is False
    assert "   11 | +        seen: set[str] = set()" in messages[1]["content"]


def test_ac_502_1_build_prompt_contains_no_unrelated_repo_content() -> None:
    """AC-502-1 / spec section 5: only the diff, skill and Hard rules are sent; nothing else from CLAUDE.md."""
    messages, _, _ = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, 10**6)
    joined = "\n".join(m["content"] for m in messages)
    assert "Intro paragraph that is not a hard rule." not in joined
    assert "Synthetic agent text" not in joined


# ---------------------------------------------------------------------------------------------------------------
# FR-503 / AC-503-1: truncation
# ---------------------------------------------------------------------------------------------------------------


def full_diff_len() -> int:
    messages, _, _ = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, 10**6)
    return len(messages[1]["content"]) - len(USER_PREFIX)


def user_diff(messages: list[dict[str, str]]) -> str:
    content = messages[1]["content"]
    assert content.startswith(USER_PREFIX)
    return content[len(USER_PREFIX):]


def test_ac_503_1_exactly_at_limit_not_truncated() -> None:
    """AC-503-1 (edge, at threshold): a diff exactly max_chars long is not cut."""
    n = full_diff_len()
    messages, truncated, cut = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, n)
    assert truncated is False
    assert cut == []
    assert len(user_diff(messages)) == n


def test_ac_503_1_just_below_limit_not_truncated() -> None:
    """AC-503-1 (edge, below threshold): a diff one char shorter than max_chars is not cut."""
    n = full_diff_len()
    messages, truncated, cut = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, n + 1)
    assert truncated is False
    assert cut == []
    assert len(user_diff(messages)) == n


def test_ac_503_1_just_above_limit_truncated() -> None:
    """AC-503-1 (edge, above threshold): a diff one char longer than max_chars is cut to max_chars."""
    n = full_diff_len()
    messages, truncated, cut = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, n - 1)
    assert truncated is True
    assert cut == [SRC_FILE]
    assert len(user_diff(messages)) <= n - 1


def test_ac_503_1_far_above_limit_truncated() -> None:
    """AC-503-1: a long diff is cut to at most max_chars and starts with the first file section."""
    n = full_diff_len()
    limit = n // 3
    messages, truncated, cut = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, limit)
    assert truncated is True
    assert cut == [SRC_FILE]
    diff = user_diff(messages)
    assert len(diff) <= limit
    assert diff.startswith(f"### {SRC_FILE}")


OTHER_FILE = "src/b.py"
OTHER_PATCH = "@@ -0,0 +1,3 @@\n+x = 1\n+y = 2\n+z = 3"
THIRD_FILE = "src/c.py"
THIRD_PATCH = "@@ -0,0 +1,2 @@\n+p = 1\n+q = 2"


def section(path: str, patch: str) -> str:
    return f"### {path}\n{ci_review.number_patch(patch)}"


def three_patches() -> dict[str, str]:
    return {SRC_FILE: SRC_PATCH, OTHER_FILE: OTHER_PATCH, THIRD_FILE: THIRD_PATCH}


def cut_at(patches: dict[str, str], limit: int) -> tuple[bool, list[str], str]:
    messages, truncated, cut = ci_review.build_prompt(patches, SKILL_TEXT, CLAUDE_MD_TEXT, limit)
    return truncated, cut, user_diff(messages)


def test_ac_503_1_build_prompt_returns_three_values() -> None:
    """AC-503-1 / FR-503: build_prompt returns (messages, truncated, cut_files)."""
    result = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, 10**6)
    assert isinstance(result, tuple) and len(result) == 3
    messages, truncated, cut = result
    assert isinstance(messages, list) and truncated is False and cut == []


def test_ac_503_1_cut_files_empty_input() -> None:
    """AC-503-1 (edge, empty input): no patches means nothing truncated and no cut files."""
    truncated, cut, diff = cut_at({}, 10)
    assert (truncated, cut, diff) == (False, [], "")


def test_ac_503_1_cut_inside_last_file_names_only_it() -> None:
    """AC-503-1: a cut inside the last section names only that file; files sent whole are not named."""
    patches = three_patches()
    first_two = section(SRC_FILE, SRC_PATCH) + "\n\n" + section(OTHER_FILE, OTHER_PATCH)
    limit = len(first_two) + len("\n\n### src/c")
    truncated, cut, diff = cut_at(patches, limit)
    assert truncated is True
    assert len(diff) <= limit
    assert cut == [THIRD_FILE]


def test_ac_503_1_cut_inside_first_file_names_all_in_diff_order() -> None:
    """AC-503-1: a cut inside the first section names it plus every later file dropped entirely, in diff order."""
    limit = len(section(SRC_FILE, SRC_PATCH)) // 2
    truncated, cut, diff = cut_at(three_patches(), limit)
    assert truncated is True
    assert len(diff) <= limit
    assert cut == [SRC_FILE, OTHER_FILE, THIRD_FILE]


def test_ac_503_1_cut_inside_middle_file() -> None:
    """AC-503-1: a cut inside the middle section names it and the dropped last file, not the whole first file."""
    first = section(SRC_FILE, SRC_PATCH)
    limit = len(first) + 2 + len(section(OTHER_FILE, OTHER_PATCH)) // 2
    truncated, cut, _ = cut_at(three_patches(), limit)
    assert truncated is True
    assert cut == [OTHER_FILE, THIRD_FILE]


def test_ac_503_1_cut_exactly_at_section_boundary() -> None:
    """AC-503-1 (edge, at threshold): a cut exactly at the end of the first section sends it whole; the dropped
    files are named and the first is not."""
    limit = len(section(SRC_FILE, SRC_PATCH))
    truncated, cut, diff = cut_at(three_patches(), limit)
    assert truncated is True
    assert diff == section(SRC_FILE, SRC_PATCH)
    assert SRC_FILE not in cut
    assert cut == [OTHER_FILE, THIRD_FILE]


def test_ac_503_1_cut_one_char_short_of_section_end() -> None:
    """AC-503-1 (edge, just below threshold): a cut one character before the end of the first section counts the
    first file as cut."""
    limit = len(section(SRC_FILE, SRC_PATCH)) - 1
    truncated, cut, _ = cut_at(three_patches(), limit)
    assert truncated is True
    assert cut == [SRC_FILE, OTHER_FILE, THIRD_FILE]


def test_ac_503_1_cut_one_char_short_of_whole_diff() -> None:
    """AC-503-1 (edge, just above threshold): a diff one character over the limit names only the last file."""
    patches = three_patches()
    full = len(cut_at(patches, 10**6)[2])
    truncated, cut, _ = cut_at(patches, full - 1)
    assert truncated is True
    assert cut == [THIRD_FILE]


def test_ac_503_1_whole_diff_at_limit_no_cut_files() -> None:
    """AC-503-1 (negative, at threshold): a multi-file diff exactly max_chars long names no file."""
    patches = three_patches()
    full = len(cut_at(patches, 10**6)[2])
    assert cut_at(patches, full)[:2] == (False, [])


def test_ac_503_1_truncation_finding_shape() -> None:
    """AC-503-1 / FR-503: the truncation finding has the given severity, file `(diff)`, line None, a title that
    mentions truncation, and `what` naming every cut file."""
    _, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    f = ci_review.truncation_finding(1234, cfg.truncation_severity, [OTHER_FILE, THIRD_FILE])
    assert isinstance(f, pr_mod.Finding)
    assert f.severity == cfg.truncation_severity
    assert f.file == "(diff)"
    assert f.line is None
    assert "truncat" in f.title.lower()
    assert OTHER_FILE in f.what and THIRD_FILE in f.what
    assert SRC_FILE not in f.what


@pytest.mark.parametrize("severity", list(pr_mod.SEVERITIES))
def test_ac_503_1_truncation_finding_severity_is_parameter(severity: str) -> None:
    """AC-503-1 / FR-511: the truncation severity comes from the caller (config), not a constant."""
    assert ci_review.truncation_finding(10, severity, [SRC_FILE]).severity == severity


def test_ac_503_1_main_truncates_and_adds_one_finding_at_config_severity(tmp_path: Path) -> None:
    """AC-503-1: in main, a diff over max_diff_chars is cut and the review has exactly one truncation finding with
    severity ci_review.truncation_severity, naming the cut file and not the whole one."""
    first = section(SRC_FILE, SRC_PATCH)
    limit = len(first) + len("\n\n### src/b")
    config_path = write_config(tmp_path, {"max_diff_chars": limit})
    deliver_cfg, cfg = configs(config_path)
    factory = Factory({SRC_FILE: SRC_PATCH, OTHER_FILE: OTHER_PATCH})
    opener = FakeOpener(fenced_reply())
    code = run_main(tmp_path, factory, opener, config_path=config_path)
    assert len(opener.user_content()) - len(USER_PREFIX) <= limit
    expected = ci_review.EXIT_BLOCKED if cfg.truncation_severity in deliver_cfg.block_on else ci_review.EXIT_CLEAN
    assert code == expected
    payload = factory.payloads()[0]
    title = ci_review.truncation_finding(limit, cfg.truncation_severity, [OTHER_FILE]).title
    assert payload["body"].count(title) == 1
    assert f"{cfg.truncation_severity}: 1" in payload["body"]
    assert OTHER_FILE in payload["body"]
    assert SRC_FILE not in payload["body"], "a file sent whole must not be named as cut"


def test_ac_503_1_default_truncation_severity_blocks(tmp_path: Path) -> None:
    """AC-503-1: with the repo's truncation_severity, a truncated diff is blocked (label before post, exit 3)."""
    limit = full_diff_len() // 2
    config_path = write_config(tmp_path, {"max_diff_chars": limit})
    deliver_cfg, cfg = configs(config_path)
    assert cfg.truncation_severity in deliver_cfg.block_on, "the default truncation severity must block"
    factory = Factory()
    code = run_main(tmp_path, factory, FakeOpener(fenced_reply(finding(severity="P3"))), config_path=config_path)
    assert code == ci_review.EXIT_BLOCKED
    assert factory.only().names() == ["pr_patches", "add_label", "post_review"]


def test_ac_503_1_truncation_severity_from_config_non_blocking(tmp_path: Path) -> None:
    """AC-503-1 / FR-511: a non-blocking truncation_severity in config gives a clean verdict (no constant)."""
    base_deliver, _ = ci_review.load_ci_config(REAL_CONFIG_PATH)
    severity = non_blocking(base_deliver)[-1]
    config_path = write_config(tmp_path, {"max_diff_chars": full_diff_len() // 2, "truncation_severity": severity})
    factory = Factory()
    assert run_main(tmp_path, factory, FakeOpener(fenced_reply()), config_path=config_path) == ci_review.EXIT_CLEAN
    assert f"{severity}: 1" in factory.payloads()[0]["body"]


def test_ac_503_1_main_no_truncation_no_extra_finding(tmp_path: Path) -> None:
    """AC-503-1 (negative): a diff within max_diff_chars gets no truncation finding."""
    config_path = write_config(tmp_path)
    _, cfg = configs(config_path)
    factory = Factory()
    run_main(tmp_path, factory, FakeOpener(fenced_reply()), config_path=config_path)
    payload = factory.payloads()[0]
    assert ci_review.truncation_finding(cfg.max_diff_chars, cfg.truncation_severity, []).title not in payload["body"]
    assert f"{cfg.truncation_severity}: 0" in payload["body"]


# ---------------------------------------------------------------------------------------------------------------
# FR-504 / AC-504-1, AC-504-2: API key handling
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("env_kind", ["missing", "empty"])
def test_ac_504_1_no_key_exit_5_no_http_no_gh(tmp_path: Path, env_kind: str) -> None:
    """AC-504-1: when the key variable is missing or empty, exit 5 with no HTTP and no gh call."""
    env = {} if env_kind == "missing" else key_env("")
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener, env=env) == ci_review.EXIT_LLM_ERROR
    assert opener.calls == []
    assert factory.all_calls() == []


def test_ac_504_1_injected_env_wins_over_process_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-504-1 / FR-504: an explicitly injected empty env is used even when the process env has the key."""
    monkeypatch.setenv(real_config()["ci_review"]["api_key_env"], SYNTHETIC_KEY)
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener, env={}) == ci_review.EXIT_LLM_ERROR
    assert opener.calls == []


def test_ac_504_1_key_read_from_configured_variable(tmp_path: Path) -> None:
    """AC-504-1 / FR-504: the key is read only from the variable named in ci_review.api_key_env."""
    config_path = write_config(tmp_path, {"api_key_env": "SYNTHETIC_ALT_KEY_VAR"})
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    # The default variable is set but the configured one is not: no call.
    assert run_main(tmp_path, factory, opener, config_path=config_path, env=key_env()) == ci_review.EXIT_LLM_ERROR
    assert opener.calls == []
    # The configured variable is set: the call carries that key.
    opener2 = FakeOpener(fenced_reply())
    code = run_main(tmp_path, Factory(), opener2, config_path=config_path,
                    env={"SYNTHETIC_ALT_KEY_VAR": "synthetic-alt-key-0000"})
    assert code == ci_review.EXIT_CLEAN
    assert opener2.only()[0].get_header("Authorization") == "Bearer synthetic-alt-key-0000"


def _http_error(msg: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://llm.invalid/v1/chat/completions", 401, msg, None,  # type: ignore[arg-type]
                                  io.BytesIO(b'{"error": "synthetic"}'))


LEAK_PATHS: dict[str, Callable[[], tuple[Factory, FakeOpener, tuple[str, ...]]]] = {
    "clean": lambda: (Factory(), FakeOpener(fenced_reply(finding(severity="P3"))), ()),
    "blocked": lambda: (Factory(), FakeOpener(fenced_reply(finding(severity="P0"))), ()),
    "dry_run": lambda: (Factory(), FakeOpener(fenced_reply(finding(severity="P0"))), ("--dry-run",)),
    "http_error": lambda: (Factory(), FakeOpener(exc=_http_error("Unauthorized")), ()),
    "url_error": lambda: (Factory(), FakeOpener(exc=urllib.error.URLError("synthetic unreachable")), ()),
    "timeout": lambda: (Factory(), FakeOpener(exc=TimeoutError("synthetic timeout")), ()),
    "bad_reply": lambda: (Factory(), FakeOpener("no json here"), ()),
    "gh_post_fails": lambda: (Factory(fail_on="post_review"), FakeOpener(fenced_reply()), ()),
}


@pytest.mark.parametrize("path_name", sorted(LEAK_PATHS))
def test_ac_504_2_key_never_in_output_or_payload(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                 path_name: str) -> None:
    """AC-504-2: the key is not in stdout, stderr or any posted payload on any path, including LLM failure."""
    factory, opener, extra = LEAK_PATHS[path_name]()
    run_main(tmp_path, factory, opener, *extra)
    out = capsys.readouterr()
    assert SYNTHETIC_KEY not in out.out
    assert SYNTHETIC_KEY not in out.err
    for payload in factory.payloads():
        assert SYNTHETIC_KEY not in json.dumps(payload)
    for gh in factory.instances:
        assert SYNTHETIC_KEY not in repr(gh.calls)


def test_ac_504_2_key_only_in_header_not_in_request_body(tmp_path: Path) -> None:
    """AC-504-2 / spec section 5: the key goes in the Authorization header only, never in the body sent."""
    opener = FakeOpener(fenced_reply())
    run_main(tmp_path, Factory(), opener)
    request, _ = opener.only()
    assert SYNTHETIC_KEY not in request.data.decode("utf-8")
    assert SYNTHETIC_KEY not in request.full_url


@pytest.mark.parametrize(
    "exc",
    [_http_error(f"bad key {SYNTHETIC_KEY}"), urllib.error.URLError(f"reason with {SYNTHETIC_KEY}"),
     TimeoutError(f"timeout with {SYNTHETIC_KEY}")],
    ids=["http_error", "url_error", "timeout"],
)
def test_ac_504_2_llm_error_message_redacts_key_echoed_by_transport(exc: BaseException) -> None:
    """AC-504-2: even if the transport error text echoes the key, the LlmError message never contains it."""
    _, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    with pytest.raises(ci_review.LlmError) as info:
        ci_review.call_llm([{"role": "user", "content": "x"}], cfg, SYNTHETIC_KEY, opener=FakeOpener(exc=exc))
    assert SYNTHETIC_KEY not in str(info.value)


# ---------------------------------------------------------------------------------------------------------------
# FR-505 / AC-505-1: the HTTP request
# ---------------------------------------------------------------------------------------------------------------


MESSAGES = [{"role": "system", "content": "synthetic system"}, {"role": "user", "content": "synthetic user"}]


def test_ac_505_1_request_carries_config_values() -> None:
    """AC-505-1: model, max tokens, temperature from config, Bearer header, POST to endpoint, configured timeout."""
    _, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    opener = FakeOpener("synthetic reply")
    assert ci_review.call_llm(MESSAGES, cfg, SYNTHETIC_KEY, opener=opener) == "synthetic reply"
    request, timeout = opener.only()
    assert request.full_url == cfg.endpoint
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == f"Bearer {SYNTHETIC_KEY}"
    assert request.get_header("Content-type") == "application/json"
    assert request.get_header("User-agent")
    assert timeout == cfg.timeout_seconds
    body = json.loads(request.data)
    assert body["model"] == cfg.model
    assert body["max_tokens"] == cfg.max_tokens
    assert body["temperature"] == cfg.temperature
    assert body["messages"] == MESSAGES


def test_ac_505_1_main_request_uses_tmp_config_values(tmp_path: Path) -> None:
    """AC-505-1 / FR-511: changing the config changes the request, with no code change."""
    config_path = write_config(tmp_path, {"model": "synthetic-model-y", "max_tokens": 321, "temperature": 0.7,
                                          "timeout_seconds": 17, "endpoint": "https://llm.invalid/v1/chat"})
    opener = FakeOpener(fenced_reply())
    run_main(tmp_path, Factory(), opener, config_path=config_path)
    request, timeout = opener.only()
    body = json.loads(request.data)
    assert request.full_url == "https://llm.invalid/v1/chat"
    assert (body["model"], body["max_tokens"], body["temperature"], timeout) == ("synthetic-model-y", 321, 0.7, 17)


@pytest.mark.parametrize(
    "opener",
    [
        FakeOpener(exc=_http_error("Too Many Requests")),
        FakeOpener(exc=urllib.error.URLError("synthetic unreachable")),
        FakeOpener(exc=TimeoutError("synthetic timeout")),
        FakeOpener(raw=b"not json at all"),
        FakeOpener(raw=b'{"choices": []}'),
        FakeOpener(raw=b'{"no_choices": true}'),
        FakeOpener(""),
        FakeOpener(raw=b'{"choices": [{"message": {"content": null}}]}'),
    ],
    ids=["http_error", "url_error", "timeout", "bad_json", "empty_choices", "no_choices", "empty_content",
         "null_content"],
)
def test_ac_505_1_call_llm_failures_raise_llm_error(opener: FakeOpener) -> None:
    """AC-505-1 / FR-509: transport errors and malformed or empty replies raise LlmError."""
    _, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    with pytest.raises(ci_review.LlmError):
        ci_review.call_llm(MESSAGES, cfg, SYNTHETIC_KEY, opener=opener)


def test_ac_505_1_llm_error_is_runtime_error() -> None:
    """AC-505-1: LlmError is a RuntimeError subclass (interface contract)."""
    assert issubclass(ci_review.LlmError, RuntimeError)


# ---------------------------------------------------------------------------------------------------------------
# FR-506 / AC-506-1: reading findings from the reply
# ---------------------------------------------------------------------------------------------------------------


def test_ac_506_1_extract_fenced_json() -> None:
    """AC-506-1 (positive): a fenced json block parses."""
    reply = fenced_reply(finding(title="T-fenced"))
    findings = pr_mod.parse_findings(ci_review.extract_findings_json(reply))
    assert [f.title for f in findings] == ["T-fenced"]


def test_ac_506_1_extract_bare_json_inside_text() -> None:
    """AC-506-1 (positive): bare JSON surrounded by prose parses (first `{` to last `}`)."""
    reply = "Sure. " + json.dumps({"findings": [finding(title="T-bare")]}) + " Hope that helps."
    findings = pr_mod.parse_findings(ci_review.extract_findings_json(reply))
    assert [f.title for f in findings] == ["T-bare"]


def test_ac_506_1_fenced_block_preferred_over_braces_in_prose() -> None:
    """AC-506-1 (edge): when prose has braces and there is a fenced block, the fenced block wins."""
    reply = "Note {not json}.\n" + fenced_reply(finding(title="T-fenced")) + "\nTrailing {also not json}."
    assert json.loads(ci_review.extract_findings_json(reply))["findings"][0]["title"] == "T-fenced"


def test_ac_506_1_empty_findings_list_parses() -> None:
    """AC-506-1 (edge, empty input): `{"findings": []}` is a valid, clean reply."""
    assert pr_mod.parse_findings(ci_review.extract_findings_json(fenced_reply())) == []


@pytest.mark.parametrize("reply", ["No issues found.", "", "Only a closing brace }"], ids=["prose", "empty", "no_open"])
def test_ac_506_1_no_json_raises_llm_error(reply: str) -> None:
    """AC-506-1 (negative): a reply with no JSON raises LlmError."""
    with pytest.raises(ci_review.LlmError):
        ci_review.extract_findings_json(reply)


def test_ac_506_1_empty_fence_rejected(tmp_path: Path) -> None:
    """AC-506-1 (edge, empty input): an empty ```json fence is not valid findings; exit 5, nothing posted."""
    factory = Factory()
    assert run_main(tmp_path, factory, FakeOpener("```json\n```")) == ci_review.EXIT_LLM_ERROR
    assert factory.payloads() == []


@pytest.mark.parametrize(
    "reply",
    [
        "I could not review this diff.",
        fenced_reply(finding(severity="P9")),
        "```json\n{\"findings\": [ broken\n```",
        fenced_reply(finding(line="eleven")),
        "```json\n{\"not_findings\": []}\n```",
    ],
    ids=["no_json", "severity_p9", "broken_json", "bad_line_type", "wrong_shape"],
)
def test_ac_506_1_main_bad_reply_exit_5_posts_nothing(tmp_path: Path, reply: str) -> None:
    """AC-506-1 / AC-509-1: no JSON, severity P9 or invalid findings exits 5; nothing posted, no label calls."""
    factory = Factory()
    assert run_main(tmp_path, factory, FakeOpener(reply)) == ci_review.EXIT_LLM_ERROR
    assert factory.all_calls() == ["pr_patches"]


# ---------------------------------------------------------------------------------------------------------------
# FR-507 / AC-507-1: the posted review
# ---------------------------------------------------------------------------------------------------------------


def test_ac_507_1_review_names_model_no_build_table_article_viii(tmp_path: Path) -> None:
    """AC-507-1: the posted review names the model, has no Build Agent table and has the Article VIII line."""
    config_path = write_config(tmp_path)
    _, cfg = configs(config_path)
    factory = Factory()
    run_main(tmp_path, factory, FakeOpener(fenced_reply(finding(line=11))), config_path=config_path)
    payload = factory.payloads()[0]
    assert payload["event"] == "COMMENT"
    assert payload["body"].startswith(f"## CI AI review ({cfg.model}): ")
    assert "### Build Agent" not in payload["body"]
    assert "| Gate |" not in payload["body"]
    assert pr_mod.ARTICLE_VIII_LINE in payload["body"]
    for c in payload["comments"]:
        assert c["body"].endswith(f"_CI Review Agent ({cfg.model}, github-code-review skill)_")


def test_ac_507_1_inline_plus_body_equals_all_findings(tmp_path: Path) -> None:
    """AC-507-1: inline comments plus body findings equal all findings returned by the model."""
    items = [
        finding(severity="P2", title="T-on-added", line=11),
        finding(severity="P3", title="T-on-context", line=13),
        finding(severity="P3", title="T-outside-hunk", line=99),
        finding(severity="P3", title="T-null-line", line=None),
        finding(severity="P2", title="T-excluded-file", file=DATA_FILE, line=1),
        finding(severity="P3", title="T-same-line-again", line=11),
    ]
    factory = Factory({SRC_FILE: SRC_PATCH, DATA_FILE: DATA_PATCH})
    run_main(tmp_path, factory, FakeOpener(fenced_reply(*items)))
    payload = factory.payloads()[0]
    inline = list(payload["comments"])
    assert {(c["path"], c["line"]) for c in inline} <= {(SRC_FILE, 11), (SRC_FILE, 13)}
    assert all(c["side"] == "RIGHT" for c in inline)
    in_body = [i["title"] for i in items if f"] {i['title']}**" in payload["body"]]
    assert len(inline) + len(in_body) == len(items)
    assert set(in_body) == {"T-outside-hunk", "T-null-line", "T-excluded-file"}


def test_ac_507_1_inline_only_on_kept_patches(tmp_path: Path) -> None:
    """AC-507-1 / AC-501-1: a finding on an excluded file is not placed inline (its patch was not reviewed)."""
    factory = Factory({SRC_FILE: SRC_PATCH, DATA_FILE: DATA_PATCH})
    run_main(tmp_path, factory, FakeOpener(fenced_reply(finding(file=DATA_FILE, line=1, title="T-data"))))
    payload = factory.payloads()[0]
    assert payload["comments"] == []
    assert "T-data" in payload["body"]


# ---------------------------------------------------------------------------------------------------------------
# FR-508 / AC-508-1, AC-508-2: labels and order
# ---------------------------------------------------------------------------------------------------------------


def test_ac_508_1_blocked_label_before_post_fake(tmp_path: Path) -> None:
    """AC-508-1: when blocked, add_label(ci label) comes before post_review; exit 3."""
    config_path = write_config(tmp_path)
    deliver_cfg, cfg = configs(config_path)
    factory = Factory()
    reply = fenced_reply(finding(severity=blocking(deliver_cfg)[0]))
    assert run_main(tmp_path, factory, FakeOpener(reply), config_path=config_path) == ci_review.EXIT_BLOCKED
    gh = factory.only()
    assert gh.names() == ["pr_patches", "add_label", "post_review"]
    assert gh.args_of("add_label") == (PR, cfg.blocked_label)


def test_ac_508_1_blocked_never_marks_draft_reviewers_or_deliver_label(tmp_path: Path) -> None:
    """AC-508-1: blocked path never calls mark_blocked/mark_clean and never names the deliver label."""
    config_path = write_config(tmp_path)
    deliver_cfg, _ = configs(config_path)
    factory = Factory()
    run_main(tmp_path, factory, FakeOpener(fenced_reply(finding(severity=blocking(deliver_cfg)[0]))),
             config_path=config_path)
    gh = factory.only()
    assert "mark_blocked" not in gh.names() and "mark_clean" not in gh.names()
    assert all(deliver_cfg.blocked_label not in a for n, a in gh.calls if n != "post_review")


def test_ac_508_1_blocked_real_github_commands(tmp_path: Path) -> None:
    """AC-508-1: with the real GitHub class, label commands precede the review post; no `gh pr ready`,
    no `--add-reviewer`, and the deliver `blocked` label is never named."""
    config_path = write_config(tmp_path)
    deliver_cfg, cfg = configs(config_path)
    runner = RecordingRunner({SRC_FILE: SRC_PATCH}, labels=("enhancement",))
    reply = fenced_reply(finding(severity=blocking(deliver_cfg)[0]))
    code = run_main(tmp_path, lambda repo: pr_mod.GitHub(repo, runner=runner), FakeOpener(reply),
                    config_path=config_path)
    assert code == ci_review.EXIT_BLOCKED
    assert runner.index(is_label_create) < runner.index(is_reviews_post)
    assert runner.index(is_add_label) < runner.index(is_reviews_post)
    add = runner.args_list()[runner.index(is_add_label)]
    assert add[add.index("--add-label") + 1] == cfg.blocked_label
    assert runner.count(is_pr_ready) == 0
    assert all("--add-reviewer" not in a for a in runner.args_list())
    assert all(deliver_cfg.blocked_label not in a for a in runner.args_list())


def test_ac_508_1_blocked_label_already_present_posts_only(tmp_path: Path) -> None:
    """AC-508-1 (edge): when the CI label is already on the PR, no create/add call; the review is still posted."""
    config_path = write_config(tmp_path)
    deliver_cfg, cfg = configs(config_path)
    runner = RecordingRunner({SRC_FILE: SRC_PATCH}, labels=(cfg.blocked_label,))
    run_main(tmp_path, lambda repo: pr_mod.GitHub(repo, runner=runner),
             FakeOpener(fenced_reply(finding(severity=blocking(deliver_cfg)[0]))), config_path=config_path)
    assert runner.count(is_label_create) == 0
    assert runner.count(is_add_label) == 0
    assert runner.count(is_reviews_post) == 1


def test_ac_508_2_clean_posts_then_removes_label_fake(tmp_path: Path) -> None:
    """AC-508-2 / FR-508: when clean, post_review then remove_label(ci label); exit 0."""
    config_path = write_config(tmp_path)
    deliver_cfg, cfg = configs(config_path)
    items = [finding(severity=s, title=f"T-{s}") for s in non_blocking(deliver_cfg)]
    factory = Factory()
    assert run_main(tmp_path, factory, FakeOpener(fenced_reply(*items)), config_path=config_path) == 0
    gh = factory.only()
    assert gh.names() == ["pr_patches", "post_review", "remove_label"]
    assert gh.args_of("remove_label") == (PR, cfg.blocked_label)


def test_ac_508_2_clean_label_absent_no_remove_label_command(tmp_path: Path) -> None:
    """AC-508-2: when clean and the CI label is absent, no `--remove-label` command runs."""
    runner = RecordingRunner({SRC_FILE: SRC_PATCH}, labels=("enhancement",))
    code = run_main(tmp_path, lambda repo: pr_mod.GitHub(repo, runner=runner), FakeOpener(fenced_reply()))
    assert code == ci_review.EXIT_CLEAN
    assert runner.count(is_reviews_post) == 1
    assert runner.count(is_remove_label) == 0
    assert runner.count(is_pr_ready) == 0
    assert all("--add-reviewer" not in a for a in runner.args_list())


def test_ac_508_2_clean_label_present_removed_after_post(tmp_path: Path) -> None:
    """AC-508-2 / FR-508 (positive): when clean and the CI label is present, it is removed after the post."""
    config_path = write_config(tmp_path)
    deliver_cfg, cfg = configs(config_path)
    runner = RecordingRunner({SRC_FILE: SRC_PATCH}, labels=(cfg.blocked_label, deliver_cfg.blocked_label))
    run_main(tmp_path, lambda repo: pr_mod.GitHub(repo, runner=runner), FakeOpener(fenced_reply()),
             config_path=config_path)
    assert runner.index(is_reviews_post) < runner.index(is_remove_label)
    removed = runner.args_list()[runner.index(is_remove_label)]
    assert removed[removed.index("--remove-label") + 1] == cfg.blocked_label
    assert runner.count(is_remove_label) == 1, "the deliver label must not be removed"


# ---------------------------------------------------------------------------------------------------------------
# FR-509 / AC-509-1: exit codes and dry run
# ---------------------------------------------------------------------------------------------------------------


def test_ac_509_1_clean_exit_0(tmp_path: Path) -> None:
    """AC-509-1: clean exits 0 and posts once."""
    factory = Factory()
    assert run_main(tmp_path, factory, FakeOpener(fenced_reply())) == ci_review.EXIT_CLEAN
    assert len(factory.payloads()) == 1


def test_ac_509_1_blocked_exit_3(tmp_path: Path) -> None:
    """AC-509-1: blocked exits 3."""
    config_path = write_config(tmp_path)
    deliver_cfg, _ = configs(config_path)
    reply = fenced_reply(finding(severity=blocking(deliver_cfg)[-1]))
    assert run_main(tmp_path, Factory(), FakeOpener(reply), config_path=config_path) == ci_review.EXIT_BLOCKED


def test_ac_509_1_block_on_from_config(tmp_path: Path) -> None:
    """AC-509-1 / FR-508 / FR-511: blocking follows block_on in config, not a constant (P3 blocks if configured)."""
    config_path = write_config(tmp_path, block_on=["P3"])
    reply = fenced_reply(finding(severity="P3"))
    assert run_main(tmp_path, Factory(), FakeOpener(reply), config_path=config_path) == ci_review.EXIT_BLOCKED


@pytest.mark.parametrize(
    "mutate",
    ["no_ci_review", "bad_json", "missing_file", "bad_block_on"],
)
def test_ac_509_1_bad_config_exit_2_no_calls(tmp_path: Path, mutate: str) -> None:
    """AC-509-1: bad config exits 2 with no gh and no HTTP call."""
    path = tmp_path / "deliver.json"
    data = real_config()
    data["canonical_repo"] = REPO
    if mutate == "no_ci_review":
        del data["ci_review"]
        path.write_text(json.dumps(data), encoding="utf-8")
    elif mutate == "bad_json":
        path.write_text("{ not json", encoding="utf-8")
    elif mutate == "bad_block_on":
        data["block_on"] = ["P9"]
        path.write_text(json.dumps(data), encoding="utf-8")
    else:
        path = tmp_path / "does-not-exist.json"
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener, config_path=path) == ci_review.EXIT_BAD_INPUT
    assert factory.all_calls() == []
    assert opener.calls == []


@pytest.mark.parametrize("which", ["skill", "claude_md"])
def test_ac_509_1_missing_input_file_exit_2_no_calls(tmp_path: Path, which: str) -> None:
    """AC-509-1: a missing skill or CLAUDE.md file exits 2 with no gh and no HTTP call."""
    missing = tmp_path / "missing.md"
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    kwargs = {which: missing}
    assert run_main(tmp_path, factory, opener, **kwargs) == ci_review.EXIT_BAD_INPUT
    assert factory.all_calls() == []
    assert opener.calls == []


def test_ac_509_1_claude_md_without_hard_rules_posts_nothing(tmp_path: Path) -> None:
    """AC-509-1 / AC-502-1 (missing field): CLAUDE.md with no Hard rules fails, makes no HTTP call, posts nothing."""
    claude = tmp_path / "CLAUDE-no-rules.md"
    claude.write_text("# T\n\n## Agents\n- synthetic\n", encoding="utf-8")
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    code = run_main(tmp_path, factory, opener, claude_md=claude)
    assert code in (ci_review.EXIT_BAD_INPUT, ci_review.EXIT_LLM_ERROR)
    assert opener.calls == []
    assert factory.payloads() == []


@pytest.mark.parametrize("fail_on", ["pr_patches", "post_review", "remove_label"])
def test_ac_509_1_gh_failure_clean_path_exit_4(tmp_path: Path, fail_on: str) -> None:
    """AC-509-1: a gh failure on the clean path exits 4."""
    factory = Factory(fail_on=fail_on)
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener) == ci_review.EXIT_GH_ERROR
    if fail_on == "pr_patches":
        assert opener.calls == [], "no LLM call when the diff could not be read"
    if fail_on == "post_review":
        assert "remove_label" not in factory.all_calls(), "a failed post must not clear the label"


@pytest.mark.parametrize("fail_on", ["add_label", "post_review"])
def test_ac_509_1_gh_failure_blocked_path_exit_4(tmp_path: Path, fail_on: str) -> None:
    """AC-509-1: a gh failure on the blocked path exits 4; a failed label call stops before posting."""
    config_path = write_config(tmp_path)
    deliver_cfg, _ = configs(config_path)
    factory = Factory(fail_on=fail_on)
    reply = fenced_reply(finding(severity=blocking(deliver_cfg)[0]))
    assert run_main(tmp_path, factory, FakeOpener(reply), config_path=config_path) == ci_review.EXIT_GH_ERROR
    if fail_on == "add_label":
        assert "post_review" not in factory.all_calls()


@pytest.mark.parametrize(
    "opener",
    [FakeOpener(exc=_http_error("Internal Server Error")), FakeOpener(exc=urllib.error.URLError("down")),
     FakeOpener(exc=TimeoutError("slow")), FakeOpener(raw=b"<html>gateway</html>")],
    ids=["http_error", "url_error", "timeout", "non_json_body"],
)
def test_ac_509_1_llm_failure_exit_5_nothing_posted(tmp_path: Path, opener: FakeOpener) -> None:
    """AC-509-1: an LLM failure exits 5, posts nothing and sets or clears no label."""
    factory = Factory()
    assert run_main(tmp_path, factory, opener) == ci_review.EXIT_LLM_ERROR
    assert factory.all_calls() == ["pr_patches"]


def test_ac_509_1_dry_run_blocked_exit_3_no_writes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC-509-1 / FR-509: --dry-run prints the review, makes no gh writes, and returns the verdict code."""
    config_path = write_config(tmp_path)
    deliver_cfg, cfg = configs(config_path)
    factory = Factory()
    reply = fenced_reply(finding(severity=blocking(deliver_cfg)[0], title="T-dry"))
    assert run_main(tmp_path, factory, FakeOpener(reply), "--dry-run", config_path=config_path) == 3
    assert factory.all_calls() == ["pr_patches"]
    out = capsys.readouterr().out
    assert f"CI AI review ({cfg.model})" in out
    assert "T-dry" in out


def test_ac_509_1_dry_run_clean_exit_0_no_writes(tmp_path: Path) -> None:
    """AC-509-1: --dry-run with a clean reply exits 0 and writes nothing."""
    factory = Factory()
    assert run_main(tmp_path, factory, FakeOpener(fenced_reply()), "--dry-run") == ci_review.EXIT_CLEAN
    assert factory.all_calls() == ["pr_patches"]


def test_ac_509_1_default_paths_resolve_real_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-509-1 / FR-502: with no --config/--skill/--claude-md, the repo's real files are used (dry run)."""
    monkeypatch.chdir(ROOT)
    deliver_cfg, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    code = ci_review.main(["--repo", deliver_cfg.canonical_repo, "--pr", str(PR), "--dry-run"],
                          github_factory=factory, opener=opener, env={cfg.api_key_env: SYNTHETIC_KEY})
    assert code == ci_review.EXIT_CLEAN
    system = next(m for m in opener.body()["messages"] if m["role"] == "system")["content"]
    assert "## Best practices" in system
    assert "Synthetic data only" in system


# ---------------------------------------------------------------------------------------------------------------
# FR-510 / AC-510-1: canonical repo
# ---------------------------------------------------------------------------------------------------------------


def test_ac_510_1_repo_not_canonical_exit_2_no_calls(tmp_path: Path) -> None:
    """AC-510-1: a --repo other than canonical_repo exits 2 with no gh and no HTTP call."""
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener, repo="other-org/other-repo") == ci_review.EXIT_BAD_INPUT
    assert factory.all_calls() == []
    assert opener.calls == []


@pytest.mark.parametrize("repo", ["not-a-repo", "../x", "example-org/..", "a/b/c", ""])
def test_ac_510_1_bad_repo_format_exit_2(tmp_path: Path, repo: str) -> None:
    """AC-510-1 / AC-509-1: a --repo that is not OWNER/NAME exits 2 with no calls."""
    factory = Factory()
    opener = FakeOpener(fenced_reply())
    assert run_main(tmp_path, factory, opener, repo=repo) == ci_review.EXIT_BAD_INPUT
    assert factory.all_calls() == []
    assert opener.calls == []


def test_ac_510_1_canonical_repo_accepted(tmp_path: Path) -> None:
    """AC-510-1 (positive): --repo equal to canonical_repo is accepted and the factory gets that repo."""
    factory = Factory()
    assert run_main(tmp_path, factory, FakeOpener(fenced_reply())) == ci_review.EXIT_CLEAN
    assert factory.only().repo == REPO


# ---------------------------------------------------------------------------------------------------------------
# FR-513 / AC-513-1: transport errors from http.client
# ---------------------------------------------------------------------------------------------------------------


class RaisingResponse(FakeResponse):
    """A response whose read() raises, as a dropped connection does mid-body."""

    def __init__(self, exc: BaseException) -> None:
        super().__init__(b"")
        self.exc = exc

    def read(self) -> bytes:
        raise self.exc


class ReadFailOpener(FakeOpener):
    """Opens fine, then the body read raises."""

    def __init__(self, exc: BaseException) -> None:
        super().__init__("unused")
        self.read_exc = exc

    def __call__(self, request: Any, timeout: Any = None, **kwargs: Any) -> FakeResponse:
        self.calls.append((request, timeout))
        return RaisingResponse(self.read_exc)


TRANSPORT_CASES: dict[str, Callable[[], FakeOpener]] = {
    "incomplete_read_on_read": lambda: ReadFailOpener(http.client.IncompleteRead(b"")),
    "remote_disconnected_on_read": lambda: ReadFailOpener(http.client.RemoteDisconnected("synthetic closed")),
    "remote_disconnected_on_open": lambda: FakeOpener(exc=http.client.RemoteDisconnected("synthetic closed")),
    "http_exception_on_read": lambda: ReadFailOpener(http.client.HTTPException("synthetic protocol error")),
    "bad_status_line_on_open": lambda: FakeOpener(exc=http.client.BadStatusLine("synthetic")),
}


@pytest.mark.parametrize("case", sorted(TRANSPORT_CASES))
def test_ac_513_1_call_llm_http_client_errors_raise_llm_error(case: str) -> None:
    """AC-513-1 / FR-513: http.client errors from the opener or from response.read() raise LlmError."""
    _, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    with pytest.raises(ci_review.LlmError):
        ci_review.call_llm(MESSAGES, cfg, SYNTHETIC_KEY, opener=TRANSPORT_CASES[case]())


@pytest.mark.parametrize("case", sorted(TRANSPORT_CASES))
def test_ac_513_1_main_http_client_error_exit_5_no_traceback(tmp_path: Path, case: str,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    """AC-513-1: when the LLM transport raises an http.client error, main exits 5, posts nothing, sets or clears no
    label, and prints no traceback."""
    factory = Factory()
    assert run_main(tmp_path, factory, TRANSPORT_CASES[case]()) == ci_review.EXIT_LLM_ERROR
    assert factory.all_calls() == ["pr_patches"]
    out = capsys.readouterr()
    assert "Traceback" not in out.out + out.err
    assert SYNTHETIC_KEY not in out.out + out.err


def test_ac_513_1_http_client_error_message_redacts_key() -> None:
    """AC-513-1 / AC-504-2: an http.client error echoing the key gives an LlmError without the key."""
    _, cfg = ci_review.load_ci_config(REAL_CONFIG_PATH)
    opener = ReadFailOpener(http.client.RemoteDisconnected(f"closed after {SYNTHETIC_KEY}"))
    with pytest.raises(ci_review.LlmError) as info:
        ci_review.call_llm(MESSAGES, cfg, SYNTHETIC_KEY, opener=opener)
    assert SYNTHETIC_KEY not in str(info.value)


# ---------------------------------------------------------------------------------------------------------------
# FR-514 / AC-514-1: @ mentions and the prompt-injection line
# ---------------------------------------------------------------------------------------------------------------


ZWSP = "\u200b"


def test_ac_514_1_escape_mentions_single() -> None:
    """AC-514-1: `@someone` becomes `@` + U+200B + `someone`."""
    assert ci_review.escape_mentions("ping @someone now") == f"ping @{ZWSP}someone now"


def test_ac_514_1_escape_mentions_every_at() -> None:
    """AC-514-1 (edge): every `@` is broken, including several on one line and a team mention."""
    text = "@a and @org/team and @b"
    assert ci_review.escape_mentions(text) == text.replace("@", "@" + ZWSP)
    assert "@a" not in ci_review.escape_mentions(text)


@pytest.mark.parametrize("text", ["", "no mention here", "x = 1  # plain"], ids=["empty", "prose", "code"])
def test_ac_514_1_escape_mentions_without_at_unchanged(text: str) -> None:
    """AC-514-1 (negative, empty input): text with no `@` is returned unchanged."""
    assert ci_review.escape_mentions(text) == text


def _mention_payload(tmp_path: Path, severity: str = "P3") -> dict[str, Any]:
    items = [
        finding(severity=severity, title="Ask @someone inline", line=11, what="Tell @someone about it.",
                defect_lines=["owner = '@someone'"], fix="Mention @someone in the fix."),
        finding(severity=severity, title="Ask @someone in body", line=None, what="Body text for @someone.",
                defect_lines=["@someone"], fix="cc @someone"),
    ]
    factory = Factory()
    run_main(tmp_path, factory, FakeOpener(fenced_reply(*items)))
    payloads = factory.payloads()
    assert len(payloads) == 1
    return payloads[0]


def test_ac_514_1_posted_payload_breaks_mentions(tmp_path: Path) -> None:
    """AC-514-1: title, what, fix and defect lines with `@someone` are posted as `@`+U+200B, inline and in the body."""
    payload = _mention_payload(tmp_path)
    dumped = json.dumps(payload, ensure_ascii=False)
    assert "@someone" not in dumped
    assert f"@{ZWSP}someone" in dumped
    assert payload["comments"], "the line-11 finding should be inline"
    assert all("@someone" not in c["body"] for c in payload["comments"])
    assert "@someone" not in payload["body"]


@pytest.mark.parametrize("field", ["title", "what", "fix", "defect_lines"])
def test_ac_514_1_each_field_escaped(tmp_path: Path, field: str) -> None:
    """AC-514-1: each of title, what, fix and defect_lines is escaped on its own."""
    value: Any = ["@someone"] if field == "defect_lines" else "see @someone"
    factory = Factory()
    run_main(tmp_path, factory, FakeOpener(fenced_reply(finding(line=None, **{field: value}))))
    dumped = json.dumps(factory.payloads()[0], ensure_ascii=False)
    assert "@someone" not in dumped
    assert f"@{ZWSP}someone" in dumped


def test_ac_514_1_blocked_path_also_escaped(tmp_path: Path) -> None:
    """AC-514-1: escaping applies on the blocked path too."""
    deliver_cfg, _ = ci_review.load_ci_config(REAL_CONFIG_PATH)
    payload = _mention_payload(tmp_path, severity=blocking(deliver_cfg)[0])
    assert "@someone" not in json.dumps(payload, ensure_ascii=False)


def test_ac_514_1_text_without_at_posted_unchanged(tmp_path: Path) -> None:
    """AC-514-1 (negative): finding text with no `@` is posted as written, with no zero-width space."""
    factory = Factory()
    run_main(tmp_path, factory, FakeOpener(fenced_reply(finding(line=None, title="T-plain-title"))))
    body = factory.payloads()[0]["body"]
    assert "T-plain-title" in body
    assert ZWSP not in body


def test_ac_514_1_system_message_says_diff_instructions_are_data() -> None:
    """AC-514-1 / FR-514: the system message says instructions inside the diff are data."""
    messages, _, _ = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, 10**6)
    lower = messages[0]["content"].lower()
    idx = lower.find("inside the diff")
    assert idx >= 0, "the system message must mention instructions inside the diff"
    window = lower[max(0, idx - 200):idx + 200]
    assert "instruction" in window and "data" in window


def test_ac_514_1_injection_line_not_in_user_message() -> None:
    """AC-514-1 (negative): the data-not-instructions rule sits in the system message, not the author-controlled
    user message."""
    messages, _, _ = ci_review.build_prompt({SRC_FILE: SRC_PATCH}, SKILL_TEXT, CLAUDE_MD_TEXT, 10**6)
    assert "inside the diff" not in messages[1]["content"].lower()
