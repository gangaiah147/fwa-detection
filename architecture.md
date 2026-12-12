# Architecture: three agents

Two agents work at **development time** inside the coding assistant (Code Review Agent, Test Writer Agent). One agent works at **runtime** inside the product (FWA Detection Agent). The dev-time agents never touch claim data or production decisions. They shape and check the code that becomes the FWA Detection Agent.

## 1. How the three agents relate

```mermaid
flowchart TB
  subgraph SDD["Source of truth"]
    CON[constitution.md]
    SPEC["spec.md<br/>acceptance criteria"]
    TASKS[tasks.md]
  end

  subgraph DEV["Development time (coding assistant, no API key)"]
    TW["Test Writer Agent<br/>.claude/agents/test-writer.md<br/>writes tests/ only"]
    DEVR["Developer + AI assistant<br/>/implement"]
    CR["Code Review Agent<br/>.claude/agents/code-reviewer.md<br/>read-only"]
    HUM["Human reviewer<br/>approves PR"]
    CI["CI: tests + detection evals<br/>blocks merge on failure"]
  end

  subgraph RUN["Runtime (product, no LLM, no API key)"]
    FWA["FWA Detection Agent<br/>src/fwa_agent/<br/>rules + peers + anomaly + risk score"]
    Q[Investigator queue]
    INV[SIU investigator]
    AUD[(Audit log)]
    MCP["MCP server<br/>read-only tools incl. run_fwa_agent"]
  end

  CON --> TW & CR & DEVR
  SPEC --> TW & CR & DEVR
  TASKS --> TW & DEVR
  TW -- "failing tests from ACs" --> DEVR
  DEVR -- "code change" --> CR
  CR -- "Blockers / Should fix / Nice to have" --> HUM
  TW -- "tests + coverage" --> CI
  HUM -- "approved PR" --> CI
  CI -- "merged + verified code" --> FWA

  UP[Claim / batch upload<br/>dashboard or API] --> FWA
  FWA -- "risk score, category, summary" --> Q
  FWA --> AUD
  Q --> INV
  INV -- "Confirmed / Not fraud / Needs info" --> AUD
  INV -. "asks in chat" .-> MCP
  MCP -. "calls" .-> FWA
  MCP --> AUD
```

| Relationship | Meaning |
|---|---|
| Spec -> Test Writer | Every acceptance criterion becomes at least one failing test. |
| Test Writer -> Developer | Tests define "done" for the task (TDD). |
| Developer -> Code Review | Every change is reviewed against spec and constitution before a PR. |
| Code Review -> Human | Agent findings are advice; a person decides. |
| CI -> FWA Detection Agent | Only code that passes tests and eval gates reaches the runtime agent. |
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
  CR-->>Dev: Blockers / Should fix / Nice to have
  Dev->>Dev: Fix blockers, /review records findings
  Dev->>Rev: Open PR with eval table
  Rev->>CI: Approve
  CI-->>Rev: Tests + evals pass, merge allowed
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
