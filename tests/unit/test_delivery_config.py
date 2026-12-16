"""Static checks of delivery config and agent definitions (spec 003-build-gitops-agents).

These files are YAML and Markdown, not Python. YAML is parsed with yaml.safe_load; Markdown is read as text.
PyYAML (YAML 1.1) parses the workflow's `on:` key as boolean True, so the trigger block is looked up under both.

Runtime criteria (AC-303-1, AC-305-1, AC-306-1, AC-312-1, AC-313-2, AC-321-1, AC-322-1) need a real run and are
checked by hand under spec 003 task T311.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CI_PATH = ROOT / ".github" / "workflows" / "ci.yml"
KUSTOMIZATION_PATH = ROOT / "deploy" / "kustomization.yaml"
K8S_PATH = ROOT / "deploy" / "k8s.yaml"
APPLICATION_PATH = ROOT / "deploy" / "argocd" / "application.yaml"
BUILD_AGENT_PATH = ROOT / ".claude" / "agents" / "build-agent.md"
GITOPS_AGENT_PATH = ROOT / ".claude" / "agents" / "gitops-agent.md"

NEGATION = re.compile(r"\b(never|no|not|forbidden|must not|do not)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------------------------------------------
# Loaders and helpers
# ---------------------------------------------------------------------------------------------------------------


@cache
def workflow() -> dict[str, Any]:
    with open(CI_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def triggers() -> dict[str, Any]:
    wf = workflow()
    on = wf.get(True, wf.get("on"))
    assert isinstance(on, dict), "ci.yml has no `on:` mapping"
    return on


def jobs() -> dict[str, dict[str, Any]]:
    js = workflow().get("jobs")
    assert isinstance(js, dict) and js, "ci.yml has no jobs"
    return js


def steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return list(job.get("steps") or [])


def step_pushes(step: dict[str, Any]) -> bool:
    run = str(step.get("run") or "")
    uses = str(step.get("uses") or "")
    with_push = (step.get("with") or {}).get("push")
    return bool(re.search(r"\bdocker\s+push\b", run)) or (
        uses.startswith("docker/build-push-action") and str(with_push).lower() == "true"
    )


def step_logs_in(step: dict[str, Any]) -> bool:
    run = str(step.get("run") or "")
    uses = str(step.get("uses") or "")
    return bool(re.search(r"\bdocker\s+login\b", run)) or uses.startswith("docker/login-action")


def push_job_names() -> list[str]:
    return [name for name, job in jobs().items() if any(step_pushes(s) for s in steps(job))]


def the_push_job() -> tuple[str, dict[str, Any]]:
    names = push_job_names()
    assert len(names) == 1, f"expected exactly one job that pushes an image, found {names}"
    return names[0], jobs()[names[0]]


def normalize_expr(value: Any) -> str:
    text = str(value).strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    return re.sub(r"\s+", " ", text.replace('"', "'")).strip()


def grants_packages_write(perms: Any) -> bool:
    if perms == "write-all":
        return True
    return isinstance(perms, dict) and str(perms.get("packages", "")).lower() == "write"


@cache
def k8s_docs() -> list[dict[str, Any]]:
    with open(K8S_PATH, encoding="utf-8") as f:
        return [d for d in yaml.safe_load_all(f) if d]


def k8s_object(kind: str, name: str) -> dict[str, Any]:
    found = [d for d in k8s_docs() if d.get("kind") == kind and (d.get("metadata") or {}).get("name") == name]
    assert len(found) == 1, f"expected one {kind} named {name} in deploy/k8s.yaml, found {len(found)}"
    return found[0]


def fwa_agent_containers() -> list[dict[str, Any]]:
    dep = k8s_object("Deployment", "fwa-agent")
    containers = dep["spec"]["template"]["spec"].get("containers") or []
    assert containers, "fwa-agent Deployment has no containers"
    return containers


@cache
def kustomization() -> dict[str, Any]:
    with open(KUSTOMIZATION_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


@cache
def application() -> dict[str, Any]:
    with open(APPLICATION_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def repo_from_url(url: str) -> str:
    repo = url.strip()
    repo = re.sub(r"^https://github\.com/", "", repo)
    repo = re.sub(r"\.git$", "", repo)
    return repo.strip("/").lower()


@cache
def build_agent_text() -> str:
    return BUILD_AGENT_PATH.read_text(encoding="utf-8")


@cache
def gitops_agent_text() -> str:
    return GITOPS_AGENT_PATH.read_text(encoding="utf-8")


def gitops_lines() -> list[str]:
    return gitops_agent_text().splitlines()


def markdown_section(text: str, heading_word: str) -> str:
    """Return the body of the first `## ` heading whose title contains heading_word (case-insensitive)."""
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith("## ") and heading_word.lower() in line.lower():
            start = i + 1
            break
    assert start is not None, f"no '## ...{heading_word}...' section found"
    end = next((j for j in range(start, len(lines)) if lines[j].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


# ---------------------------------------------------------------------------------------------------------------
# AC-307-1: Build Agent report
# ---------------------------------------------------------------------------------------------------------------

BUILD_GATES = ["Lint", "Tests", "Image build", "Eval labels absent", "Non-root", "Health", "Kustomize"]


@pytest.mark.parametrize("gate", BUILD_GATES)
def test_ac_307_1_report_has_exactly_one_row_per_gate(gate: str) -> None:
    """AC-307-1: The report shall contain one row per gate (lint, tests, image build, eval labels absent,
    non-root, health, kustomize)."""
    rows = re.findall(rf"^\|\s*{re.escape(gate)}\s*\|", build_agent_text(), flags=re.IGNORECASE | re.MULTILINE)
    assert len(rows) == 1, f"gate row '{gate}' appears {len(rows)} times in the report template"


def test_ac_307_1_report_has_overall_verdict_pass_only_if_every_gate_passed() -> None:
    """AC-307-1: ... and an overall verdict that is PASS only if every gate passed."""
    overall = [line for line in build_agent_text().splitlines() if "overall" in line.lower() and "PASS" in line]
    assert overall, "no Overall verdict line with PASS in the report template"
    assert any("every gate" in line.lower() for line in overall), "Overall line does not say PASS needs every gate"


# ---------------------------------------------------------------------------------------------------------------
# AC-313-1: only main pushes images
# ---------------------------------------------------------------------------------------------------------------


def test_ac_313_1_exactly_one_job_pushes_the_image() -> None:
    """AC-313-1: When a PR build finishes, no new GHCR tag shall exist for it (one dedicated push job)."""
    the_push_job()


def test_ac_313_1_push_job_runs_only_on_push_to_main() -> None:
    """AC-313-1: the job that pushes to GHCR runs only when event is push and ref is refs/heads/main."""
    name, job = the_push_job()
    cond = job.get("if")
    assert cond, f"push job '{name}' has no job-level `if:`; a step-level condition is not enough"
    expr = normalize_expr(cond)
    assert "github.event_name == 'push'" in expr, f"job `if` lacks event_name == 'push': {expr}"
    assert "github.ref == 'refs/heads/main'" in expr, f"job `if` lacks ref == 'refs/heads/main': {expr}"
    assert "||" not in expr, f"job `if` uses || so it can be true outside push to main: {expr}"


def test_ac_313_1_no_push_or_login_outside_push_job() -> None:
    """AC-313-1: no step outside the push job runs `docker push` or `docker login`."""
    name, _ = the_push_job()
    offenders = [
        f"{job_name}: {step.get('name') or step.get('uses') or step.get('run')}"
        for job_name, job in jobs().items()
        if job_name != name
        for step in steps(job)
        if step_pushes(step) or step_logs_in(step)
    ]
    assert not offenders, f"docker push/login outside the push job: {offenders}"


def test_ac_313_1_pull_request_trigger_exists_so_pr_builds_run() -> None:
    """AC-313-1 (with FR-311): PR builds run (and must not push); the pull_request trigger targets main."""
    pr = triggers().get("pull_request")
    assert isinstance(pr, dict), "no pull_request trigger"
    assert "main" in (pr.get("branches") or []), "pull_request trigger does not target main"


# ---------------------------------------------------------------------------------------------------------------
# AC-314-1: narrow token permissions, no persisted credentials
# ---------------------------------------------------------------------------------------------------------------


def test_ac_314_1_top_level_permissions_set_and_do_not_grant_packages_write() -> None:
    """AC-314-1: Only the push job shall have `packages: write` (top-level permissions must not grant it)."""
    perms = workflow().get("permissions")
    assert perms is not None, "top-level permissions not set; the default token may grant packages: write"
    assert not grants_packages_write(perms), f"top-level permissions grant packages: write: {perms}"


def test_ac_314_1_push_job_has_packages_write() -> None:
    """AC-314-1: the push job has `packages: write` (positive case)."""
    name, job = the_push_job()
    assert grants_packages_write(job.get("permissions")), f"push job '{name}' lacks packages: write"


def test_ac_314_1_no_other_job_has_packages_write() -> None:
    """AC-314-1: Only the push job shall have `packages: write` (negative case)."""
    name, _ = the_push_job()
    others = [j for j, job in jobs().items() if j != name and grants_packages_write(job.get("permissions"))]
    assert not others, f"jobs other than '{name}' grant packages: write: {others}"


def test_ac_314_1_every_checkout_sets_persist_credentials_false() -> None:
    """AC-314-1: every `actions/checkout` step shall set `persist-credentials: false`."""
    checkouts = [
        (job_name, step)
        for job_name, job in jobs().items()
        for step in steps(job)
        if str(step.get("uses") or "").startswith("actions/checkout")
    ]
    assert checkouts, "no actions/checkout step found"
    bad = [
        job_name
        for job_name, step in checkouts
        if str((step.get("with") or {}).get("persist-credentials", "")).lower() != "false"
    ]
    assert not bad, f"checkout without persist-credentials: false in jobs {bad}"


# ---------------------------------------------------------------------------------------------------------------
# AC-315-1: GitOps tag bump does not rebuild
# ---------------------------------------------------------------------------------------------------------------


def test_ac_315_1_push_paths_ignore_includes_kustomization() -> None:
    """AC-315-1: The `push` trigger's `paths-ignore` shall include `deploy/kustomization.yaml`."""
    push = triggers().get("push")
    assert isinstance(push, dict), "no push trigger"
    assert "deploy/kustomization.yaml" in (push.get("paths-ignore") or [])


