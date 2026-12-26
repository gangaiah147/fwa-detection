# Tasks: Delivery agents

Feature 003. Status: `[ ]` todo, `[~]` in progress, `[x]` done.

- [x] T300 Pin ruff, exclude vendored `.specify` scripts, fix existing lint findings in `tests/` so CI starts green (FR-312)
- [x] T301 Spec, plan, quickstart and review log for 003
- [x] T302 `.github/workflows/ci.yml`: lint, tests, image build, image checks, kustomize render; push to GHCR on `main` (FR-311 to FR-315)
- [x] T303 `deploy/kustomization.yaml` and `imagePullPolicy: IfNotPresent` in `deploy/k8s.yaml` (FR-322)
- [x] T304 `deploy/argocd/application.yaml` (FR-331 to FR-334)
- [x] T305 `.claude/agents/build-agent.md` (FR-301 to FR-307)
- [x] T306 `.claude/agents/gitops-agent.md` (FR-321 to FR-328)
- [x] T314 Static tests for AC-307-1, AC-313-1, AC-314-1, AC-315-1, AC-316-1, AC-322-2, AC-325-1, AC-326-1, AC-332-1, AC-332-2, AC-333-1, FR-323, FR-328 (`tests/unit/test_delivery_config.py`)
- [x] T315 Address Code Review and Build Agent findings (see `review.md`)
- [ ] T307 First run: merge this feature, confirm CI pushes `sha-<commit>` to GHCR and that the package is public (AC-313-2, FR-334)
- [ ] T308 Branch protection on `main`: require the `Lint and tests` and `Image build and checks` checks and one approval (FR-312, Article VIII)
- [~] T309 Hook that blocks `gh pr merge`, pushes to `main` and mutating `kubectl` commands for the GitOps Agent (FR-325). `gh pr merge` and pushes to `main` are blocked by `tools/guard_push.py` (spec 007); mutating `kubectl` is still open
- [ ] T310 Install Argo CD, apply the Application, deploy the first tag with the GitOps Agent, record status output (AC-326-1)
- [ ] T311 Exercise each AC once (failing-test PR, rollback PR) and record results in `review.md`
- [ ] T312 Approve the Article VIII amendment (spec section 7) and bump the constitution to 1.1.0
- [ ] T313 Add the detection-eval gate to CI once spec 001 task T060 is done (spec 001 T072)

## Traceability

| Requirement | Task |
|---|---|
| FR-301 to FR-307 | T305, T311 |
| FR-311 to FR-315 | T300, T302, T307, T308, T311 |
| FR-321 to FR-328 | T303, T306, T309, T310, T311, T314 |
| FR-331 to FR-334 | T304, T307, T310 |
| Spec 001 NFR-005, T072 | T302, T313 |
