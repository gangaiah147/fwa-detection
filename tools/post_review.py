"""Post the agent review on a PR and set its verdict (spec 004, FR-421 to FR-428).

Reads the Code Review Agent's findings JSON and the Build Agent's JSON, posts one PR review with
inline comments on diff lines, and marks the PR blocked (label, draft) or clean (ready, reviewers).

Usage:
    python tools/post_review.py --repo OWNER/NAME --pr N --findings F.json --build B.json \
        [--config .claude/deliver.json] [--dry-run]

Exit codes: 0 clean, 3 blocked, 2 bad input (nothing posted), 4 a GitHub step failed.
Developer tooling only: not part of the FWA Detection Agent product.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SEVERITIES = ("P0", "P1", "P2", "P3")
GATE_RESULTS = ("PASS", "FAIL", "SKIPPED")
EXIT_CLEAN, EXIT_BAD_INPUT, EXIT_BLOCKED, EXIT_GH_ERROR = 0, 2, 3, 4
DEFAULT_CONFIG = Path(".claude/deliver.json")
ARTICLE_VIII_LINE = "A person must review and merge this PR. Agent findings are advice (Article VIII)."
LABEL_COLOR = "B60205"
GH_TIMEOUT_SECONDS = 60

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_REPO = re.compile(r"^(?!\.{1,2}/)[A-Za-z0-9_.-]+/(?!\.{1,2}$)[A-Za-z0-9_.-]+$")  # no "." or ".." segment


class InputError(ValueError):
    """A findings, build or config file is malformed. The message names the field or value."""


class GhError(RuntimeError):
    """A gh command failed. The message holds gh's stderr, which never contains the token."""


@dataclass(frozen=True)
class Finding:
    severity: str
    title: str
    file: str
    line: int | None
    what: str
    defect_lines: tuple[str, ...]
    fix: str


@dataclass(frozen=True)
class Gate:
    gate: str
    result: str
    evidence: str


@dataclass(frozen=True)
class BuildReport:
    overall: str
    sha: str
    gates: tuple[Gate, ...]


@dataclass(frozen=True)
class DeliverConfig:
    block_on: frozenset[str]
    reviewers: tuple[str, ...]
    blocked_label: str
    max_implement_attempts: int
    canonical_repo: str


# --------------------------------------------------------------------------------------------- parsing