@pytest.mark.parametrize("pattern", ["docs/**", "specs/**", "**/*.md"])
def test_ac_315_1_push_paths_ignore_includes_docs_specs_markdown(pattern: str) -> None:
    """AC-315-1 (FR-315): push to main changing only docs/, specs/ or Markdown does not run CI."""
    push = triggers().get("push") or {}
    assert pattern in (push.get("paths-ignore") or []), f"paths-ignore lacks {pattern}"


def test_ac_315_1_pull_request_trigger_has_no_paths_ignore() -> None:
    """AC-315-1 (negative): paths-ignore applies to the push trigger only; PRs still run every gate (FR-311)."""
    pr = triggers().get("pull_request") or {}
    assert "deploy/kustomization.yaml" not in (pr.get("paths-ignore") or [])


# ---------------------------------------------------------------------------------------------------------------
# AC-316-1: cancel only PR runs
# ---------------------------------------------------------------------------------------------------------------


def test_ac_316_1_cancel_in_progress_is_not_literal_true() -> None:
    """AC-316-1: `cancel-in-progress` shall be true only for pull request events (so not the literal true)."""
    conc = workflow().get("concurrency")
    assert isinstance(conc, dict), "no concurrency block"
    assert conc.get("cancel-in-progress") is not True, "cancel-in-progress is literal true; it cancels main runs"


