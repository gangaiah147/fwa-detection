# Plan: Delivery agents (Build Agent, GitOps Agent)

| Field | Value |
|---|---|
| Feature | 003-build-gitops-agents |
| Spec | [spec.md](spec.md) |
| Status | DRAFT (2026-12-12) |

## 1. Components

| Component | File | Requirements |
|---|---|---|
| Build Agent | `.claude/agents/build-agent.md` (tools Read, Grep, Glob, Bash) | FR-301 to FR-307 |
| CI pipeline | `.github/workflows/ci.yml` | FR-311 to FR-315 |
| Image tag pointer | `deploy/kustomization.yaml` (`images[0].newTag`) | FR-322 |
| GitOps Agent | `.claude/agents/gitops-agent.md` (tools Read, Edit, Grep, Glob, Bash) | FR-321 to FR-327 |
| Argo CD Application | `deploy/argocd/application.yaml` | FR-331 to FR-334 |

## 2. Intermediate apps

| App | Where | Why | Cost |
|---|---|---|---|
| GitHub Actions | GitHub, already available | Runs CI on every PR and push | Free for public repos |
| GitHub Container Registry (GHCR) | GitHub, already available | Stores `sha-<commit>` images | Free for public images |
| Argo CD | Installed into the Rancher Desktop cluster, namespace `argocd` | Syncs the cluster from Git | Local CPU and memory only |

No new secret. CI uses `GITHUB_TOKEN`. Argo CD reads a public repo and pulls a public image.

## 3. Key decisions
- **Kustomize image override, not a templated `k8s.yaml`.** The GitOps Agent's write scope is one line in one file, easy to check (AC-322-1). `k8s.yaml` stays directly appliable for local work.
- **`imagePullPolicy: IfNotPresent`, was `Never`.** Needed to pull from GHCR. Tags are immutable (`sha-<commit>`), so `IfNotPresent` is safe.
- **Tag by commit, no `latest`.** Every deploy names exactly what it ships, and rollback is "set the previous tag".
- **Prune off, and `Delete=false,Prune=false` on the Namespace and audit PVC.** They live in `deploy/`. A prune or a cascade delete of the Application would otherwise delete the audit log (NFR-008).
- **Self-heal off.** A developer can still stop the agent with `kubectl scale --replicas=0`. The tradeoff: the cluster can drift from Git until the next merge. Argo CD shows this as OutOfSync.
- **Only first-party GitHub Actions, pinned to commit SHAs** (`checkout`, `setup-python`, `upload-artifact`, `download-artifact`). Image steps are plain `docker` commands.
- **Separate push job.** Only it has `packages: write`. It pushes the exact image the checks ran on (saved as a 1-day artifact), not a rebuild, and first checks that `newName` matches this repo.
- **PR runs cancel older PR runs; `main` runs never cancel**, so every merged commit gets its image.
- **GitOps merges skip CI on `main`** (`paths-ignore`), so a tag bump doesn't produce a new, unused image.

## 4. Guardrails
- Build Agent has no Write or Edit tool. Its instructions forbid commits, pushes, registry pushes and cluster changes.
- GitOps Agent has Edit for one line. Its instructions are an allowlist (AC-325-1). Bash can still run anything, so these are instructions, not enforcement. T309 adds a hook to enforce them.
- Branch protection on `main` (T308) makes "a person merges" a rule GitHub enforces, not only a convention.

## 5. How they are invoked
- Build Agent: "Use the build-agent on this branch" after the code-reviewer agent, before opening or updating a PR.
- GitOps Agent: "Use the gitops-agent to deploy latest", "... to deploy sha-abc1234", "... to roll back", or "... for status".
