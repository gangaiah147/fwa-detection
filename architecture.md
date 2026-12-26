# Architecture: the agents and how they fit

The **FWA Detection Agent** runs at **runtime** inside the product. It uses rules, peer statistics and one anomaly model, with no LLM. The other agents work at **development time** in Claude Code or GitHub Actions: Test Writer, Code Review, Build and GitOps, plus the CI AI reviewer. The development-time agents never touch claim data or production decisions. They shape and check the code that becomes the FWA Detection Agent. Dashed lines are optional or not built yet.

## 1. How the agents relate

```mermaid
flowchart TB
  subgraph SDD["Source of truth"]
    CON[constitution.md]
    SPEC["spec.md<br/>acceptance criteria"]
    TASKS[tasks.md]
  end

  subgraph DEV["Development time (Claude Code on the laptop)"]
    TW["Test Writer Agent<br/>writes tests/ only"]
    DEVR["Developer + Claude<br/>/implement or /deliver"]
    CR["Code Review Agent<br/>read-only, P0 to P3"]
    BA["Build Agent<br/>CI gates locally, read-only"]
    PP["Review before push (007)<br/>git pre-push hook + Claude push guard"]
    MEM["claude-mem plugin<br/>optional, local memory"]
  end

  subgraph GH["GitHub"]
    PRV["PR reviews<br/>/deliver review (blocked)<br/>CI AI review, Groq (ai-blocked)"]
    COP["Copilot review<br/>advisory, needs Copilot Pro"]
    CI["CI: lint, tests, image checks"]
    EVAL["Detection eval gate<br/>001 T060 / 003 T313, not built"]
    HUM["Person approves and merges"]
  end

  subgraph RUN["Runtime in Rancher (product, no LLM, no API key)"]
    FWA["FWA Detection Agent<br/>api container, src/fwa_agent/<br/>rules + peers + anomaly + risk score"]
    DB[("fwa.db<br/>claims, results, queue,<br/>reference data, live thresholds")]
    SQLC["db-console sidecar<br/>SQL in browser or terminal"]
    Q[Investigator queue]
    INV[SIU investigator]
    AUD[(Audit log)]
    MCP["MCP server, run_fwa_agent<br/>001 T040, not built"]
  end

  CON --> TW & CR & DEVR
  SPEC --> TW & CR & DEVR
  TASKS --> TW & DEVR
  TW -- "failing tests from ACs" --> DEVR
  DEVR -- "code change" --> CR --> BA --> PP
  MEM -.-> DEVR
  PP -- "push" --> PRV
  PRV --> CI --> HUM
  COP -.-> HUM
  EVAL -.-> HUM
  HUM -- "merged code, GitOps PR, Argo CD" --> FWA

  UP["Claim / batch upload<br/>API"] --> FWA
  FWA <--> DB
  SQLC <--> DB
  FWA -- "risk score, category, reasons" --> Q
  FWA --> AUD
  Q --> INV
  INV -- "Confirmed / Not fraud / Needs info" --> AUD
  INV -. "asks in chat" .-> MCP
  MCP -. "read-only call" .-> FWA
  MCP -.-> AUD
```

| Relationship | Meaning |
|---|---|
| Spec -> Test Writer | Every acceptance criterion becomes at least one failing test. |
| Test Writer -> Developer | Tests define "done" for the task (TDD). |
| Developer -> Code Review -> Build | Every change is reviewed against spec and constitution, then CI's gates run locally. |
| Review before push | Nothing leaves the laptop unreviewed: a P0/P1 stops the push (section 10). |
| PR reviews -> Person | The `/deliver` and CI AI reviews can block a PR; only a person merges. Copilot only comments. |
| FWA Detection Agent <-> fwa.db | Reference data and thresholds are read from the database on every upload (section 9). |
| FWA Detection Agent -> Investigator | The agent flags and explains; the investigator decides. |

## 2. FWA Detection Agent pipeline (runtime)

```mermaid
flowchart LR
  S1[1 Intake] --> S2{2 Validate}
  S2 -- invalid --> REJ[Reject with reason + audit]
  S2 -- valid --> S3[3 Claim rules R1 R2 R4 R5 R6 R8]
  S3 --> S4[4 Peer z-scores + R3 R7 P1]
  S4 --> S5[5 Isolation Forest]
  S5 --> S6[6 Risk score 0 to 100]
  S6 --> S7[7 Classify: category + decision]
  S7 --> S8[8 Explain: template summary]
  S8 --> S9[9 Queue + audit log]
```