def test_ac_316_1_cancel_in_progress_is_pull_request_expression() -> None:
    """AC-316-1: `cancel-in-progress` shall be true only for pull request events."""
    value = (workflow().get("concurrency") or {}).get("cancel-in-progress")
    assert isinstance(value, str), f"cancel-in-progress is not an expression: {value!r}"
    expr = normalize_expr(value)
    assert "github.event_name" in expr and "'pull_request'" in expr, f"not a pull_request expression: {expr}"
    assert "!=" not in expr and "||" not in expr, f"expression may be true outside pull_request: {expr}"


# ---------------------------------------------------------------------------------------------------------------
# AC-322-2: kustomization image matches the Deployment and the repo
# ---------------------------------------------------------------------------------------------------------------


def test_ac_322_2_kustomization_has_exactly_one_image() -> None:
    """AC-322-2: `deploy/kustomization.yaml` shall have exactly one `images` entry."""
    images = kustomization().get("images") or []
    assert len(images) == 1, f"expected one images entry, found {len(images)}"


def test_ac_322_2_image_name_matches_fwa_agent_container() -> None:
    """AC-322-2: its `name` shall match the image name (before `:`) of the `fwa-agent` container in
    `deploy/k8s.yaml`. Since spec 006 FR-624 the pod also has a `db-console` sidecar, so this applies to the
    container named `api`."""
    api = [c for c in fwa_agent_containers() if c.get("name") == "api"]
    assert len(api) == 1, "fwa-agent Deployment has no container named 'api' (spec 006 FR-624)"
    image_name = api[0]["image"].split(":")[0]
    images = kustomization().get("images") or []
    assert images and images[0].get("name") == image_name, (
        f"kustomization name {images[0].get('name') if images else None!r} != container image {image_name!r}"
    )


