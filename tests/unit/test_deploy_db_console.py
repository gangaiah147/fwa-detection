"""SQL console sidecar image and manifests (spec 006 T602: AC-621-1, AC-622-1, AC-623-1; FR-621 to FR-623).

Static checks on deploy/db-console/Dockerfile and deploy/k8s.yaml. Expected to FAIL until task T607.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "deploy" / "db-console" / "Dockerfile"
K8S = ROOT / "deploy" / "k8s.yaml"


def _instructions(text: str) -> list[tuple[str, str]]:
    """Dockerfile instructions (keyword, args) with line continuations joined and comments dropped."""
    joined = re.sub(r"\\\r?\n", " ", text)
    out = []
    for line in joined.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        keyword, _, args = line.partition(" ")
        out.append((keyword.upper(), args.strip()))
    return out


@pytest.fixture(scope="module")
def dockerfile() -> list[tuple[str, str]]:
    assert DOCKERFILE.exists(), "deploy/db-console/Dockerfile is missing"
    return _instructions(DOCKERFILE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def k8s_docs() -> list[dict]:
    with open(K8S, encoding="utf-8") as f:
        return [d for d in yaml.safe_load_all(f) if d]


def _find(docs: list[dict], kind: str, name: str) -> dict:
    found = [d for d in docs if d.get("kind") == kind and d.get("metadata", {}).get("name") == name]
    assert found, f"{kind}/{name} not in deploy/k8s.yaml"
    return found[0]


@pytest.fixture(scope="module")
def pod_spec(k8s_docs) -> dict:
    return _find(k8s_docs, "Deployment", "fwa-agent")["spec"]["template"]["spec"]


@pytest.fixture(scope="module")
def console(pod_spec) -> dict:
    found = [c for c in pod_spec["containers"] if c["name"] == "db-console"]
    assert found, "container db-console not in the fwa-agent pod"
    return found[0]


# ---------------------------------------------------------------------------- AC-621-1


def test_ac_621_1_base_is_python_311_slim(dockerfile):
    """AC-621-1 / FR-621: the console image is built on Python 3.11 slim."""
    froms = [args for kw, args in dockerfile if kw == "FROM"]
    assert froms and re.search(r"python:3\.11[\w.-]*slim", froms[-1]), froms


def test_ac_621_1_installs_sqlite3_cli(dockerfile):
    """AC-621-1: the image installs the sqlite3 CLI."""
    runs = " ".join(args for kw, args in dockerfile if kw == "RUN")
    assert re.search(r"(apt-get|apk)\s+(-\S+\s+)*(install|add)\b[^;&|]*\bsqlite3\b", runs), runs


def test_ac_621_1_sqlite_web_pinned(dockerfile):
    """AC-621-1: sqlite-web is installed with an exact == pin."""
    runs = " ".join(args for kw, args in dockerfile if kw == "RUN")
    assert re.search(r"\bsqlite-web==\d+(\.\d+)*\b", runs), runs
    assert not re.search(r"\bsqlite-web(?!==)(\s|$|>|<|~)", runs), "sqlite-web must be pinned with =="


def test_ac_621_1_runs_as_non_root(dockerfile):
    """AC-621-1: the image's final USER is a non-root uid (not root, not 0)."""
    users = [args.split(":")[0].strip() for kw, args in dockerfile if kw == "USER"]
    assert users, "Dockerfile has no USER instruction (it would run as root)"
    assert users[-1] not in ("root", "0"), users[-1]


def test_ac_621_1_serves_runtime_db_on_8080(dockerfile):
    """AC-621-1 / FR-621: the console serves /app/data/runtime/fwa.db on port 8080."""
    text = " ".join(args for _, args in dockerfile)
    assert "8080" in text
    assert "/app/data/runtime/fwa.db" in text


# ---------------------------------------------------------------------------- AC-622-1


def test_ac_622_1_mounts_runtime_volume(console, pod_spec):
    """AC-622-1: db-console mounts volume runtime at /app/data/runtime, the same volume as the api."""
    mounts = {(m["name"], m["mountPath"]) for m in console.get("volumeMounts", [])}
    assert ("runtime", "/app/data/runtime") in mounts, mounts
    api = next(c for c in pod_spec["containers"] if c["name"] == "api")
    assert ("runtime", "/app/data/runtime") in {(m["name"], m["mountPath"]) for m in api["volumeMounts"]}
    assert any(v["name"] == "runtime" for v in pod_spec["volumes"])


def test_ac_622_1_runs_as_non_root(console, pod_spec):
    """AC-622-1: db-console runs as non-root (its own or the pod's security context)."""
    merged = {**pod_spec.get("securityContext", {}), **console.get("securityContext", {})}
    assert merged.get("runAsNonRoot") is True or merged.get("runAsUser", 0) != 0, merged
    assert merged.get("runAsUser", 1) != 0


def test_ac_622_1_hardened_security_context(console):
    """AC-622-1: allowPrivilegeEscalation false, all capabilities dropped, read-only root filesystem."""
    sc = console.get("securityContext", {})
    assert sc.get("allowPrivilegeEscalation") is False, sc
    assert "ALL" in sc.get("capabilities", {}).get("drop", []), sc
    assert sc.get("readOnlyRootFilesystem") is True, sc


def test_ac_622_1_has_own_tmp(console, pod_spec):
    """AC-622-1 / FR-622: with a read-only root filesystem, db-console has a writable /tmp mount."""
    tmp = [m for m in console.get("volumeMounts", []) if m["mountPath"] == "/tmp"]
    assert tmp, "db-console has no /tmp mount"
    names = {v["name"] for v in pod_spec["volumes"]}
    assert tmp[0]["name"] in names


def test_ac_622_1_api_container_unchanged(pod_spec):
    """AC-622-1 negative case: the api container keeps port 8000 and its hardened security context."""
    api = next(c for c in pod_spec["containers"] if c["name"] == "api")
    assert {p["containerPort"] for p in api["ports"]} == {8000}
    sc = api["securityContext"]
    assert sc["allowPrivilegeEscalation"] is False and sc["readOnlyRootFilesystem"] is True


# ---------------------------------------------------------------------------- AC-623-1


def test_ac_623_1_service_ports(k8s_docs):
    """AC-623-1: service fwa-agent exposes 8000/30800 and 8080/30801."""
    svc = _find(k8s_docs, "Service", "fwa-agent")
    ports = {(p["port"], p.get("nodePort")) for p in svc["spec"]["ports"]}
    assert (8000, 30800) in ports, ports
    assert (8080, 30801) in ports, ports


def test_ac_623_1_console_port_targets_container(k8s_docs, console):
    """AC-623-1: service port 8080 targets the db-console container port."""
    svc = _find(k8s_docs, "Service", "fwa-agent")
    port = next(p for p in svc["spec"]["ports"] if p["port"] == 8080)
    target = port.get("targetPort", 8080)
    container_ports = {p["containerPort"] for p in console.get("ports", [])}
    named = {p.get("name") for p in console.get("ports", [])}
    assert target in container_ports or target in named, (target, container_ports)


def test_ac_623_1_multi_port_service_ports_named(k8s_docs):
    """AC-623-1 edge: Kubernetes requires every port of a multi-port Service to have a unique name."""
    ports = _find(k8s_docs, "Service", "fwa-agent")["spec"]["ports"]
    if len(ports) > 1:
        names = [p.get("name") for p in ports]
        assert all(names) and len(set(names)) == len(names), names
