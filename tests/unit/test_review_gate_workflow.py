"""Static and script checks of .github/workflows/review-gate.yml.

Spec 004-deliver-pipeline (FR-431 to FR-433) as amended by spec 005-ci-ai-review (FR-521 to FR-527): the workflow
has an `AI review` job (id `ai-review`) that runs tools/ci_review.py from the base commit, and a `Review gate` job
(id `gate`) that runs after it, fails when it failed, and reads the PR's labels live with `gh pr view`.

Written before the 005 workflow exists (Constitution Article VII); the 005 tests fail until task T506 rewrites it.

PyYAML (YAML 1.1) parses the workflow's `on:` key as boolean True, so triggers are looked up under both keys.
Run scripts are executed with a non-WSL bash when one is available (skipped otherwise). `gh` is always replaced by
a shim on PATH that prints synthetic labels one per line, answers `gh api .../check-runs` with a configurable
conclusion string (it does not evaluate the jq filter) and records its arguments; `jq` is replaced by a shim only
when jq is not installed; `python3` is replaced by a shim pointing at the test interpreter. Expressions in step env
are rendered with synthetic values (placeholder repo, PR number, token and API key). No network.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "review-gate.yml"
DELIVER_CONFIG_PATH = ROOT / ".claude" / "deliver.json"

GATE_ID, GATE_NAME = "gate", "Review gate"
AI_ID, AI_NAME = "ai-review", "AI review"
EVENT_LABELS_EXPR = "github.event.pull_request.labels"
EXPR = re.compile(r"\$\{\{\s*(.*?)\s*\}\}", re.DOTALL)
PINNED = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")

REPO = "example-org/example-repo"
PR = "7"
SYNTHETIC_KEY = "synthetic-test-key-NOT-A-SECRET-0123456789"
SYNTHETIC_TOKEN = "synthetic-gh-token-0000"
HEAD_SHA = "0123456789abcdef0123456789abcdef01234567"  # synthetic
AI_CHECK_NAME = "AI review"

AI_TYPES = ("opened", "reopened", "synchronize", "ready_for_review")
ALL_TYPES = ("opened", "reopened", "synchronize", "labeled", "unlabeled", "ready_for_review", "converted_to_draft")


# ---------------------------------------------------------------------------------------------------------------
# Loaders and helpers
# ---------------------------------------------------------------------------------------------------------------


@cache
def workflow() -> dict[str, Any]:
    assert WORKFLOW_PATH.is_file(), f"{WORKFLOW_PATH.relative_to(ROOT)} does not exist"
    with open(WORKFLOW_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    assert isinstance(data, dict), "review-gate.yml is not a YAML mapping"
    return data


def triggers() -> dict[str, Any]:
    wf = workflow()
    on = wf.get(True, wf.get("on"))
    assert isinstance(on, dict), "review-gate.yml has no `on:` mapping"
    return on


def jobs() -> dict[str, Any]:
    js = workflow().get("jobs")
    assert isinstance(js, dict), "review-gate.yml has no jobs"
    return js


def job(job_id: str, name: str) -> dict[str, Any]:
    js = jobs()
    assert job_id in js, f"no job with id {job_id!r} (found {sorted(js)})"
    j = js[job_id]
    assert isinstance(j, dict)
    assert j.get("name") == name, f"job {job_id!r} must be named {name!r}, got {j.get('name')!r}"
    return j


def gate_job() -> dict[str, Any]:
    return job(GATE_ID, GATE_NAME)


def ai_job() -> dict[str, Any]:
    return job(AI_ID, AI_NAME)


def steps_of(j: dict[str, Any]) -> list[dict[str, Any]]:
    steps = j.get("steps")
    assert isinstance(steps, list) and steps, "job has no steps"
    return steps


def merged_env(j: dict[str, Any], step: dict[str, Any]) -> dict[str, str]:
    env: dict[str, str] = {}
    for source in (workflow().get("env"), j.get("env"), step.get("env")):
        if isinstance(source, dict):
            env.update({str(k): str(v) for k, v in source.items()})
    return env


def squash(text: Any) -> str:
    return " ".join(str(text or "").split())


def is_ai_result_expr(value: str) -> bool:
    return bool(re.search(r"needs\s*(\.\s*ai-review|\[\s*'ai-review'\s*\])\s*\.\s*result", value))


def gate_script_step() -> dict[str, Any]:
    """The gate step whose env carries the ai-review result."""
    matches = [s for s in steps_of(gate_job()) if s.get("run")
               and any(is_ai_result_expr(v) for v in merged_env(gate_job(), s).values())]
    assert len(matches) == 1, f"expected one gate run step with needs.ai-review.result in env, found {len(matches)}"
    return matches[0]


def tool_step() -> dict[str, Any]:
    """The ai-review step that runs tools/ci_review.py."""
    matches = [s for s in steps_of(ai_job()) if "tools/ci_review.py" in str(s.get("run") or "")]
    assert len(matches) == 1, f"expected one ai-review step running tools/ci_review.py, found {len(matches)}"
    return matches[0]


def checkout_steps(j: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in steps_of(j) if str(s.get("uses") or "").startswith("actions/checkout@")]


def deliver_config() -> dict[str, Any]:
    with open(DELIVER_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def all_permission_blocks() -> list[tuple[str, Any]]:
    blocks: list[tuple[str, Any]] = []
    if "permissions" in workflow():
        blocks.append(("<workflow>", workflow()["permissions"]))
    for job_id, j in jobs().items():
        if isinstance(j, dict) and "permissions" in j:
            blocks.append((job_id, j["permissions"]))
    return blocks


# ---------------------------------------------------------------------------------------------------------------
# Script execution helpers
# ---------------------------------------------------------------------------------------------------------------


def find_bash() -> str | None:
    """Return a POSIX bash, avoiding the Windows WSL launchers in System32 and WindowsApps."""
    candidate = shutil.which("bash")
    wsl_launcher = sys.platform == "win32" and candidate is not None and any(
        part in candidate.lower() for part in ("system32", "windowsapps"))
    if candidate and not wsl_launcher:
        return candidate
    git = shutil.which("git")
    if git:
        for parent in Path(git).resolve().parents[:3]:
            for p in (parent / "bin" / "bash.exe", parent / "usr" / "bin" / "bash.exe"):
                if p.is_file():
                    return str(p)
    return None


def expr_values(ai_result: str = "success") -> dict[str, str]:
    """Synthetic values for the expressions the workflow's step env may use."""
    return {
        "needs.ai-review.result": ai_result,
        "needs['ai-review'].result": ai_result,
        "github.token": SYNTHETIC_TOKEN,
        "secrets.GITHUB_TOKEN": SYNTHETIC_TOKEN,
        "github.repository": REPO,
        "github.event.pull_request.base.repo.full_name": REPO,
        "github.event.repository.full_name": REPO,
        "github.event.pull_request.number": PR,
        "github.event.number": PR,
        "secrets.GROQ_API_KEY": SYNTHETIC_KEY,
        "github.event.pull_request.head.sha": HEAD_SHA,
    }