def test_ac_624_1_db_console_image_not_in_kustomization() -> None:
    """AC-624-1 (spec 006 FR-624): the db-console image is local only; kustomization `images` does not list it."""
    console = [c for c in fwa_agent_containers() if c.get("name") == "db-console"]
    assert len(console) == 1, "fwa-agent Deployment has no container named 'db-console'"
    console_image = console[0]["image"].split(":")[0]
    names = {i.get("name") for i in kustomization().get("images") or []}
    assert console_image not in names, f"{console_image!r} must not be rewritten by kustomize (FR-624)"


def test_ac_322_2_new_name_is_ghcr_for_application_repo() -> None:
    """AC-322-2: its `newName` shall be `ghcr.io/<owner>/<repo>` for the repo in the Application's `repoURL`."""
    repo_url = application()["spec"]["source"]["repoURL"]
    assert repo_url.startswith("https://github.com/"), f"repoURL is not a GitHub https URL: {repo_url}"
    expected = f"ghcr.io/{repo_from_url(repo_url)}"
    images = kustomization().get("images") or []
    assert images and images[0].get("newName") == expected, (
        f"newName {images[0].get('newName') if images else None!r} != {expected!r}"
    )


def test_ac_322_2_new_name_is_lower_case() -> None:
    """AC-322-2 (edge): GHCR names are lower-case, so `newName` must not contain capitals."""
    images = kustomization().get("images") or []
    assert images, "no images entry"
    new_name = images[0].get("newName") or ""
    assert new_name and new_name == new_name.lower(), f"newName is empty or not lower-case: {new_name!r}"


def test_ac_322_2_image_pull_policy_is_not_never() -> None:
    """AC-322-2: the GHCR image swapped in by kustomize must be pullable, so imagePullPolicy is not Never."""
    policies = [c.get("imagePullPolicy") for c in fwa_agent_containers()]
    assert "Never" not in policies, f"imagePullPolicy Never blocks pulling the GHCR image: {policies}"


