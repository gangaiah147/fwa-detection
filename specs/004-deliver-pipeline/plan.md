# Plan: Coordinated delivery (`/deliver`)

| Field | Value |
|---|---|
| Feature | 004-deliver-pipeline |
| Spec | [spec.md](spec.md) |
| Status | DRAFT (2026-12-14) |

## 1. Components

| Component | File | Requirements |
|---|---|---|
| Coordinator command | `.claude/commands/deliver.md` | FR-401 to FR-407 |
| Settings | `.claude/deliver.json` | FR-404, FR-422, FR-425, FR-428 |
| Review standard | `.claude/skills/github-code-review/SKILL.md` (the team's skill, unchanged) | FR-411, FR-412 |
| Code Review Agent | `.claude/agents/code-reviewer.md`: follows the skill, adds project checks, emits JSON | FR-411 to FR-415 |
| Build Agent | `.claude/agents/build-agent.md`: emits JSON | FR-414, FR-415 |
| Posting tool | `tools/post_review.py` (standard library only) | FR-421 to FR-428 |
| Review gate | `.github/workflows/review-gate.yml` | FR-431 to FR-433 |

## 2. Flow

```mermaid
sequenceDiagram
  actor Dev as Developer
  participant C as /deliver (coordinator)
  participant TW as Test Writer
  participant CR as Code Review Agent<br/>(github-code-review skill)
  participant BA as Build Agent
  participant T as tools/post_review.py
  participant GH as GitHub

  Dev->>C: /deliver 001 T060
  C->>Dev: plan, wait for OK
  C->>TW: write failing tests
  C->>C: implement until green (max attempts)
  C->>CR: review base...HEAD
  CR-->>C: report + findings JSON
  C->>BA: run gates
  BA-->>C: report + build JSON
  C->>C: append findings to review.md, commit
  C->>GH: push branch, open DRAFT PR
  C->>T: findings.json, build.json, PR number
  T->>GH: one review, inline comments on diff lines
  alt blocked (P0/P1 or a gate not PASS)
    T->>GH: label "blocked", keep draft
    GH-->>Dev: Review gate check fails, notification
  else clean
    T->>GH: remove "blocked", mark ready, request reviewers
    GH-->>Dev: reviewers notified
  end
```

## 3. `tools/post_review.py` interface

```python
SEVERITIES = ("P0", "P1", "P2", "P3")
GATE_RESULTS = ("PASS", "FAIL", "SKIPPED")
EXIT_CLEAN, EXIT_BAD_INPUT, EXIT_BLOCKED, EXIT_GH_ERROR = 0, 2, 3, 4

class InputError(ValueError): ...           # message names the field or value at fault
class GhError(RuntimeError): ...            # a gh call failed; message names the command

@dataclass(frozen=True)
class Finding:  severity: str; title: str; file: str; line: int | None; what: str; defect_lines: tuple[str, ...]; fix: str
@dataclass(frozen=True)
class Gate:     gate: str; result: str; evidence: str
@dataclass(frozen=True)
class BuildReport: overall: str; sha: str; gates: tuple[Gate, ...]
@dataclass(frozen=True)
class DeliverConfig: block_on: frozenset[str]; reviewers: tuple[str, ...]; blocked_label: str; max_implement_attempts: int; canonical_repo: str

def load_config(path: Path) -> DeliverConfig
def parse_findings(text: str) -> list[Finding]        # {"findings": [ ... ]}; [] allowed
def parse_build(text: str) -> BuildReport              # {"overall": ..., "sha": ..., "gates": [ ... ]}
def commentable_lines(patch: str | None) -> set[int]   # new-side line numbers of added and context lines
def is_blocked(findings, build, config) -> bool
def build_review(findings, build, patches: dict[str, str | None], config) -> dict
    # {"event": "COMMENT", "body": str, "comments": [{"path", "line", "side": "RIGHT", "body"}]}

Runner = Callable[[list[str], str | None], str]        # (args, stdin) -> stdout; raises on non-zero exit
class GitHub:                                          # all gh calls; runner injected for tests
    def __init__(self, repo: str, runner: Runner = run_gh) -> None
    def pr_patches(self, pr: int) -> dict[str, str | None]
    def pr_state(self, pr: int) -> tuple[bool, frozenset[str]]   # (is_draft, labels)
    def post_review(self, pr: int, payload: dict) -> None
    def mark_blocked(self, pr: int, label: str) -> None
    def mark_clean(self, pr: int, label: str, reviewers: tuple[str, ...]) -> None

def main(argv: list[str] | None = None, github_factory: Callable[[str], GitHub] = GitHub) -> int
```

CLI: `python tools/post_review.py --repo OWNER/NAME --pr N --findings F.json --build B.json [--config .claude/deliver.json] [--dry-run]`. `--dry-run` reads the PR diff (read-only), prints the payload and verdict, and posts or changes nothing.

`gh` commands used:

| Purpose | Command |
|---|---|
| Diff per file | `gh api --paginate repos/{repo}/pulls/{pr}/files --jq '.[] \| {filename, patch}'` (one JSON object per line) |
| Post review | `gh api -X POST repos/{repo}/pulls/{pr}/reviews --input -` |
| Ensure label exists | `gh label create {label} --repo {repo} --color B60205 --force` |
| Blocked | `gh pr edit {pr} --repo {repo} --add-label {label}`, then `gh pr ready {pr} --repo {repo} --undo` |
| Clean | `gh pr edit {pr} --repo {repo} --remove-label {label}`, `gh pr ready {pr} --repo {repo}`, `gh pr edit {pr} --repo {repo} --add-reviewer a,b` |

| PR state | `gh pr view {pr} --repo {repo} --json isDraft,labels` |

`mark_blocked` and `mark_clean` call `pr_state` first and run only the commands that change something: no `ready --undo` on a draft, no `--remove-label` when the label is absent, no `ready` on a ready PR (AC-425-1). Any `gh` error raises `GhError`; `main` turns it into exit 4 (AC-426-2). Order in `main`: blocked means `mark_blocked` then `post_review` (fail closed); clean means `post_review` then `mark_clean`.

## 4. Key decisions
- **One review run, two outputs.** The same findings feed `review.md` (code review) and the PR comments (PR review). Running the skill twice on the same diff would cost twice and could disagree with itself.
- **A deterministic tool posts, not an agent.** Which comment goes on which line, and the verdict, are plain code with tests. The agents stay read-only, as the skill requires.
- **Draft PR every time.** Work is visible and backed up even when blocked. The `blocked` label plus a required `Review gate` check stop a merge.
- **P0 and P1 block by default.** P2 and P3 are posted but don't block. Change `block_on` in `.claude/deliver.json` to include `P2` for a stricter gate. No code change needed.
- **Label as the gate signal.** Labels are visible, a person can clear one after deciding a finding is a false alarm, and the check reruns on `labeled`/`unlabeled`.
- **Notification through the failing check.** GitHub doesn't notify you of your own activity, but it does notify you of failed workflow runs you triggered.
- **Standard library only** for the tool (`json`, `subprocess`, `argparse`, `dataclasses`, `re`). It runs with the project's existing venv.

## 5. Risks
- **The JSON block may be malformed.** The tool rejects it (exit 2) and posts nothing, and `/deliver` reports the agent's raw text. The coordinator can rerun the agent once.
- **Comments on lines outside the diff.** GitHub rejects inline comments outside a diff hunk, so those findings go in the review body (FR-423).
- **A person clears `blocked` without fixing.** This is allowed on purpose (false alarms), and it's visible in the PR timeline.
