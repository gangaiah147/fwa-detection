"""Static and script checks of .github/workflows/review-gate.yml (spec 004-deliver-pipeline, FR-431 to FR-433).

Written before the workflow exists (Constitution Article VII); these tests fail until task T406 adds it.

PyYAML (YAML 1.1) parses the workflow's `on:` key as boolean True, so triggers are looked up under both keys.
AC-431-1 is checked statically, and also by running the gate step's bash script with a synthetic label list
when a non-WSL bash is available (skipped otherwise). The label value is rendered in the same shape GitHub
would give for the expression the workflow uses (toJSON of names, toJSON of label objects, or join of names).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "review-gate.yml"
DELIVER_CONFIG_PATH = ROOT / ".claude" / "deliver.json"
JOB_NAME = "Review gate"
LABELS_EXPR = "github.event.pull_request.labels"
EXPR = re.compile(r"\$\{\{\s*(.*?)\s*\}\}", re.DOTALL)


# ---------------------------------------------------------------------------------------------------------------
# Loaders and helpers
# ---------------------------------------------------------------------------------------------------------------


@cache
def workflow() -> dict[str, Any]:
    assert WORKFLOW_PATH.is_file(), f"{WORKFLOW_PATH.relative_to(ROOT)} does not exist yet (task T406)"
    with open(WORKFLOW_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    assert isinstance(data, dict), "review-gate.yml is not a YAML mapping"
    return data


def triggers() -> dict[str, Any]:
    wf = workflow()
    on = wf.get(True, wf.get("on"))
    assert isinstance(on, dict), "review-gate.yml has no `on:` mapping"
    return on


def gate_job() -> dict[str, Any]:
    js = workflow().get("jobs") or {}
    matches = [j for j in js.values() if isinstance(j, dict) and j.get("name") == JOB_NAME]
    assert len(matches) == 1, f"expected exactly one job named {JOB_NAME!r}, found {len(matches)}"
    return matches[0]


def merged_env(step: dict[str, Any]) -> dict[str, str]:
    env: dict[str, str] = {}
    for source in (workflow().get("env"), gate_job().get("env"), step.get("env")):
        if isinstance(source, dict):
            env.update({str(k): str(v) for k, v in source.items()})
    return env


def labels_env_names(env: dict[str, str]) -> list[str]:
    return [k for k, v in env.items() if LABELS_EXPR in v]


def gate_steps() -> list[dict[str, Any]]:
    """Run steps of the Review gate job that read the label env var."""
    out = []
    for step in gate_job().get("steps") or []:
        run = str(step.get("run") or "")
        names = labels_env_names(merged_env(step))
        if run and any(re.search(rf"\$\{{?{re.escape(n)}\b", run) for n in names):
            out.append(step)
    return out


def blocked_label() -> str:
    with open(DELIVER_CONFIG_PATH, encoding="utf-8") as f:
        return str(json.load(f)["blocked_label"])


def all_permission_blocks() -> list[Any]:
    blocks = []
    if "permissions" in workflow():
        blocks.append(workflow()["permissions"])
    for job in (workflow().get("jobs") or {}).values():
        if isinstance(job, dict) and "permissions" in job:
            blocks.append(job["permissions"])
    return blocks


# ---------------------------------------------------------------------------------------------------------------
# Script execution helpers (AC-431-1 runtime check)
# ---------------------------------------------------------------------------------------------------------------


def find_bash() -> str | None:
    """Return a POSIX bash, avoiding the Windows WSL launcher in System32."""
    candidate = shutil.which("bash")
    if candidate and not (sys.platform == "win32" and "system32" in candidate.lower()):
        return candidate
    git = shutil.which("git")
    if git:
        for parent in Path(git).resolve().parents[:3]:
            for p in (parent / "bin" / "bash.exe", parent / "usr" / "bin" / "bash.exe"):
                if p.is_file():
                    return str(p)
    return None


def render_labels(expr_value: str, labels: list[str]) -> str | None:
    """Render the env value GitHub would produce for the workflow's labels expression, or None if unknown."""
    m = EXPR.fullmatch(expr_value.strip())
    if not m:
        return None
    expr = m.group(1)
    if re.fullmatch(r"toJSON\(\s*github\.event\.pull_request\.labels\.\*\.name\s*\)", expr, re.IGNORECASE):
        return json.dumps(labels)
    if re.fullmatch(r"toJSON\(\s*github\.event\.pull_request\.labels\s*\)", expr, re.IGNORECASE):
        return json.dumps([{"name": n, "color": "ededed"} for n in labels])
    j = re.fullmatch(r"join\(\s*github\.event\.pull_request\.labels\.\*\.name\s*(?:,\s*'([^']*)'\s*)?\)", expr)
    if j:
        return (j.group(1) if j.group(1) is not None else ",").join(labels)
    return None