# ---------------------------------------------------------------------------------------------------------------
# FR-323: unique deploy branch names
# ---------------------------------------------------------------------------------------------------------------


def test_fr_323_branch_name_has_utc_timestamp() -> None:
    """FR-323: branch named `deploy/sha-<7-char commit>-<UTC yyyymmddHHMM>`."""
    assert "yyyymmddHHMM" in gitops_agent_text(), "gitops-agent.md does not define the yyyymmddHHMM branch suffix"


def test_fr_323_no_branch_without_timestamp() -> None:
    """FR-323 (negative): no branch named plain `deploy/<tag>`; the timestamp keeps redeploys from colliding."""
    bare = re.findall(r"deploy/<tag>(?!-)", gitops_agent_text())
    assert not bare, f"gitops-agent.md still uses a bare deploy/<tag> branch name ({len(bare)} times)"


# ---------------------------------------------------------------------------------------------------------------
# AC-325-1: GitOps Agent allowlist and forbidden commands
# ---------------------------------------------------------------------------------------------------------------

KUBECTL_ALLOWED = ["get", "describe", "logs", "rollout status", "kustomize"]
GH_ALLOWED = ["run list", "run view", "pr create", "pr view"]


@pytest.mark.parametrize("verb", KUBECTL_ALLOWED)
def test_ac_325_1_kubectl_allowlist_stated(verb: str) -> None:
    """AC-325-1: The agent's definition shall state the FR-325 allowlist (kubectl get, describe, logs,
    rollout status, kustomize)."""
    pattern = re.compile(rf"\b{re.escape(verb)}\b")
    assert any("kubectl" in line and pattern.search(line) for line in gitops_lines()), (
        f"no line names kubectl together with '{verb}'"
    )


@pytest.mark.parametrize("verb", GH_ALLOWED)
def test_ac_325_1_gh_allowlist_stated(verb: str) -> None:
    """AC-325-1: The agent's definition shall state the FR-325 allowlist (gh run list, run view, pr create,
    pr view)."""
    pattern = re.compile(rf"\b{re.escape(verb)}\b")
    assert any(re.search(r"\bgh\b", line) and pattern.search(line) for line in gitops_lines()), (
        f"no line names gh together with '{verb}'"
    )


def test_ac_325_1_definition_uses_an_allowlist() -> None:
    """AC-325-1 / FR-325: Its definition shall use an allowlist."""
    assert re.search(r"allow\s*-?list", gitops_agent_text(), flags=re.IGNORECASE), "no allowlist wording"


@pytest.mark.parametrize("command", ["gh pr merge", "helm", "argocd"])
def test_ac_325_1_forbidden_commands_named(command: str) -> None:
    """AC-325-1: ... and name `gh pr merge`, `helm` and `argocd` as forbidden."""
    # `-n argocd` is the namespace, not the CLI; ignore it when looking for the forbidden command.
    cmd = re.compile(rf"(?<!-n ){re.escape(command)}\b")
    negated = [line for line in gitops_lines() if cmd.search(line) and NEGATION.search(line)]
    assert negated, f"'{command}' is not named as forbidden in gitops-agent.md"


@pytest.mark.parametrize("verb", ["apply", "delete", "edit", "patch", "replace", "scale"])
def test_ac_325_1_mutating_kubectl_only_mentioned_as_forbidden(verb: str) -> None:
    """AC-325-1 (negative): mutating kubectl commands appear only in lines that forbid them."""
    cmd = re.compile(rf"kubectl {verb}\b")
    allowed_uses = [line for line in gitops_lines() if cmd.search(line) and not NEGATION.search(line)]
    assert not allowed_uses, f"'kubectl {verb}' used without a prohibition: {allowed_uses}"


# ---------------------------------------------------------------------------------------------------------------
# FR-328: clean tree, stage one file
# ---------------------------------------------------------------------------------------------------------------


