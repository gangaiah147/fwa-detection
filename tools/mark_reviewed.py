"""Record that the Code Review Agent reviewed HEAD (spec 007, FR-721).

Writes .deliver/reviewed/<HEAD sha>.json (git-ignored) from the agent's findings JSON:
    {"sha", "verdict": "CLEAN" | "BLOCKED", "allow_push", "reviewed_at"}

`allow_push` is true when no finding is in the top-level `block_on`, or with --allow-blocked, which only /deliver
uses: its PR stays draft and labelled `blocked`. The Claude push guard (tools/guard_push.py) and the git pre-push
hook (tools/pre_push.py) read the marker.

Usage: python tools/mark_reviewed.py --findings PATH [--allow-blocked] [--config .claude/deliver.json]
Exit codes: 0 marker written, 2 bad input (nothing written).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import ci_review
import post_review as pr

EXIT_OK, EXIT_BAD_INPUT = 0, 2
REPO_ROOT = Path(__file__).resolve().parents[1]


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Record a Code Review Agent review of HEAD (spec 007).")
    p.add_argument("--findings", type=Path, required=True)
    p.add_argument("--allow-blocked", action="store_true", help="allow the push even when blocked (/deliver only)")
    p.add_argument("--config", type=Path, default=None)
    return p.parse_args(argv)


def main(argv: list[str] | None = None, root: Path | None = None,
         git_runner: ci_review.GitRunner | None = None) -> int:
    args = _args(argv)
    root = root or REPO_ROOT
    git = git_runner or ci_review.run_git
    try:
        config = pr.load_config(args.config or root / pr.DEFAULT_CONFIG)
        findings = pr.parse_findings(pr._read(args.findings))
        sha = git(["rev-parse", "HEAD"]).strip()
    except (pr.InputError, OSError, ValueError, ci_review.GitError) as exc:
        sys.stderr.write(f"bad input, no marker written: {exc}\n")
        return EXIT_BAD_INPUT
    blocked = pr.is_blocked(findings, None, config)
    marker = {"sha": sha, "verdict": "BLOCKED" if blocked else "CLEAN",
              "allow_push": (not blocked) or args.allow_blocked,
              "reviewed_at": datetime.now(UTC).isoformat(timespec="seconds")}
    path = root / ".deliver" / "reviewed" / f"{sha}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(f"{sha[:12]}: {marker['verdict']}, push {'allowed' if marker['allow_push'] else 'not allowed'}."
                     f" Marker: {path}\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