JQ_SHIM = """#!/usr/bin/env bash
# Test-only stand-in for `jq -er '.<key>' <file>`: prints the top-level key with no trailing newline.
exec "{python}" -c 'import json, sys
args = [a for a in sys.argv[1:] if not a.startswith("-")]
key, path = args[0].lstrip("."), args[1]
with open(path, encoding="utf-8") as f:
    sys.stdout.write(str(json.load(f)[key]))' "$@"
"""


def write_workdir_config(workdir: Path, label: str) -> None:
    """Write .claude/deliver.json into the stand-in checkout: the real settings with blocked_label overridden."""
    with open(DELIVER_CONFIG_PATH, encoding="utf-8") as f:
        data = json.load(f)
    data["blocked_label"] = label
    (workdir / ".claude").mkdir(parents=True, exist_ok=True)
    (workdir / ".claude" / "deliver.json").write_text(json.dumps(data), encoding="utf-8")


def jq_shim_dir(workdir: Path) -> Path | None:
    """If jq is not installed, put a jq shim in a bin dir next to the checkout and return that dir."""
    if shutil.which("jq") is not None:
        return None
    bindir = workdir.parent / f"{workdir.name}-bin"
    bindir.mkdir(parents=True, exist_ok=True)
    shim = bindir / "jq"
    shim.write_text(JQ_SHIM.format(python=Path(sys.executable).as_posix()), encoding="utf-8", newline="\n")
    shim.chmod(0o755)
    return bindir


def run_gate(labels: list[str], workdir: Path, config_label: str = "blocked") -> int:
    """Run the gate step(s) in workdir with a rendered label env var; return the first non-zero exit code.

    workdir stands in for the checkout. .claude/deliver.json is always written into it with `config_label`, so
    the script's config branch always runs. When jq is not installed, a small jq shim is put first on PATH.
    """
    bash = find_bash()
    if bash is None:
        pytest.skip("no POSIX bash available")
    steps = gate_steps()
    assert steps, "no run step in the Review gate job reads the labels env var"
    write_workdir_config(workdir, config_label)
    shim = jq_shim_dir(workdir)
    code = 0
    for step in steps:
        script = str(step["run"])
        env = dict(os.environ)
        if shim is not None:
            env["PATH"] = str(shim) + os.pathsep + env.get("PATH", "")
        for k, v in merged_env(step).items():
            if LABELS_EXPR in v:
                rendered = render_labels(v, labels)
                if rendered is None:
                    pytest.skip(f"cannot render labels expression {v!r} locally")
                env[k] = rendered
            elif EXPR.search(v):
                pytest.skip(f"cannot render env expression {v!r} locally")
            else:
                env[k] = v
        proc = subprocess.run(
            [bash, "--noprofile", "--norc", "-eo", "pipefail", "-s"],
            input=script, text=True, capture_output=True, env=env, timeout=60, check=False, cwd=workdir,
        )
        code = code or proc.returncode
    return code


# ---------------------------------------------------------------------------------------------------------------
# FR-431 / AC-431-1: fail while labelled blocked
# ---------------------------------------------------------------------------------------------------------------


def test_ac_431_1_job_named_review_gate() -> None:
    """AC-431-1 / FR-431: the workflow has one job whose check name is `Review gate`."""
    assert gate_job()


def test_ac_431_1_script_tests_label_env_for_blocked() -> None:
    """AC-431-1 (static): a gate step reads the labels env var and compares it against the blocked label."""
    steps = gate_steps()
    assert steps, "no run step in the Review gate job reads the labels env var"
    label = blocked_label()
    for step in steps:
        env = merged_env(step)
        mentions_label = label in str(step["run"]) or any(v == label for v in env.values())
        assert mentions_label, f"gate step never refers to the {label!r} label"
        assert re.search(r"\bexit\s+1\b|\bfalse\b|::error", str(step["run"])), "gate step has no failing path"