def test_fr_328_checks_clean_tree_with_porcelain() -> None:
    """FR-328: The agent shall stop if the working tree has uncommitted changes."""
    assert "git status --porcelain" in gitops_agent_text()


def test_fr_328_stages_only_kustomization() -> None:
    """FR-328: stage only `deploy/kustomization.yaml`."""
    assert "git add deploy/kustomization.yaml" in gitops_agent_text()


@pytest.mark.parametrize("broad", ["git add .", "git add -A", "git add --all", "git commit -a", "git commit -am"])
def test_fr_328_no_broad_staging(broad: str) -> None:
    """FR-328 (negative): no command that stages more than `deploy/kustomization.yaml`, unless forbidden."""
    cmd = re.compile(rf"{re.escape(broad)}(\s|`|$)")
    uses = [line for line in gitops_lines() if cmd.search(line) and not NEGATION.search(line)]
    assert not uses, f"'{broad}' used without a prohibition: {uses}"


# ---------------------------------------------------------------------------------------------------------------
# AC-326-1: status reads the pod's container status
# ---------------------------------------------------------------------------------------------------------------


def test_ac_326_1_status_reads_container_statuses() -> None:
    """AC-326-1: the image running in the `fwa-agent` pod, read from the pod's container status."""
    section = markdown_section(gitops_agent_text(), "status")
    assert "containerStatuses" in section, "status mode does not read containerStatuses"


def test_ac_326_1_status_image_not_from_deployment_template() -> None:
    """AC-326-1 (negative): ... not the Deployment template."""
    section = markdown_section(gitops_agent_text(), "status")
    assert "spec.template.spec.containers" not in section, "status mode reads the image from the Deployment template"


# ---------------------------------------------------------------------------------------------------------------
# AC-332-1, AC-333-1: Argo CD sync policy
# ---------------------------------------------------------------------------------------------------------------


def automated() -> dict[str, Any]:
    auto = ((application().get("spec") or {}).get("syncPolicy") or {}).get("automated")
    assert isinstance(auto, dict), "syncPolicy.automated is missing (FR-332: sync shall be automated)"
    return auto


def test_ac_332_1_prune_false() -> None:
    """AC-332-1: The Application shall set `prune: false`."""
    auto = automated()
    assert "prune" in auto, "prune not set explicitly"
    assert auto["prune"] is False


def test_ac_333_1_self_heal_false() -> None:
    """AC-333-1: The Application shall set `selfHeal: false`."""
    auto = automated()
    assert "selfHeal" in auto, "selfHeal not set explicitly"
    assert auto["selfHeal"] is False


def test_ac_332_1_application_tracks_deploy_on_main() -> None:
    """AC-332-1 (with FR-331): the Application tracks `deploy/` on `main`."""
    source = application()["spec"]["source"]
    assert source.get("path") == "deploy"
    assert source.get("targetRevision") == "main"


# ---------------------------------------------------------------------------------------------------------------
# AC-332-2: Namespace and PVC delete protection
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "name"), [("Namespace", "fwa-poc"), ("PersistentVolumeClaim", "fwa-audit")])
def test_ac_332_2_sync_options_delete_and_prune_false(kind: str, name: str) -> None:
    """AC-332-2: In `deploy/k8s.yaml`, the `fwa-poc` Namespace and the `fwa-audit` PersistentVolumeClaim shall
    each have the annotation `argocd.argoproj.io/sync-options` containing `Delete=false` and `Prune=false`."""
    obj = k8s_object(kind, name)
    annotations = (obj.get("metadata") or {}).get("annotations") or {}
    value = annotations.get("argocd.argoproj.io/sync-options")
    assert value, f"{kind}/{name} has no argocd.argoproj.io/sync-options annotation"
    options = {opt.strip() for opt in str(value).split(",")}
    assert "Delete=false" in options, f"{kind}/{name} sync-options lacks Delete=false: {value}"
    assert "Prune=false" in options, f"{kind}/{name} sync-options lacks Prune=false: {value}"