def _load_json(text: str, what: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(f"{what}: not valid JSON ({exc.msg} at line {exc.lineno})") from exc


def _field(obj: dict[str, Any], key: str, kind: type | tuple[type, ...], where: str) -> Any:
    if key not in obj:
        raise InputError(f"{where}: missing field '{key}'")
    value = obj[key]
    if not isinstance(value, kind) or isinstance(value, bool) and kind is not bool:
        raise InputError(f"{where}: field '{key}' has the wrong type")
    return value


def _str_list(obj: dict[str, Any], key: str, where: str) -> tuple[str, ...]:
    values = _field(obj, key, list, where)
    if not all(isinstance(v, str) for v in values):
        raise InputError(f"{where}: field '{key}' must be a list of strings")
    return tuple(values)


def load_config(path: Path) -> DeliverConfig:
    """Read .claude/deliver.json (FR-428)."""
    with path.open(encoding="utf-8") as f:
        raw = _load_json(f.read(), str(path))
    if not isinstance(raw, dict):
        raise InputError(f"{path}: top level must be an object")
    where = str(path)
    block_on = _str_list(raw, "block_on", where)
    unknown = sorted(set(block_on) - set(SEVERITIES))
    if unknown:
        raise InputError(f"{where}: block_on has unknown severity {', '.join(unknown)}")
    attempts = _field(raw, "max_implement_attempts", int, where)
    if attempts < 1:
        raise InputError(f"{where}: max_implement_attempts must be at least 1")
    label = _field(raw, "blocked_label", str, where)
    if not label.strip():
        raise InputError(f"{where}: blocked_label must not be empty")
    return DeliverConfig(
        block_on=frozenset(block_on),
        reviewers=_str_list(raw, "reviewers", where),
        blocked_label=label,
        max_implement_attempts=attempts,
        canonical_repo=_field(raw, "canonical_repo", str, where),
    )


def parse_findings(text: str) -> list[Finding]:
    """Parse {"findings": [...]} from the Code Review Agent (FR-413, FR-421)."""
    raw = _load_json(text, "findings")
    if not isinstance(raw, dict):
        raise InputError("findings: top level must be an object with a 'findings' list")
    items = _field(raw, "findings", list, "findings")
    findings = []
    for i, item in enumerate(items):
        where = f"findings[{i}]"
        if not isinstance(item, dict):
            raise InputError(f"{where}: must be an object")
        severity = _field(item, "severity", str, where)
        if severity not in SEVERITIES:
            raise InputError(f"{where}: unknown severity '{severity}' (expected one of {', '.join(SEVERITIES)})")
        if "line" not in item:
            raise InputError(f"{where}: missing field 'line'")
        line = item["line"]
        if line is not None and (not isinstance(line, int) or isinstance(line, bool) or line < 1):
            raise InputError(f"{where}: field 'line' must be a positive integer or null")
        findings.append(Finding(
            severity=severity,
            title=_field(item, "title", str, where),
            file=_field(item, "file", str, where),
            line=line,
            what=_field(item, "what", str, where),
            defect_lines=_str_list(item, "defect_lines", where),
            fix=_field(item, "fix", str, where),
        ))
    return findings


def parse_build(text: str) -> BuildReport:
    """Parse the Build Agent's JSON block (FR-414, FR-421)."""
    raw = _load_json(text, "build")
    if not isinstance(raw, dict):
        raise InputError("build: top level must be an object")
    overall = _field(raw, "overall", str, "build")
    if overall not in ("PASS", "FAIL"):
        raise InputError(f"build: unknown overall '{overall}' (expected PASS or FAIL)")
    raw_gates = _field(raw, "gates", list, "build")
    if not raw_gates:
        raise InputError("build: field 'gates' must not be empty")
    gates = []
    for i, item in enumerate(raw_gates):
        where = f"build.gates[{i}]"
        if not isinstance(item, dict):
            raise InputError(f"{where}: must be an object")
        result = _field(item, "result", str, where)
        if result not in GATE_RESULTS:
            raise InputError(f"{where}: unknown result '{result}' (expected one of {', '.join(GATE_RESULTS)})")
        gates.append(Gate(gate=_field(item, "gate", str, where), result=result,
                          evidence=_field(item, "evidence", str, where)))
    return BuildReport(overall=overall, sha=_field(raw, "sha", str, "build"), gates=tuple(gates))


# --------------------------------------------------------------------------------------------- verdict and review


def commentable_lines(patch: str | None) -> set[int]:
    """New-side line numbers of added and context lines in one file's unified diff (FR-423)."""
    lines: set[int] = set()
    if not patch:
        return lines
    new_line: int | None = None
    for row in patch.split("\n"):  # not splitlines(): form feed or U+2028 inside a line must not split it
        row = row.removesuffix("\r")
        if not row and new_line is None:
            continue
        header = _HUNK.match(row)
        if header:
            new_line = int(header.group(1))
            continue
        if new_line is None or row.startswith(("-", "\\")):
            continue
        lines.add(new_line)  # "+" added line, " " context line, or a bare empty context line
        new_line += 1
    return lines


def is_blocked(findings: Iterable[Finding], build: BuildReport | None, config: DeliverConfig) -> bool:
    """Blocked if any finding is in block_on, or the build or any gate is not PASS (FR-422).

    build is None for the CI reviewer, whose build gates are separate checks (spec 005 FR-507).
    """
    if build is not None and (build.overall != "PASS" or any(g.result != "PASS" for g in build.gates)):
        return True
    return any(f.severity in config.block_on for f in findings)


def _fence(lines: Iterable[str]) -> str:
    text = "\n".join(lines)
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}\n{fence}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


DEFAULT_HEADING = "Agent review"
DEFAULT_FOOTER = "Code Review Agent (github-code-review skill)"


def _comment_body(f: Finding, footer: str = DEFAULT_FOOTER) -> str:
    parts = [f"**[{f.severity}] {f.title}**", "", f"**What is wrong:** {f.what}"]
    if f.defect_lines:
        parts += ["", "**Lines of defect:**", _fence(f.defect_lines)]
    parts += ["", f"**Suggested fix:** {f.fix}", "", f"_{footer}_"]
    return "\n".join(parts)