def render_env(j: dict[str, Any], step: dict[str, Any], values: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in merged_env(j, step).items():
        m = EXPR.fullmatch(v.strip())
        if m:
            expr = " ".join(m.group(1).split())
            if expr not in values:
                pytest.skip(f"cannot render env expression {v!r} locally")
            out[k] = values[expr]
        elif EXPR.search(v):
            pytest.skip(f"cannot render env expression {v!r} locally")
        else:
            out[k] = v
    return out


def write_shim(bindir: Path, name: str, body: str) -> None:
    shim = bindir / name
    shim.write_text(body, encoding="utf-8", newline="\n")
    shim.chmod(0o755)


PY = Path(sys.executable).as_posix()

GH_SHIM_PY = """import json, sys, pathlib
here = pathlib.Path(__file__).resolve().parent
with open(here / "gh_calls.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
state = json.loads((here / "gh_state.json").read_text(encoding="utf-8"))
if state["fail"]:
    sys.stderr.write("synthetic gh failure\\n")
    sys.exit(1)
if sys.argv[1:3] == ["pr", "view"]:
    sys.stdout.write("".join(n + "\\n" for n in state["labels"]))
if sys.argv[1:2] == ["api"] and any("check-runs" in a for a in sys.argv[2:]):
    conclusion = state.get("check_conclusion")
    if conclusion:
        sys.stdout.write(conclusion + "\\n")
"""

# Test-only stand-in for `jq [-e] [-r] '<.a.b> [// <json default>]' <file>`, used only when jq is not installed.
JQ_SHIM_PY = """import json, sys
argv = sys.argv[1:]
flags = "".join(a for a in argv if a.startswith("-") and not a.startswith("--"))
long_flags = [a for a in argv if a.startswith("--")]
args = [a for a in argv if not a.startswith("-")]
flt, path = args[0], args[1]
parts = [p.strip() for p in flt.split("//")]
default = json.loads(parts[1]) if len(parts) > 1 else None
with open(path, encoding="utf-8") as f:
    value = json.load(f)
for key in [k for k in parts[0].split(".") if k]:
    value = value.get(key) if isinstance(value, dict) else None
if value is None or value is False:
    value = default
if value is None:
    sys.stdout.write("null\\n")
    sys.exit(1 if ("e" in flags or "--exit-status" in long_flags) else 0)
sys.stdout.write(str(value) + "\\n")
"""


def make_bindir(workdir: Path, labels: list[str], gh_fails: bool = False,
                check_conclusion: str | None = None) -> Path:
    bindir = workdir.parent / f"{workdir.name}-bin"
    bindir.mkdir(parents=True, exist_ok=True)
    (bindir / "gh_shim.py").write_text(GH_SHIM_PY, encoding="utf-8")
    (bindir / "gh_state.json").write_text(
        json.dumps({"labels": labels, "fail": gh_fails, "check_conclusion": check_conclusion}), encoding="utf-8")
    write_shim(bindir, "gh", f'#!/usr/bin/env bash\nexec "{PY}" "{(bindir / "gh_shim.py").as_posix()}" "$@"\n')
    write_shim(bindir, "python3", f'#!/usr/bin/env bash\nexec "{PY}" "$@"\n')
    if shutil.which("jq") is None:
        (bindir / "jq_shim.py").write_text(JQ_SHIM_PY, encoding="utf-8")
        write_shim(bindir, "jq", f'#!/usr/bin/env bash\nexec "{PY}" "{(bindir / "jq_shim.py").as_posix()}" "$@"\n')
    return bindir


@dataclass
class ScriptResult:
    code: int
    output: str
    gh_calls: list[list[str]]


def run_step(j: dict[str, Any], step: dict[str, Any], workdir: Path, values: dict[str, str],
             labels: list[str] | None = None, gh_fails: bool = False,
             check_conclusion: str | None = None) -> ScriptResult:
    bash = find_bash()
    if bash is None:
        pytest.skip("no POSIX bash available")
    workdir.mkdir(parents=True, exist_ok=True)
    bindir = make_bindir(workdir, labels or [], gh_fails, check_conclusion)
    env = dict(os.environ)
    env.pop("GROQ_API_KEY", None)
    env.update(render_env(j, step, values))
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    proc = subprocess.run(
        [bash, "--noprofile", "--norc", "-eo", "pipefail", "-s"],
        input=str(step["run"]), text=True, capture_output=True, env=env, timeout=60, check=False, cwd=workdir,
    )
    calls_file = bindir / "gh_calls.jsonl"
    calls = [json.loads(line) for line in calls_file.read_text(encoding="utf-8").splitlines()] \
        if calls_file.is_file() else []
    return ScriptResult(proc.returncode, proc.stdout + proc.stderr, calls)


def write_workdir_config(workdir: Path, label: str | None = "blocked", ci_label: str | None = "ai-blocked",
                         ci_object: bool = True) -> None:
    """Write .claude/deliver.json into the stand-in checkout from the real settings, with labels overridden.

    label None means no file at all (the base branch does not have the config yet).
    """
    if label is None:
        return
    data = deliver_config()
    data["blocked_label"] = label
    if ci_object:
        data["ci_review"] = {**data.get("ci_review", {}), "blocked_label": ci_label}
    else:
        data.pop("ci_review", None)
    (workdir / ".claude").mkdir(parents=True, exist_ok=True)
    (workdir / ".claude" / "deliver.json").write_text(json.dumps(data), encoding="utf-8")


def run_gate(tmp_path: Path, labels: list[str], ai_result: str = "success", label: str | None = "blocked",
             ci_label: str | None = "ai-blocked", ci_object: bool = True, gh_fails: bool = False,
             check_conclusion: str | None = None) -> ScriptResult:
    workdir = tmp_path / "checkout"
    workdir.mkdir(parents=True, exist_ok=True)
    write_workdir_config(workdir, label, ci_label, ci_object)
    return run_step(gate_job(), gate_script_step(), workdir, expr_values(ai_result), labels, gh_fails,
                    check_conclusion)


def is_check_runs_call(args: list[str]) -> bool:
    return args[:1] == ["api"] and any("check-runs" in a for a in args[1:])


# ---------------------------------------------------------------------------------------------------------------
# Triggers and concurrency (AC-432-1, AC-526-1)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_432_1_pull_request_trigger_types_exact() -> None:
    """AC-432-1: the workflow still triggers on pull_request with exactly the seven listed types (label events
    must still run the gate)."""
    pr = triggers().get("pull_request")
    assert isinstance(pr, dict), "review-gate.yml must trigger on pull_request with types"
    types = pr.get("types")
    assert isinstance(types, list)
    assert set(types) == set(ALL_TYPES)
    assert len(types) == len(ALL_TYPES), "duplicate trigger types"


def test_ac_432_1_not_pull_request_target() -> None:
    """AC-432-1 / AC-523-1 (negative): no pull_request_target, which would run fork code with secrets."""
    assert "pull_request_target" not in triggers()
    assert set(triggers()) == {"pull_request"}


def test_ac_526_1_concurrency_per_pr_no_cancel() -> None:
    """AC-526-1 / FR-526: workflow concurrency is per PR with cancel-in-progress false."""
    conc = workflow().get("concurrency")
    assert isinstance(conc, dict), "workflow-level concurrency must be a mapping with group and cancel-in-progress"
    group = squash(conc.get("group"))
    assert "github.event.pull_request.number" in group
    assert group.startswith("review-gate-")
    assert conc.get("cancel-in-progress") is False


def test_ac_526_1_no_job_cancels_in_progress() -> None:
    """AC-526-1 (negative): no job-level concurrency cancels an in-progress run."""
    for job_id, j in jobs().items():
        conc = j.get("concurrency") if isinstance(j, dict) else None
        if isinstance(conc, dict):
            assert conc.get("cancel-in-progress") is not True, job_id


# ---------------------------------------------------------------------------------------------------------------
# Permissions and pinning (FR-524, FR-527, AC-433-1)
# ---------------------------------------------------------------------------------------------------------------


def test_fr_524_workflow_default_permissions_contents_read() -> None:
    """FR-524 / AC-433-1: the workflow-level token is `contents: read` only."""
    assert workflow().get("permissions") == {"contents": "read"}


def test_fr_524_ai_review_permissions_exact() -> None:
    """FR-524: the AI review job gets exactly contents read, pull-requests write, issues write."""
    assert ai_job().get("permissions") == {"contents": "read", "pull-requests": "write", "issues": "write"}


def test_ac_433_1_gate_permissions_read_only() -> None:
    """AC-433-1 / FR-524 / FR-525: the Review gate job gets exactly contents read, pull-requests read and checks
    read (to look up the head commit's AI review check run)."""
    assert gate_job().get("permissions") == {"contents": "read", "pull-requests": "read", "checks": "read"}


def test_ac_433_1_write_only_in_ai_review_job() -> None:
    """AC-433-1 / FR-524 (negative): only the ai-review job has any write scope, and never write-all."""
    blocks = all_permission_blocks()
    assert blocks, "no permissions block found"
    for where, block in blocks:
        assert block not in ("write-all", "read-all"), where
        assert isinstance(block, dict), f"{where}: permissions must be an explicit mapping"
        writes = {scope for scope, level in block.items() if str(level) == "write"}
        if where == AI_ID:
            assert writes == {"pull-requests", "issues"}
        else:
            assert not writes, f"{where} grants write: {sorted(writes)}"


def test_ac_433_1_every_job_sets_permissions() -> None:
    """AC-433-1 / FR-524: every job sets its own permissions explicitly."""
    for job_id, j in jobs().items():
        assert "permissions" in j, f"job {job_id!r} has no permissions block"


def test_fr_527_actions_pinned_to_sha() -> None:
    """FR-527: every `uses:` in every job is pinned to a 40-hex commit SHA."""
    seen = 0
    for job_id, j in jobs().items():
        for step in j.get("steps") or []:
            if "uses" in step:
                seen += 1
                assert PINNED.match(str(step["uses"])), f"{job_id}: {step['uses']!r} is not pinned to a SHA"
    assert seen >= 2, "expected a checkout in each job"


def test_fr_527_checkouts_do_not_persist_credentials() -> None:
    """FR-527: every checkout sets persist-credentials: false."""
    for job_id in (AI_ID, GATE_ID):
        steps = checkout_steps(jobs()[job_id])
        assert steps, f"{job_id} has no checkout"
        for s in steps:
            assert (s.get("with") or {}).get("persist-credentials") is False, job_id


# ---------------------------------------------------------------------------------------------------------------
# AI review job (AC-521-1, AC-522-1, AC-523-1)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_521_1_ai_review_job_exists() -> None:
    """AC-521-1 / FR-521: a job with id `ai-review` named `AI review` exists."""
    assert ai_job()


def test_ac_521_1_ai_review_runs_only_on_four_types() -> None:
    """AC-521-1: the job's `if:` names the four event actions and no other pull_request type."""
    cond = squash(ai_job().get("if"))
    assert "github.event.action" in cond, "the job must be conditioned on github.event.action"
    for t in AI_TYPES:
        assert f"'{t}'" in cond, f"{t} missing from the ai-review condition"
    for t in set(ALL_TYPES) - set(AI_TYPES) | {"closed", "edited"}:
        assert f"'{t}'" not in cond, f"{t} must not start an AI review"


def test_ac_521_1_ai_review_skipped_for_forks() -> None:
    """AC-521-1 / FR-523: the job runs only when the PR head repo is this repository."""
    cond = squash(ai_job().get("if"))
    assert "github.event.pull_request.head.repo.full_name == github.repository" in cond
    assert "&&" in cond or " and " in cond.lower(), "the fork check must be combined with the type check"


def test_ac_522_1_ai_review_checks_out_base_without_credentials() -> None:
    """AC-522-1 / FR-522: the first step checks out the base sha (pinned) with persist-credentials false."""
    first = steps_of(ai_job())[0]
    assert str(first.get("uses") or "").startswith("actions/checkout@")
    assert PINNED.match(str(first["uses"]))
    w = first.get("with") or {}
    assert squash(w.get("ref")) == "${{ github.event.pull_request.base.sha }}"
    assert w.get("persist-credentials") is False


def test_ac_522_1_only_checkout_and_tool_step() -> None:
    """AC-522-1: after the base checkout, the only other step is the one that runs the tool (no PR-head code)."""
    steps = steps_of(ai_job())
    assert len(steps) == 2
    assert steps[1] is tool_step()
    assert "uses" not in steps[1]


def test_ac_522_1_tool_step_env_and_no_inline_expressions() -> None:
    """AC-522-1 / FR-522: the tool step gets GH_TOKEN, REPO and PR via env, and its script has no `${{`."""
    step = tool_step()
    env = step.get("env") or {}
    assert squash(env.get("GH_TOKEN")) == "${{ github.token }}"
    assert "REPO" in env and "PR" in env
    run = str(step["run"])
    assert "${{" not in run
    assert re.search(r'python3 tools/ci_review\.py --repo "\$REPO" --pr "\$PR"', run)


def test_ac_522_1_tool_missing_warns_and_passes(tmp_path: Path) -> None:
    """AC-522-1: when the base has no tools/ci_review.py, the step prints a ::warning:: and exits 0."""
    workdir = tmp_path / "checkout"
    result = run_step(ai_job(), tool_step(), workdir, expr_values())
    assert result.code == 0, result.output
    assert "::warning::" in result.output
    assert not (workdir / "ci_review_args.json").exists()


def _write_stub(workdir: Path, exit_code: int) -> None:
    (workdir / "tools").mkdir(parents=True, exist_ok=True)
    (workdir / "tools" / "ci_review.py").write_text(
        "import json, os, sys\n"
        "with open('ci_review_args.json', 'w', encoding='utf-8') as f:\n"
        "    json.dump({'argv': sys.argv[1:], 'key': os.environ.get('GROQ_API_KEY'),\n"
        "               'gh_token': os.environ.get('GH_TOKEN')}, f)\n"
        f"sys.exit({exit_code})\n",
        encoding="utf-8",
    )


def test_ac_522_1_tool_present_runs_with_repo_and_pr(tmp_path: Path) -> None:
    """AC-522-1 / FR-521: with tools/ci_review.py present, it runs with --repo and --pr and gets key and token."""
    workdir = tmp_path / "checkout"
    _write_stub(workdir, 0)
    result = run_step(ai_job(), tool_step(), workdir, expr_values())
    assert result.code == 0, result.output
    recorded = json.loads((workdir / "ci_review_args.json").read_text(encoding="utf-8"))
    assert recorded["argv"] == ["--repo", REPO, "--pr", PR]
    assert recorded["key"] == SYNTHETIC_KEY
    assert recorded["gh_token"] == SYNTHETIC_TOKEN
    assert SYNTHETIC_KEY not in result.output


@pytest.mark.parametrize("exit_code", [1, 2, 4, 5], ids=["crash", "bad_input", "gh_error", "llm_error"])
def test_ac_522_2_tool_error_fails_step(tmp_path: Path, exit_code: int) -> None:
    """AC-522-2 / FR-522: a tool error exit (bad input 2, gh failure 4, LLM failure 5, or any other non-zero
    other than 3) fails the AI review step."""
    workdir = tmp_path / "checkout"
    _write_stub(workdir, exit_code)
    result = run_step(ai_job(), tool_step(), workdir, expr_values())
    assert result.code != 0, result.output
    assert (workdir / "ci_review_args.json").exists(), "the tool must actually have run"


def test_ac_522_2_tool_blocked_exit_3_passes_step_with_annotation(tmp_path: Path) -> None:
    """AC-522-2 / FR-522: tool exit 3 (blocked: label set, review posted) ends the step with exit 0 and a
    ::notice:: or ::warning:: annotation; the ai-blocked label is the block signal."""
    workdir = tmp_path / "checkout"
    _write_stub(workdir, 3)
    result = run_step(ai_job(), tool_step(), workdir, expr_values())
    assert result.code == 0, result.output
    assert "::notice::" in result.output or "::warning::" in result.output
    assert (workdir / "ci_review_args.json").exists()


def test_ac_522_2_tool_clean_exit_0_passes_step(tmp_path: Path) -> None:
    """AC-522-2 (negative): tool exit 0 ends the step with exit 0 and no error annotation."""
    workdir = tmp_path / "checkout"
    _write_stub(workdir, 0)
    result = run_step(ai_job(), tool_step(), workdir, expr_values())
    assert result.code == 0, result.output
    assert "::error::" not in result.output


def test_ac_523_1_key_only_in_tool_step_env() -> None:
    """AC-523-1 / FR-523: GROQ_API_KEY appears only in the env of the tool step, set from the repository secret."""
    assert "GROQ_API_KEY" not in json.dumps(workflow().get("env") or {})
    for job_id, j in jobs().items():
        rest = {k: v for k, v in j.items() if k != "steps"}
        assert "GROQ_API_KEY" not in json.dumps(rest, default=str), f"job {job_id} mentions the key outside steps"
        for step in j.get("steps") or []:
            if step is tool_step():
                continue
            assert "GROQ_API_KEY" not in json.dumps(step, default=str), f"{job_id} step {step.get('name')!r}"
    step = tool_step()
    assert squash((step.get("env") or {}).get("GROQ_API_KEY")) == "${{ secrets.GROQ_API_KEY }}"
    assert "GROQ_API_KEY" not in str(step["run"]), "the script must not echo or reference the key"
    assert "GROQ_API_KEY" not in json.dumps(step.get("with") or {})


def test_ac_523_1_only_one_secret_reference() -> None:
    """AC-523-1: the parsed workflow references `secrets.` exactly once (the key in the tool step)."""
    dumped = json.dumps(workflow(), default=str)
    assert dumped.count("secrets.") == 1


def test_ac_523_1_env_name_matches_config() -> None:
    """AC-523-1 / FR-504: the env var name in the workflow is ci_review.api_key_env from config."""
    name = deliver_config()["ci_review"]["api_key_env"]
    assert name in (tool_step().get("env") or {})


# ---------------------------------------------------------------------------------------------------------------
# Review gate job (AC-525-1, FR-525)
# ---------------------------------------------------------------------------------------------------------------


def test_ac_525_1_gate_needs_ai_review_and_runs_unless_cancelled() -> None:
    """AC-525-1 / FR-525: the gate needs ai-review and runs on failure or skip (`!cancelled()`)."""
    j = gate_job()
    needs = j.get("needs")
    assert needs == AI_ID or needs == [AI_ID]
    assert re.search(r"!\s*cancelled\(\)", squash(j.get("if"))), "gate must use `if: ${{ !cancelled() }}`"


def test_ac_525_1_gate_checks_out_base_config_only() -> None:
    """AC-525-1 / FR-527: the gate checks out the base sha, pinned, without credentials."""
    steps = checkout_steps(gate_job())
    assert len(steps) == 1
    w = steps[0].get("with") or {}
    assert squash(w.get("ref")) == "${{ github.event.pull_request.base.sha }}"
    assert w.get("persist-credentials") is False
    assert ".claude/deliver.json" in str(w.get("sparse-checkout") or "")


def test_ac_525_1_gate_step_env() -> None:
    """AC-525-1: the gate step gets the ai-review result, a token, REPO and PR via env."""
    env = gate_script_step().get("env") or {}
    assert squash(env.get("AI_REVIEW_RESULT")) == "${{ needs.ai-review.result }}"
    assert squash(env.get("GH_TOKEN")) == "${{ github.token }}"
    assert "REPO" in env and "PR" in env


def test_ac_525_2_gate_step_env_head_sha() -> None:
    """AC-525-2 / FR-525: the gate step gets the PR head sha through env HEAD_SHA."""
    env = gate_script_step().get("env") or {}
    assert squash(env.get("HEAD_SHA")) == "${{ github.event.pull_request.head.sha }}"


def test_ac_525_2_head_sha_only_through_env() -> None:
    """AC-525-2: the head sha reaches the script only through env: no `${{` in any run block, and the gate script
    names $HEAD_SHA, not the expression."""
    for job_id, j in jobs().items():
        for step in j.get("steps") or []:
            run = str(step.get("run") or "")
            assert "${{" not in run, f"{job_id} step {step.get('name')!r} expands an expression inline"
            assert "head.sha" not in run, f"{job_id} step {step.get('name')!r}"
    run = str(gate_script_step()["run"])
    assert "$HEAD_SHA" in run or "${HEAD_SHA}" in run


def test_ac_525_2_gate_script_queries_check_runs() -> None:
    """AC-525-2 (static): the gate script calls the check-runs API with --paginate and a jq filter naming
    the `AI review` check."""
    run = str(gate_script_step()["run"])
    assert "check-runs" in run
    assert "--paginate" in run
    assert AI_CHECK_NAME in run


def test_ac_525_1_labels_not_from_event() -> None:
    """AC-525-1 / FR-525: labels are read live from the API, not from github.event.pull_request.labels."""
    assert EVENT_LABELS_EXPR not in json.dumps(gate_job(), default=str)
    run = str(gate_script_step()["run"])
    assert "gh pr view" in run and "labels" in run


def test_ac_525_1_no_inline_expressions_in_scripts() -> None:
    """AC-525-1 / AC-433-1: no run script in any job expands `${{ }}` (values arrive through env)."""
    for job_id, j in jobs().items():
        for step in j.get("steps") or []:
            assert "${{" not in str(step.get("run") or ""), f"{job_id} step {step.get('name')!r}"


def test_ac_525_1_gate_script_names_both_labels() -> None:
    """AC-525-1 / FR-525: the gate script reads blocked_label and ci_review.blocked_label from config."""
    run = str(gate_script_step()["run"])
    assert ".blocked_label" in run
    assert ".ci_review.blocked_label" in run
    assert re.search(r"\bexit\s+1\b", run)


@pytest.mark.parametrize(
    ("ai_result", "labels", "fails"),
    [
        ("success", [], False),
        ("success", ["enhancement"], False),
        ("success", ["blocked"], True),
        ("success", ["ai-blocked"], True),
        ("success", ["enhancement", "ai-blocked"], True),
        ("success", ["blocked", "ai-blocked"], True),
        ("success", ["not-blocked"], False),
        ("success", ["blocked-ish"], False),
        ("success", ["blocked-later"], False),
        ("success", ["not-ai-blocked"], False),
        ("success", ["ai-blocked-later"], False),
        ("success", ["blocked by infra"], False),
        ("failure", [], True),
        ("failure", ["enhancement"], True),
        ("cancelled", [], True),
        ("cancelled", ["enhancement"], True),
        ("", [], True),
        ("neutral", [], True),
    ],
    ids=["clean_no_labels", "clean_other_label", "deliver_label", "ci_label", "ci_label_among_others",
         "both_labels", "lookalike_not_blocked", "lookalike_blocked_ish", "lookalike_blocked_later",
         "lookalike_not_ai_blocked", "lookalike_ai_blocked_later", "lookalike_with_spaces", "ai_failed",
         "ai_failed_other_label", "ai_cancelled", "ai_cancelled_other_label", "ai_result_empty",
         "ai_result_unknown"],
)
def test_ac_525_1_gate_exit_code(tmp_path: Path, ai_result: str, labels: list[str], fails: bool) -> None:
    """AC-525-1: the gate fails when the AI review result is anything but success or skipped (failure, cancelled,
    empty, unknown), or either label is present (exact match), and passes with success and no blocking label.
    Lookalike labels never fail the gate. (Skipped is covered by the AC-525-2 tests.)"""
    result = run_gate(tmp_path, labels, ai_result)
    assert (result.code != 0) is fails, f"ai={ai_result} labels={labels} exit={result.code}\n{result.output}"
    if fails:
        assert "::error::" in result.output


def test_ac_525_1_success_needs_no_check_runs_lookup(tmp_path: Path) -> None:
    """AC-525-1 / AC-525-2: with AI review success and no labels the gate passes without a check-runs lookup."""
    result = run_gate(tmp_path, [], "success")
    assert result.code == 0, result.output
    assert not [c for c in result.gh_calls if is_check_runs_call(c)], result.gh_calls


def test_ac_525_1_cancelled_fails_without_label_read(tmp_path: Path) -> None:
    """AC-525-1 (edge): a cancelled AI review fails the gate even if every gh call would fail."""
    result = run_gate(tmp_path, [], ai_result="cancelled", gh_fails=True)
    assert result.code != 0
    assert "::error::" in result.output


# AC-525-2: AI review skipped (label and draft events)


@pytest.mark.parametrize(
    ("conclusion", "labels", "fails"),
    [
        ("success", [], False),
        ("success", ["enhancement"], False),
        ("failure", [], True),
        ("cancelled", [], True),
        (None, [], True),
        ("timed_out", [], True),
        ("neutral", [], True),
        ("skipped", [], True),
        ("Success", [], True),
        ("failure\nsuccess", [], True),
        ("success", ["ai-blocked"], True),
        ("success", ["blocked"], True),
    ],
    ids=["success", "success_other_label", "failure", "cancelled", "no_completed_run", "timed_out", "neutral",
         "skipped_conclusion", "wrong_case", "multiple_lines", "success_ci_label", "success_deliver_label"],
)
def test_ac_525_2_skipped_uses_head_commit_check_run(tmp_path: Path, conclusion: str | None, labels: list[str],
                                                     fails: bool) -> None:
    """AC-525-2: when AI review was skipped, the gate passes only if the latest completed, non-skipped `AI review`
    check run on the head sha concluded exactly `success` and no blocking label is present."""
    result = run_gate(tmp_path, labels, "skipped", check_conclusion=conclusion)
    assert (result.code != 0) is fails, f"conclusion={conclusion!r} labels={labels} exit={result.code}\n" \
                                        f"{result.output}"
    if fails:
        assert "::error::" in result.output


def test_ac_525_2_skipped_check_runs_call_shape(tmp_path: Path) -> None:
    """AC-525-2: the lookup is `gh api repos/<REPO>/commits/<HEAD_SHA>/check-runs --paginate --jq <filter>` with the
    head sha from env and a filter naming `AI review`."""
    result = run_gate(tmp_path, [], "skipped", check_conclusion="success")
    assert result.code == 0, result.output
    calls = [c for c in result.gh_calls if is_check_runs_call(c)]
    assert len(calls) == 1, result.gh_calls
    call = calls[0]
    assert f"repos/{REPO}/commits/{HEAD_SHA}/check-runs" in call
    assert "--paginate" in call
    assert "--jq" in call
    assert AI_CHECK_NAME in call[call.index("--jq") + 1]


def test_ac_525_2_skipped_success_still_reads_labels_live(tmp_path: Path) -> None:
    """AC-525-2: after a successful check-run lookup the gate still reads the labels live."""
    result = run_gate(tmp_path, ["enhancement"], "skipped", check_conclusion="success")
    assert result.code == 0, result.output
    assert [c for c in result.gh_calls if c[:2] == ["pr", "view"]], result.gh_calls


def test_ac_525_2_skipped_gh_failure_fails_closed(tmp_path: Path) -> None:
    """AC-525-2 (edge): when the check-runs lookup itself fails, the gate fails rather than passing."""
    result = run_gate(tmp_path, [], "skipped", gh_fails=True, check_conclusion="success")
    assert result.code != 0


def test_ac_525_1_gate_reads_labels_live_for_this_pr(tmp_path: Path) -> None:
    """AC-525-1 / FR-525: the gate calls `gh pr view <PR> --repo <REPO>` with --json labels."""
    result = run_gate(tmp_path, ["enhancement"])
    assert result.code == 0, result.output
    views = [c for c in result.gh_calls if c[:2] == ["pr", "view"]]
    assert len(views) == 1, result.gh_calls
    v = views[0]
    assert PR in v
    assert v[v.index("--repo") + 1] == REPO
    assert v[v.index("--json") + 1] == "labels"


def test_ac_525_1_gate_gh_failure_fails_closed(tmp_path: Path) -> None:
    """AC-525-1 (edge): when the label read fails, the gate fails rather than passing."""
    result = run_gate(tmp_path, [], gh_fails=True)
    assert result.code != 0


@pytest.mark.parametrize(
    ("labels", "fails"),
    [
        (["agent-blocked"], True),
        (["ci-flag"], True),
        (["enhancement", "ci-flag"], True),
        (["blocked"], False),
        (["ai-blocked"], False),
        (["agent-blocked-later"], False),
        ([], False),
    ],
    ids=["configured_deliver_label", "configured_ci_label", "ci_among_others", "default_deliver_label",
         "default_ci_label", "lookalike", "no_labels"],
)
def test_ac_525_1_gate_uses_configured_labels(tmp_path: Path, labels: list[str], fails: bool) -> None:
    """AC-525-1 / FR-428 / FR-511: with blocked_label `agent-blocked` and ci_review.blocked_label `ci-flag` in the
    checkout's config, the gate fails on those labels and passes on the defaults, so labels come from config."""
    result = run_gate(tmp_path, labels, label="agent-blocked", ci_label="ci-flag")
    assert (result.code != 0) is fails, f"labels={labels} exit={result.code}\n{result.output}"


@pytest.mark.parametrize(
    ("labels", "fails"),
    [(["blocked"], True), (["ai-blocked"], True), (["enhancement"], False), ([], False)],
    ids=["deliver_label", "ci_label", "other_label", "no_labels"],
)
def test_ac_525_1_gate_without_config_uses_fallbacks(tmp_path: Path, labels: list[str], fails: bool) -> None:
    """AC-525-1 (missing field): with no .claude/deliver.json on the base, the gate warns and uses the fallback
    labels `blocked` and `ai-blocked`."""
    result = run_gate(tmp_path, labels, label=None)
    assert (result.code != 0) is fails, f"labels={labels} exit={result.code}\n{result.output}"
    assert "::warning::" in result.output


@pytest.mark.parametrize(
    ("labels", "fails"),
    [(["ai-blocked"], True), (["blocked"], True), (["enhancement"], False)],
    ids=["fallback_ci_label", "deliver_label", "other_label"],
)
def test_ac_525_1_gate_config_without_ci_review_uses_ci_fallback(tmp_path: Path, labels: list[str],
                                                                 fails: bool) -> None:
    """AC-525-1 (missing field): a base config with no `ci_review` object falls back to `ai-blocked` for the CI
    label and still reads blocked_label."""
    result = run_gate(tmp_path, labels, ci_object=False)
    assert (result.code != 0) is fails, f"labels={labels} exit={result.code}\n{result.output}"


def test_ac_525_1_gate_ai_failure_does_not_need_labels(tmp_path: Path) -> None:
    """AC-525-1: when AI review failed, the gate fails even if the label read would fail too."""
    result = run_gate(tmp_path, [], ai_result="failure", gh_fails=True)
    assert result.code != 0
    assert "::error::" in result.output