| Step | Module (planned) | Output |
|---|---|---|
| 1 Intake | `src/fwa_agent/intake.py` | Parsed claim lines |
| 2 Validate | `src/fwa_agent/validate.py` | Valid lines, or rejection with reason |
| 3 Rules | `src/fwa_agent/rules/` | Claim-level rule hits (R1, R2, R4, R5, R6, R8) |
| 4 Peers | `src/fwa_agent/peers.py` | Provider z-scores vs specialty, peer rule hits (R3, R7, P1) |
| 5 Anomaly | `src/fwa_agent/anomaly.py` | Provider anomaly score |
| 6 Risk score | `src/fwa_agent/scoring.py` | 0 to 100 score |
| 7 Classify | `src/fwa_agent/classify.py` | Likely category + decision band |
| 8 Explain | `src/fwa_agent/explain.py` | Case summary |
| 9 Queue + log | `src/fwa_agent/queue.py` | Queue entry + audit record |

## 3. Development loop per task

```mermaid
sequenceDiagram
  actor Dev as Developer
  participant TW as Test Writer Agent
  participant AI as AI assistant
  participant CR as Code Review Agent
  actor Rev as Human reviewer
  participant CI as CI

  Dev->>TW: Write tests for task T0xx (spec ID)
  TW-->>Dev: Failing tests under tests/
  Dev->>AI: /implement T0xx
  AI-->>Dev: Code change, tests pass
  Dev->>CR: Review the change
  CR-->>Dev: Findings P0 to P3
  Dev->>Dev: Fix P0/P1, /review records findings
  Dev->>Dev: git push: pre-push review (spec 007)
  Dev->>Rev: Open PR (/deliver and CI AI review comment on it)
  Rev->>CI: Approve
  CI-->>Rev: Lint, tests and image checks pass, merge allowed (eval gate planned)
```

## 4. Runtime sequence

Summary below. Full sequence with intake, store, population and step detail: [specs/001-fwa-detection-agent/plan.md](specs/001-fwa-detection-agent/plan.md) section 4. Peer rules R3, R7 and P1 run in step 4 (spec 001, CL-03).

```mermaid
sequenceDiagram
  actor U as Analyst
  participant API as API / Dashboard
  participant A as FWA Detection Agent
  participant Q as Queue
  participant L as Audit log
  actor I as Investigator

  U->>API: Upload claim batch
  API->>A: run(batch)
  A->>A: Steps 2 to 8
  A->>Q: Enqueue HIGH and MEDIUM results
  A->>L: Write result + config version
  I->>Q: Open flag
  I->>L: Record decision
```

## 5. Environment

Developers use WSL (Ubuntu) and Rancher Desktop (containerd or dockerd) for containers. Setup: [docs/day1/setup-wsl-rancher.md](docs/day1/setup-wsl-rancher.md).

## 6. Delivery: Build Agent, CI and GitOps (spec 003)

Two more development-time agents carry a reviewed change to the cluster. Neither merges, approves or changes the cluster: Git is the only path, and a person merges every PR. Details: [specs/003-build-gitops-agents/spec.md](specs/003-build-gitops-agents/spec.md).

```mermaid
flowchart LR
  CR[Code Review Agent] --> BA["Build Agent<br/>local gates, read-only"]
  BA --> PR[PR] --> CI["CI: lint, tests,<br/>image checks"] --> H1[Person merges]
  H1 --> GHCR[("GHCR<br/>sha-commit")]
  GHCR --> GA["GitOps Agent<br/>PR: newTag only"] --> H2[Person merges]
  H2 --> ARGO["Argo CD<br/>in Rancher"] --> K8S["fwa-poc namespace<br/>FWA Detection Agent"]
```

| Agent or app | Does | Never does |
|---|---|---|
| Build Agent | Runs CI's gates locally and reports PASS/FAIL | Edit files, commit, push, push images, change the cluster |
| CI (GitHub Actions) | Gates every PR; pushes `sha-<commit>` image on `main` | Push images from PRs, use secrets beyond `GITHUB_TOKEN` |
| GitOps Agent | Opens a PR changing `newTag` in `deploy/kustomization.yaml`; reports Argo CD status | Merge, approve, push to `main`, change the cluster |
| Argo CD | Syncs `deploy/` on `main` to the cluster | Prune resources (protects the audit log) |