def _review_body(blocked: bool, findings: list[Finding], off_diff: list[Finding], build: BuildReport | None,
                 config: DeliverConfig, heading: str, footer: str) -> str:
    verdict = "BLOCKED" if blocked else "CLEAN: ready for human review"
    counts = " | ".join(f"{s}: {sum(f.severity == s for f in findings)}" for s in SEVERITIES)
    block_on = ", ".join(s for s in SEVERITIES if s in config.block_on) or "none"
    parts = [
        f"## {heading}: {verdict}",
        "",
        f"Findings: {counts}. Blocking severities (`block_on` in `.claude/deliver.json`): {block_on}.",
    ]
    if build is not None:
        parts += [
            "",
            f"### Build Agent at `{build.sha}`: {build.overall}",
            "",
            "| Gate | Result | Evidence |",
            "|---|---|---|",
        ]
        parts += [f"| {_cell(g.gate)} | {g.result} | {_cell(g.evidence)} |" for g in build.gates]
    if off_diff:
        parts += ["", "### Findings not on a changed line", ""]
        for f in off_diff:
            where = f"`{f.file}:{f.line}`" if f.line is not None else f"`{f.file}`"
            parts += [f"- {where}", "", "  " + _comment_body(f, footer).replace("\n", "\n  "), ""]
    parts += ["", ARTICLE_VIII_LINE]
    return "\n".join(parts)


def build_review(findings: list[Finding], build: BuildReport | None, patches: dict[str, str | None],
                 config: DeliverConfig, *, heading: str = DEFAULT_HEADING,
                 footer: str = DEFAULT_FOOTER) -> dict[str, Any]:
    """One COMMENT review: inline comments on diff lines, every other finding in the body (FR-423, FR-424).

    build None omits the Build Agent table; heading and footer name the reviewer (spec 005 FR-507).
    """
    commentable = {path: commentable_lines(patch) for path, patch in patches.items()}
    comments, off_diff = [], []
    for f in sorted(findings, key=lambda x: SEVERITIES.index(x.severity)):
        if f.line is not None and f.line in commentable.get(f.file, set()):
            comments.append({"path": f.file, "line": f.line, "side": "RIGHT", "body": _comment_body(f, footer)})
        else:
            off_diff.append(f)
    body = _review_body(is_blocked(findings, build, config), findings, off_diff, build, config, heading, footer)
    return {"event": "COMMENT", "body": body, "comments": comments}


# --------------------------------------------------------------------------------------------- GitHub


Runner = Callable[[list[str], str | None], str]


def _describe(args: list[str]) -> str:
    """Short command text for error messages. Arguments never hold the token: gh reads it from its own store."""
    text = " ".join(args)
    return text if len(text) <= 120 else text[:117] + "..."


def run_gh(args: list[str], stdin: str | None = None) -> str:
    """Run gh with an argument list, never a shell (FR-427). Raises GhError on a non-zero exit."""
    try:
        done = subprocess.run(args, input=stdin, capture_output=True, text=True, check=True,
                              timeout=GH_TIMEOUT_SECONDS)
    except subprocess.CalledProcessError as exc:
        raise GhError(f"{_describe(args)} failed: {(exc.stderr or '').strip()}") from exc
    except subprocess.TimeoutExpired as exc:
        raise GhError(f"{_describe(args)} timed out after {GH_TIMEOUT_SECONDS} s") from exc
    return done.stdout


class GitHub:
    """Every gh call the tool makes. The runner is injected so tests need no network."""

    def __init__(self, repo: str, runner: Runner = run_gh) -> None:
        self.repo = repo
        self._runner = runner

    def _run(self, args: list[str], stdin: str | None) -> str:
        """Run one gh command; every failure names the command (AC-426-2)."""
        try:
            return self._runner(args, stdin)
        except GhError as exc:
            described = _describe(args)
            if str(exc).startswith(described):
                raise
            raise GhError(f"{described}: {exc}") from exc

    def pr_patches(self, pr: int) -> dict[str, str | None]:
        out = self._run(["gh", "api", "--paginate", f"repos/{self.repo}/pulls/{pr}/files",
                         "--jq", ".[] | {filename, patch}"], None)
        patches: dict[str, str | None] = {}
        for row in out.splitlines():
            if row.strip():
                item = json.loads(row)
                patches[item["filename"]] = item.get("patch")
        return patches

    def post_review(self, pr: int, payload: dict[str, Any]) -> None:
        self._run(["gh", "api", "-X", "POST", f"repos/{self.repo}/pulls/{pr}/reviews", "--input", "-"],
                  json.dumps(payload))

    def pr_state(self, pr: int) -> tuple[bool, frozenset[str]]:
        """(is_draft, label names) of the PR."""
        out = self._run(["gh", "pr", "view", str(pr), "--repo", self.repo, "--json", "isDraft,labels"], None)
        data = json.loads(out)
        return bool(data["isDraft"]), frozenset(label["name"] for label in data.get("labels") or [])

    def add_label(self, pr: int, label: str) -> None:
        """Add one label if absent. Touches nothing else on the PR (spec 005 FR-508)."""
        _, labels = self.pr_state(pr)
        if label not in labels:
            self._run(["gh", "label", "create", label, "--repo", self.repo, "--color", LABEL_COLOR, "--force"], None)
            self._run(["gh", "pr", "edit", str(pr), "--repo", self.repo, "--add-label", label], None)

    def remove_label(self, pr: int, label: str) -> None:
        """Remove one label if present. Touches nothing else on the PR (spec 005 FR-508)."""
        _, labels = self.pr_state(pr)
        if label in labels:
            self._run(["gh", "pr", "edit", str(pr), "--repo", self.repo, "--remove-label", label], None)

    def mark_blocked(self, pr: int, label: str) -> None:
        """Label the PR and put it in draft, changing only what differs (FR-425, AC-425-1)."""
        is_draft, labels = self.pr_state(pr)
        if label not in labels:
            self._run(["gh", "label", "create", label, "--repo", self.repo, "--color", LABEL_COLOR, "--force"], None)
            self._run(["gh", "pr", "edit", str(pr), "--repo", self.repo, "--add-label", label], None)
        if not is_draft:
            self._run(["gh", "pr", "ready", str(pr), "--repo", self.repo, "--undo"], None)

    def mark_clean(self, pr: int, label: str, reviewers: tuple[str, ...]) -> None:
        """Remove the label, mark ready, request reviewers, changing only what differs (FR-425, AC-425-1)."""
        is_draft, labels = self.pr_state(pr)
        if label in labels:
            self._run(["gh", "pr", "edit", str(pr), "--repo", self.repo, "--remove-label", label], None)
        if is_draft:
            self._run(["gh", "pr", "ready", str(pr), "--repo", self.repo], None)
        if reviewers:
            self._run(["gh", "pr", "edit", str(pr), "--repo", self.repo, "--add-reviewer", ",".join(reviewers)], None)


