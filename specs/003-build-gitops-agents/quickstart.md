# Quickstart: Build Agent, CI and GitOps to Rancher Desktop

Run in WSL (bash) with Rancher Desktop running and Kubernetes enabled. `kubectl` and `helm` come with Rancher Desktop.

## 1. One-time setup on GitHub
The canonical repo is `gangaiah147/fwa-detection`. Argo CD's `repoURL`, the image name in `deploy/kustomization.yaml` and CI's push all use it. Open PRs there. In a clone where `origin` points elsewhere, the GitOps Agent finds the right remote by matching `repoURL`.

1. Merge the PR that adds `.github/workflows/ci.yml`. The push to `main` runs CI and pushes `ghcr.io/gangaiah147/fwa-detection:sha-<commit>`.
2. Open GitHub > your profile > Packages > `fwa-detection` > Package settings. Confirm visibility is **Public**. If it is private, Argo CD can't pull the image (FR-334).
3. Settings > Branches > add a rule for `main`: require a pull request with one approval, and require the checks `Lint and tests` and `Image build and checks` (T308).

## 2. Install Argo CD in Rancher Desktop (one time)
```bash
helm repo add argo https://argoproj.github.io/argo-helm
helm repo update
helm install argocd argo/argo-cd --namespace argocd --create-namespace
kubectl -n argocd rollout status deploy/argocd-server
```

Open the UI:
```bash
kubectl -n argocd port-forward svc/argocd-server 8080:443
# browse to https://localhost:8080 (self-signed certificate), user: admin
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
```
Change the admin password after the first login.

## 3. First deploy
Do this before applying the Application. Until then, `newTag` is `pending-first-build` and the pod could not start.

1. In Claude Code: "Use the gitops-agent to deploy latest". It opens a PR named `Deploy sha-<commit>`.
2. Review and merge that PR on GitHub.
3. Register the app with Argo CD (one time):
   ```bash
   kubectl apply -f deploy/argocd/application.yaml
   ```
4. In Claude Code: "Use the gitops-agent for status". Expect `Synced Healthy` and the GHCR image.

Argo CD takes over the existing `fwa-poc` resources. If you scaled the agent to 0 earlier, this sync sets it back to 1 replica, because Git says 1.

## 4. Day to day
```
code change -> code-reviewer agent -> build-agent -> open PR -> CI -> person merges
  -> CI pushes sha-<commit> -> gitops-agent "deploy latest" -> person merges -> Argo CD syncs
```

## 5. Stop, roll back, remove

| Goal | How |
|---|---|
| Stop the agent for now | `kubectl scale deployment/fwa-agent -n fwa-poc --replicas=0`. It stays stopped until the next merge to `deploy/` (self-heal is off). |
| Stop it for good | PR that sets `replicas: 0` in `deploy/k8s.yaml`, or delete the Application (step below). |
| Roll back | "Use the gitops-agent to roll back". It opens a PR that sets the previous tag. |
| Stop Argo CD managing it | `kubectl delete application fwa-agent -n argocd`. With no finalizer set, this leaves the running resources in place. In the Argo CD UI, choose **Non-cascading** delete. The Namespace and audit volume carry `Delete=false` (FR-332), but the Deployment and Service would still be removed by a cascade. |
| Remove Argo CD | `helm uninstall argocd -n argocd` |