## 7. Coordination: `/deliver` (spec 004)

The agents don't call each other. The developer's Claude Code session runs `/deliver <feature> <task>`, which calls them in a fixed order and does the git and GitHub steps. Each agent keeps its lane. Details: [specs/004-deliver-pipeline/spec.md](specs/004-deliver-pipeline/spec.md).

```mermaid
flowchart TB
  START["/deliver 001 T060"] --> PRE{"clean tree,<br/>task + IDs exist?"}
  PRE -- no --> STOP0[STOP, nothing written]
  PRE -- yes --> PLAN[Plan, person says OK]
  PLAN --> TW["Test Writer<br/>failing tests"] --> IMP["Implement<br/>max attempts from config"]
  IMP --> CR["Code Review Agent<br/>github-code-review skill<br/>P0 to P3 + JSON"]
  CR --> BA["Build Agent<br/>CI gates + JSON"]
  BA --> PR["commit, push,<br/>DRAFT PR"]
  PR --> POST["tools/post_review.py<br/>inline PR comments"]
  POST --> V{"P0/P1 finding<br/>or gate not PASS?"}
  V -- yes --> BLK["label blocked, stay draft<br/>Review gate check fails<br/>GitHub notifies developer"]
  V -- no --> OK["ready for review<br/>reviewers requested"]
  OK --> HUM[Person merges] --> GA[GitOps Agent PR] --> ARGO[Argo CD deploys]
  BLK -. fix, rerun /deliver .-> CR
```

| Gate | Where | Stops what |
|---|---|---|
| Preconditions | `/deliver` step 0 | Any write |
| Tests red after max attempts | `/deliver` step 3 | Nothing yet: still reviewed and built, so the PR is blocked |
| P0/P1 finding (`block_on`) | `tools/post_review.py` | PR stays draft, `Review gate` fails |
| Build gate not PASS | `tools/post_review.py` | PR stays draft, `Review gate` fails |
| CI (lint, tests, image) | GitHub Actions | Merge, when required in branch protection |
| Human approval | GitHub | Merge, always |

## 8. CI AI review on every PR (spec 005)

A second reviewer runs in GitHub Actions on every same-repo PR, with no developer session. It is the job `AI review` in `.github/workflows/review-gate.yml`, running `tools/ci_review.py` from the base commit. It sends the PR diff (data folders excluded), the `github-code-review` skill and the `CLAUDE.md` hard rules to an LLM over an OpenAI-compatible API (Groq by default, set in `.claude/deliver.json` `ci_review`), and posts the findings through the same code as `/deliver`. The FWA Detection Agent itself still uses no LLM. Details: [specs/005-ci-ai-review/spec.md](specs/005-ci-ai-review/spec.md).

```mermaid
flowchart LR
  PR[PR opened or new commits] --> AI["AI review job<br/>tools/ci_review.py<br/>Groq, P0 to P3"]
  AI --> POST["one PR review<br/>inline comments"]
  AI --> V{"P0/P1?"}
  V -- yes --> LBL["label ai-blocked<br/>job fails"]
  V -- no --> CLR["remove ai-blocked"]
  LBL --> GATE["Review gate<br/>fails on AI review failure,<br/>blocked or ai-blocked"]
  CLR --> GATE
```

| Reviewer | Where it runs | Model | Label it owns |
|---|---|---|---|
| Code Review Agent (`/deliver`) | Developer's Claude Code session | Claude, through the developer's plan | `blocked` |
| CI Review Agent | GitHub Actions | Groq `openai/gpt-oss-120b` (config) | `ai-blocked` |

Each reviewer only adds or removes its own label, so neither can clear a block the other set.

## 9. Live data in SQLite and the SQL console (spec 006)

One SQLite file (`data/runtime/fwa.db`) holds everything the agent reads and writes. All access goes through `fwa_agent.db.Database`; the tables, CHECKs and triggers are in [`src/fwa_agent/sql/schema.sql`](src/fwa_agent/sql/schema.sql). Spec: [specs/006-sqlite-live-data/spec.md](specs/006-sqlite-live-data/spec.md).