@pytest.mark.parametrize(
    ("labels", "fails"),
    [
        (["blocked"], True),
        (["enhancement", "blocked"], True),
        (["enhancement"], False),
        ([], False),
        (["not-blocked"], False),
        (["blocked-later"], False),
    ],
    ids=["only_blocked", "blocked_among_others", "other_label", "no_labels", "suffix_lookalike", "prefix_lookalike"],
)
def test_ac_431_1_script_exit_code_by_labels(labels: list[str], fails: bool, tmp_path: Path) -> None:
    """AC-431-1: the gate script fails when the labels include `blocked` and passes when they don't.

    The checkout's .claude/deliver.json sets blocked_label to `blocked`, so the config branch runs. Lookalike labels
    that only contain the word (for example `not-blocked`) must not fail the gate.
    """
    code = run_gate(labels, tmp_path, config_label="blocked")
    assert (code != 0) is fails, f"labels={labels} exit={code}"


@pytest.mark.parametrize(
    ("labels", "fails"),
    [
        (["agent-blocked"], True),
        (["enhancement", "agent-blocked"], True),
        (["blocked"], False),
        (["agent-blocked-later"], False),
        ([], False),
    ],
    ids=["configured_label", "configured_among_others", "default_label_only", "lookalike", "no_labels"],
)
def test_ac_431_1_script_uses_configured_label(labels: list[str], fails: bool, tmp_path: Path) -> None:
    """AC-431-1 / FR-428: with blocked_label `agent-blocked` in the checkout's config, the gate fails on that label
    and passes on the default `blocked`, proving the label comes from config and not from the script's fallback."""
    code = run_gate(labels, tmp_path, config_label="agent-blocked")
    assert (code != 0) is fails, f"labels={labels} exit={code}"


# ---------------------------------------------------------------------------------------------------------------
# FR-432 / AC-432-1: triggers
# ---------------------------------------------------------------------------------------------------------------


def test_ac_432_1_pull_request_trigger_types_exact() -> None:
    """AC-432-1: the workflow triggers on pull_request with exactly the seven listed types."""
    pr = triggers().get("pull_request")
    assert isinstance(pr, dict), "review-gate.yml must trigger on pull_request with types"
    expected = {"opened", "reopened", "synchronize", "labeled", "unlabeled", "ready_for_review", "converted_to_draft"}
    types = pr.get("types")
    assert isinstance(types, list)
    assert set(types) == expected
    assert len(types) == len(expected), "duplicate trigger types"


def test_ac_432_1_not_pull_request_target() -> None:
    """AC-432-1 / AC-433-1 (negative): the gate does not use pull_request_target, which runs with a write token."""
    assert "pull_request_target" not in triggers()


# ---------------------------------------------------------------------------------------------------------------
# FR-433 / AC-433-1: read-only token, labels only through env
# ---------------------------------------------------------------------------------------------------------------


def test_ac_433_1_permissions_contents_read_only() -> None:
    """AC-433-1: the token the gate job gets is `contents: read` only."""
    job = gate_job()
    effective = job.get("permissions", workflow().get("permissions"))
    assert effective is not None, "permissions must be set explicitly (the default token may be write)"
    assert effective == {"contents": "read"}


def test_ac_433_1_no_write_permission_anywhere() -> None:
    """AC-433-1: no permissions block in the workflow grants write."""
    blocks = all_permission_blocks()
    assert blocks, "no permissions block found"
    for block in blocks:
        assert block != "write-all"
        if isinstance(block, dict):
            for scope, level in block.items():
                assert str(level) in ("read", "none"), f"{scope}: {level}"


def test_ac_433_1_labels_reach_script_only_through_env() -> None:
    """AC-433-1: labels come from github.event.pull_request.labels via env, and no run script has `${{`."""
    steps = gate_steps()
    assert steps, "no run step in the Review gate job reads the labels env var"
    for step in gate_job().get("steps") or []:
        run = str(step.get("run") or "")
        assert "${{" not in run, f"step {step.get('name')!r} expands an expression inside its script"
        assert LABELS_EXPR not in run


def test_ac_433_1_labels_env_uses_event_expression() -> None:
    """AC-433-1: the labels env var is set from an expression on github.event.pull_request.labels."""
    for step in gate_steps():
        names = labels_env_names(merged_env(step))
        assert names
        for n in names:
            assert EXPR.search(merged_env(step)[n]), f"{n} is not set from a ${{{{ }}}} expression"
