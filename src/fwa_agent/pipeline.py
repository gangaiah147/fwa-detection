"""FWA Detection Agent pipeline skeleton (spec 001, FR-001 to FR-009).

Day 1: step names, order and config loading only. Steps are built on Days 5 to 7.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "thresholds.json"

# (step number, name, requirement ID, planned module)
STEPS: list[tuple[int, str, str, str]] = [
    (1, "intake", "FR-001", "fwa_agent.intake"),
    (2, "validate", "FR-002", "fwa_agent.validate"),
    (3, "rules", "FR-003", "fwa_agent.rules"),
    (4, "peers", "FR-004", "fwa_agent.peers"),
    (5, "anomaly", "FR-005", "fwa_agent.anomaly"),
    (6, "risk_score", "FR-006", "fwa_agent.scoring"),
    (7, "classify", "FR-007", "fwa_agent.classify"),
    (8, "explain", "FR-008", "fwa_agent.explain"),
    (9, "queue_and_log", "FR-009", "fwa_agent.queue"),
]


def load_config(path: Path = CONFIG_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run(batch_path: Path, config: dict | None = None) -> list[dict]:
    """Run steps 1 to 9 on an uploaded batch. Built on Day 7 (task T057)."""
    raise NotImplementedError("Pipeline steps are implemented on Days 5 to 7. See specs/001-fwa-detection-agent/tasks.md")