```mermaid
flowchart LR
  subgraph Git
    CSV["data/reference/*.csv"]
    TH["config/thresholds.json"]
  end
  subgraph Pod["pod fwa-agent (Rancher)"]
    API["api container<br/>FastAPI :8000 / 30800"]
    CON["db-console container<br/>sqlite-web :8080 / 30801<br/>sqlite3 CLI"]
    DB[("fwa.db<br/>emptyDir")]
  end
  CSV -- "seed on first start<br/>or POST /reference/reload?source=files" --> DB
  TH -- "seed config_values" --> DB
  API -- "every upload: reload reference + config,<br/>then steps 1 to 9" --> DB
  CON -- "SQL by a person" --> DB
```

| Module | Tables |
|---|---|
| `db.py` | Connection, lock, WAL, transactions, generic insert and replace helpers |
| `store.py` | `claim_lines`, `results`, `queue`, `decisions` |
| `reference_repo.py` | `members`, `providers`, `exclusions`, `unbundling_pairs`, `procedure_age_sex`; the only reader of the reference CSVs |
| `config_repo.py` | `config_values` (live thresholds), `config_versions` (snapshots behind `<version>+db.<N>`) |

`claim_lines`, `results`, `decisions` and `config_versions` are append-only (triggers). A pod restart reseeds from Git.

## 10. Review before push (spec 007)

Specs 004 and 005 review a change after it reaches GitHub. Spec 007 reviews it before it leaves the laptop. Two hooks do this, and the PR reviews are unchanged. Spec: [specs/007-pre-push-review/spec.md](specs/007-pre-push-review/spec.md).

```mermaid
flowchart TB
  C[Commit] --> P{"How is it pushed?"}
  P -- "developer runs git push" --> H["git pre-push hook<br/>.githooks/pre-push -> tools/pre_push.py"]
  P -- "Claude runs git push" --> G["Claude Code PreToolUse hook<br/>Bash and PowerShell tools<br/>tools/guard_push.sh -> guard_push.py"]
  G -- "push to main or gh pr merge" --> NO[Always blocked]
  G -- "no reviewed marker for HEAD" --> RV["Run code-reviewer<br/>/review-push or /deliver<br/>writes .deliver/reviewed/sha.json"]
  RV --> G
  G -- "marker allows push" --> H
  H -- "commit has a marker" --> PUSH[Push]
  H -- "no marker" --> L["tools/ci_review.py --local<br/>same Groq model, skill, hard rules"]
  L -- "P0/P1" --> STOP["Push stopped<br/>fix, or --no-verify"]
  L -- "clean" --> PUSH
  L -- "no key or LLM error" --> W["on_error: warn (push)<br/>or block"]
  PUSH --> PR["PR: /deliver review + CI AI review<br/>(+ Copilot review, advisory, optional)"]
  PR --> HUM[Person merges]
```

| Reviewer | Where it runs | When | Can block |
|---|---|---|---|
| Pre-push review (007) | Laptop, git hook | Every `git push` of unreviewed commits | The push (P0/P1); `--no-verify` skips it |
| Claude push guard (007) | Claude Code hook (Bash and PowerShell tools) | Every `git push`, `gh pr merge` or `gh api` merge Claude tries, including inside `bash -c`, `$( )` and wrappers | Claude's push until the code-reviewer runs; always blocks pushes to `main` and merges |
| `/deliver` Code Review Agent (004) | Claude Code | `/deliver` runs | The PR: label `blocked`, stays draft |
| CI AI review (005) | GitHub Actions | Every PR update | The PR: label `ai-blocked` |
| Copilot review | GitHub | Every PR, when enabled on a paid plan | Nothing; comments only |

## 11. Developer tooling

| Tool | Purpose | Where |
|---|---|---|
| Claude Code agents | Test Writer, Code Review, Build, GitOps | `.claude/agents/` |
| Claude Code skills | `github-code-review` (P0 to P3), Spec Kit skills | `.claude/skills/` |
| Commands | `/deliver`, `/implement`, `/review`, `/review-push` and the SDD steps | `.claude/commands/` |
| Hooks | Push guard (spec 007) | `.claude/settings.json` |
| claude-mem (optional) | Memory across sessions; local SQLite, local worker | Plugin `claude-mem@thedotmack`; [docs/dev/claude-mem.md](docs/dev/claude-mem.md) |
| GitHub Copilot (optional) | Chat uses `.github/copilot-instructions.md`; PR review needs Copilot Pro or Pro+ | [specs/007-pre-push-review/quickstart.md](specs/007-pre-push-review/quickstart.md) |
