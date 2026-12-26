# Feature spec: Delivery agents (Build Agent, GitOps Agent)

| Field | Value |
|---|---|
| Feature ID | 003-build-gitops-agents |
| Status | DRAFT (2026-12-12). Needs review before merge. |
| Governed by | `.specify/memory/constitution.md` (Articles VII, VIII, X) |
| Depends on | 001 (Dockerfile, `deploy/k8s.yaml`), 002 (Code Review Agent runs first) |

## 1. Summary
Two more development-time agents carry a reviewed change from the repo to the Rancher Desktop cluster. The **Build Agent** runs the same gates as CI on the developer's machine (lint, tests, image build, image smoke test) and reports pass or fail. It changes nothing. A **CI pipeline** (GitHub Actions) runs the same gates on every PR and, on `main`, pushes the image to GitHub Container Registry (GHCR). The **GitOps Agent** proposes a deployment by opening a PR that changes one line: the image tag in `deploy/kustomization.yaml`. A person merges that PR. **Argo CD**, running in the cluster, then syncs the cluster to what `main` says.

No agent merges, approves, pushes to `main`, pushes images or changes the cluster directly. Git is the only way a change reaches the cluster.

```
change -> Code Review Agent -> Build Agent (local gates) -> PR -> CI gates -> human merge
  -> CI pushes image sha-<commit> to GHCR
  -> GitOps Agent opens "deploy sha-<commit>" PR -> human merge -> Argo CD syncs Rancher
```

## 2. User stories

| ID | As a... | I want... | So that... |
|---|---|---|---|
| US-301 | Developer | to know before I open a PR that CI will pass | I don't wait on a red pipeline |
| US-302 | Reviewer | every PR checked by tests, lint and an image build | I only review changes that build |
| US-303 | Developer | a deploy proposed as a one-line PR with the commits it ships | a person decides what reaches the cluster |
| US-304 | Developer | the cluster to match `main` without running kubectl by hand | deploys are repeatable and visible |
| US-305 | Developer | to roll back by opening one PR | a bad deploy is undone the same way it was done |

## 3. Requirements: Build Agent

| ID | Requirement |
|---|---|
| FR-301 | The agent shall run `ruff check .` and `python -m pytest -q --cov=src/fwa_agent`, the same commands CI runs. |
| FR-302 | The agent shall build the Docker image locally with a tag derived from the current commit. |
| FR-303 | The agent shall check the built image: it contains no `eval_labels.csv` (NFR-006), it runs as a non-root user, and `/health` returns 200 within 60 seconds. |
| FR-304 | The agent shall render `deploy/` with `kubectl kustomize` and report any error. |
| FR-305 | The agent shall remove every container it started, pass or fail. |
| FR-306 | The agent shall not change any tracked file or create any file that is not git-ignored, push images, change a cluster, commit or push. Tool caches (`.coverage`, `.pytest_cache`, `.ruff_cache`) are git-ignored and allowed. |
| FR-307 | The agent shall report each gate as PASS or FAIL with the evidence line, and an overall verdict. |

- AC-303-1: When the image contains `data/generated/eval_labels.csv`, the agent shall report gate "eval labels absent" as FAIL.
- AC-305-1: When the agent finishes, `docker ps -a` shall list no container it started.
- AC-306-1: When the agent finishes, `git status` shall show no change made by the agent.
- AC-307-1: The report shall contain one row per gate (lint, tests, image build, eval labels absent, non-root, health, kustomize) and an overall verdict that is PASS only if every gate passed.

## 4. Requirements: CI pipeline

| ID | Requirement |
|---|---|
| FR-311 | CI shall run on every pull request to `main` and every push to `main`. |
| FR-312 | CI shall fail when lint fails, any test fails, the image fails to build, the image contains eval labels, the image runs as root or its user cannot be read, `/health` does not return 200, or `deploy/` fails to render. |
| FR-313 | CI shall push the image to GHCR only on a push to `main`, tagged `sha-<7-char commit>`. Pull request builds shall not push. The pushed image shall be the one the checks ran on, not a rebuild. The push shall fail if `newName` in `deploy/kustomization.yaml` is not `ghcr.io/<this repo, lower-case>`. |
| FR-314 | CI shall use only the built-in `GITHUB_TOKEN`, with the narrowest permissions it needs: `packages: write` only in the push job, and checkout shall not persist credentials. No other secret, no API key. |
| FR-315 | CI shall not run on a push to `main` that changes only `deploy/kustomization.yaml`, `docs/`, `specs/` or Markdown files (including agent definitions), so a GitOps merge does not build a new image. |
| FR-316 | A newer run shall cancel an older run for the same pull request, but never a run on `main`. |

- AC-312-1: When a PR adds a failing test, the CI run for that PR shall fail.
- AC-313-1: When a PR build finishes, no new GHCR tag shall exist for it.
- AC-313-2: When a push to `main` passes, GHCR shall have the tag `sha-<7-char commit>` for that commit.
- AC-314-1: Only the push job shall have `packages: write`, and every `actions/checkout` step shall set `persist-credentials: false`.
- AC-315-1: The `push` trigger's `paths-ignore` shall include `deploy/kustomization.yaml`.
- AC-316-1: `cancel-in-progress` shall be true only for pull request events.

