"""Git pre-push hook: review unpushed commits before they leave the laptop (spec 007, FR-711 to FR-715).

Called by .githooks/pre-push with git's arguments (remote name, URL) and the ref lines on stdin:
    <local ref> <local sha> <remote ref> <remote sha>

For each pushed range it skips commits the Code Review Agent already reviewed (.deliver/reviewed/<sha>.json with
"allow_push": true), and runs `tools/ci_review.py --local` on the rest. Exit 0 lets the push go, exit 1 stops it.
Skip once with `git push --no-verify`; the CI review (spec 005) still runs on the PR.
Developer tooling only: not part of the FWA Detection Agent product.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import ci_review
from post_review import InputError

ZERO_SHA = "0" * 40
ALLOW, STOP = 0, 1
REPO_ROOT = Path(__file__).resolve().parents[1]

Review = Callable[[str], int]


@dataclass(frozen=True)
class RefUpdate:
    local_ref: str
    local_sha: str
    remote_ref: str
    remote_sha: str


def parse_refs(text: str) -> list[RefUpdate]:
    """The ref lines git writes on the hook's stdin; blank lines are ignored."""
    updates = []
    for row in text.splitlines():
        parts = row.split()
        if len(parts) == 4:
            updates.append(RefUpdate(*parts))
    return updates


def review_range(update: RefUpdate, default_base: str, git: ci_review.GitRunner) -> str | None:
    """The commit range to review, or None for a branch delete (FR-712)."""
    if update.local_sha == ZERO_SHA:
        return None
    if update.remote_sha == ZERO_SHA:  # new remote branch: review what it adds on top of the base
        base = git(["merge-base", default_base, update.local_sha]).strip()
        return f"{base}..{update.local_sha}"
    return f"{update.remote_sha}..{update.local_sha}"


def is_reviewed(root: Path, sha: str) -> bool:
    """True when the Code Review Agent's marker for this commit allows the push (FR-713)."""
    path = root / ".deliver" / "reviewed" / f"{sha}.json"
    try:
        marker = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(marker, dict) and marker.get("allow_push") is True


def _default_review(root: Path, config_path: Path) -> Review:
    def review(rng: str) -> int:
        return ci_review.main(["--local", "--range", rng, "--config", str(config_path),
                               "--skill", str(root / ci_review.DEFAULT_SKILL),
                               "--claude-md", str(root / ci_review.DEFAULT_CLAUDE_MD)])
    return review


def _outcome(code: int, rng: str, on_error: str) -> int:
    """Map a ci_review exit code to the hook's exit code (FR-714)."""
    if code == ci_review.EXIT_CLEAN:
        return ALLOW
    if code == ci_review.EXIT_BLOCKED:
        sys.stderr.write(f"pre-push: {rng} has blocking findings. Fix them, or skip once with --no-verify.\n")
        return STOP
    if code == ci_review.EXIT_LLM_ERROR and on_error == "warn":
        sys.stderr.write(f"pre-push: WARNING, {rng} was not reviewed (no key or LLM error). Push allowed; "
                         "the CI review still runs on the PR.\n")
        return ALLOW
    sys.stderr.write(f"pre-push: review of {rng} failed (exit {code}). Push stopped.\n")
    return STOP


def main(argv: list[str] | None = None, stdin: str | None = None, root: Path | None = None,
         config_path: Path | None = None, git_runner: ci_review.GitRunner | None = None,
         review: Review | None = None) -> int:
    root = root or REPO_ROOT
    config_path = config_path or root / ".claude" / "deliver.json"
    git = git_runner or ci_review.run_git
    try:
        cfg = ci_review.load_pre_push_config(config_path)
    except (InputError, OSError, ValueError) as exc:
        sys.stderr.write(f"pre-push: bad pre_push config, push stopped: {exc}\n")
        return STOP
    review = review or _default_review(root, config_path)
    text = sys.stdin.read() if stdin is None else stdin
    for update in parse_refs(text):
        if is_reviewed(root, update.local_sha):
            sys.stderr.write(f"pre-push: {update.local_sha[:12]} already reviewed by the Code Review Agent, "
                             "skipping the local review.\n")
            continue
        try:
            rng = review_range(update, cfg.default_base, git)
        except ci_review.GitError as exc:
            sys.stderr.write(f"pre-push: {exc}. Push stopped.\n")
            return STOP
        if rng is None:
            continue
        if _outcome(review(rng), rng, cfg.on_error) == STOP:
            return STOP
    return ALLOW


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