# --------------------------------------------------------------------------------------------- CLI


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Post the agent review on a PR and set its verdict (spec 004).")
    p.add_argument("--repo", required=True, help="OWNER/NAME")
    p.add_argument("--pr", required=True, type=int)
    p.add_argument("--findings", required=True, type=Path)
    p.add_argument("--build", required=True, type=Path)
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    p.add_argument("--dry-run", action="store_true", help="read the diff, print the review, post nothing")
    return p.parse_args(argv)


def _read(path: Path) -> str:
    try:
        with path.open(encoding="utf-8") as f:
            return f.read()
    except OSError as exc:
        raise InputError(f"{path}: cannot read ({exc.strerror})") from exc


def main(argv: list[str] | None = None, github_factory: Callable[[str], GitHub] = GitHub) -> int:
    args = _args(argv)
    try:
        if not _REPO.match(args.repo):
            raise InputError(f"--repo '{args.repo}' is not OWNER/NAME")
        if args.pr < 1:
            raise InputError("--pr must be a positive number")
        config = load_config(args.config)
        if args.repo != config.canonical_repo:
            raise InputError(f"--repo '{args.repo}' is not canonical_repo '{config.canonical_repo}' in {args.config}")
        findings = parse_findings(_read(args.findings))
        build = parse_build(_read(args.build))
    except (InputError, OSError) as exc:
        sys.stderr.write(f"bad input, nothing posted: {exc}\n")
        return EXIT_BAD_INPUT

    blocked = is_blocked(findings, build, config)
    verdict = "BLOCKED" if blocked else "CLEAN"
    gh = github_factory(args.repo)
    step = "pr_patches"
    try:
        payload = build_review(findings, build, gh.pr_patches(args.pr), config)
        if args.dry_run:
            sys.stdout.write(json.dumps(payload, indent=2) + f"\nverdict: {verdict}\n")
            return EXIT_BLOCKED if blocked else EXIT_CLEAN
        if blocked:  # fail closed: block the PR before posting, so a later failure leaves it blocked (FR-426)
            step = "mark_blocked"
            gh.mark_blocked(args.pr, config.blocked_label)
            step = "post_review"
            gh.post_review(args.pr, payload)
        else:
            step = "post_review"
            gh.post_review(args.pr, payload)
            step = "mark_clean"
            gh.mark_clean(args.pr, config.blocked_label, config.reviewers)
    except (GhError, json.JSONDecodeError, KeyError) as exc:
        sys.stderr.write(f"GitHub step '{step}' failed, PR #{args.pr} may be partly updated: {exc}\n")
        return EXIT_GH_ERROR

    sys.stdout.write(f"PR #{args.pr}: {verdict}. {len(payload['comments'])} inline comment(s), "
                     f"{len(findings) - len(payload['comments'])} in the review body.\n")
    return EXIT_BLOCKED if blocked else EXIT_CLEAN


if __name__ == "__main__":
    sys.exit(main())