## 5. Requirements: GitOps Agent

| ID | Requirement |
|---|---|
| FR-321 | The agent shall deploy only an image whose `main` CI run succeeded and whose tag exists in GHCR. |
| FR-322 | The agent shall change only the `newTag` value in `deploy/kustomization.yaml`. |
| FR-323 | The agent shall commit on a new branch named `deploy/sha-<7-char commit>-<UTC yyyymmddHHMM>`, push that branch, and open a PR to `main`. The timestamp keeps rollbacks and redeploys of an earlier tag from colliding with the earlier branch. |
| FR-324 | The PR description shall list the current tag, the new tag, the commits between them, the CI run link and the rollback step. |
| FR-325 | The agent shall never merge or approve a PR, push to `main`, or change the cluster. Its definition shall use an allowlist: `kubectl` only `get`, `describe`, `logs`, `rollout status`, `kustomize`; `gh` only `run list`, `run view`, `pr create`, `pr view`; no `helm` and no `argocd` commands. |
| FR-326 | After a person merges, the agent shall report the Argo CD sync and health status and the deployed image, using read-only commands only. |
| FR-327 | Rollback shall be a deploy of the previous tag, through the same PR path. |
| FR-328 | The agent shall stop if the working tree has uncommitted changes, stage only `deploy/kustomization.yaml`, and return to the developer's starting branch on every exit. |

- AC-321-1: When the requested tag has no successful `main` CI run, the agent shall stop and open no PR.
- AC-322-1: When the agent opens a PR, `git diff --name-only main...HEAD` on its branch shall list only `deploy/kustomization.yaml`, with one changed line.
- AC-322-2: `deploy/kustomization.yaml` shall have exactly one `images` entry, its `name` shall match the image name (before `:`) of the `fwa-agent` container in `deploy/k8s.yaml`, and its `newName` shall be `ghcr.io/<owner>/<repo>` for the repo in the Application's `repoURL`.
- AC-325-1: The agent's definition shall state the FR-325 allowlist and name `gh pr merge`, `helm` and `argocd` as forbidden.
- AC-326-1: The status report shall show Argo CD sync status, health status and the image running in the `fwa-agent` pod, read from the pod's container status, not the Deployment template.

## 6. Requirements: Argo CD

| ID | Requirement |
|---|---|
| FR-331 | An Argo CD `Application` in `deploy/argocd/application.yaml` shall track `deploy/` on `main` of the public GitHub repo. |
| FR-332 | Sync shall be automated, with prune off so the audit-log volume (NFR-002, NFR-008) is never deleted by a sync. The Namespace and the audit PersistentVolumeClaim shall also carry `argocd.argoproj.io/sync-options: Delete=false,Prune=false`, so deleting the Application with cascade does not delete them. |
| FR-333 | Self-heal shall be off, so a person can still stop the agent with `kubectl scale` until the next Git change. |
| FR-334 | Argo CD shall need no credentials: the repo is public and the GHCR image is public. |

- AC-332-1: The Application shall set `prune: false`.
- AC-332-2: In `deploy/k8s.yaml`, the `fwa-poc` Namespace and the `fwa-audit` PersistentVolumeClaim shall each have the annotation `argocd.argoproj.io/sync-options` containing `Delete=false` and `Prune=false`.
- AC-333-1: The Application shall set `selfHeal: false`.

## 7. Proposed constitution amendment (needs approval)
Article VIII covers only the Code Review and Test Writer agents. This feature proposes adding two bullets, version 1.1.0. Per the constitution, this needs approval from the trainer and one reviewer from each team. Until approved, the agent definitions follow these rules anyway.

> - The Build Agent is read-only. It runs checks and builds local images. It never pushes images, commits or changes a cluster.
> - The GitOps Agent changes only the image tag in `deploy/kustomization.yaml`, on its own branch, through a pull request. It never merges, approves, pushes to `main` or changes a cluster directly.

This also narrows spec 002's out-of-scope line "Agents that merge, push or approve PRs": the GitOps Agent pushes its own branch and opens a PR, but still never merges or approves.

## 8. Out of scope
Agents that merge, approve or push to `main`. Deploying anywhere other than the local Rancher Desktop cluster. Signing images. Preview environments per PR. The detection-eval gate (added to CI when 001 task T060 delivers the eval report).

## 9. Change log

| Date | Change |
|---|---|
| 2026-12-12 | First draft. |
| 2026-12-12 | After Code Review and Build Agent findings: unique deploy branch names (FR-323), allowlists (FR-325), clean-tree and return rules (FR-328), push job split and repo check (FR-313, FR-314), FR-316, Namespace and PVC delete protection (FR-332), pod image in status (AC-326-1). Added AC-314-1, AC-315-1, AC-316-1, AC-322-2, AC-332-2. |
