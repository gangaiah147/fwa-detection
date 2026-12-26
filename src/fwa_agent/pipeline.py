"""FWA Detection Agent pipeline, steps 1 to 9 (spec 001 FR-001 to FR-009; task T057).

The agent flags claims for human review only. Nothing here denies, holds, approves or adjusts a claim
(Constitution Article I).
"""

from __future__ import annotations

import sqlite3
import uuid
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fwa_agent import config as _config
from fwa_agent import config_repo, reference_repo
from fwa_agent.anomaly import score_anomaly
from fwa_agent.audit import AuditLog
from fwa_agent.classify import classify
from fwa_agent.db import Database
from fwa_agent.explain import reason_for, summary
from fwa_agent.intake import FileRejected, _parse_csv, parse_upload
from fwa_agent.models import AgentResult, AnomalyResult, ClaimLine, Rejection, RuleHit
from fwa_agent.peers import PeerStats
from fwa_agent.population import population_id
from fwa_agent.queue import record
from fwa_agent.reference import Reference
from fwa_agent.rules import RuleEnv, enabled_rules
from fwa_agent.schemas import EVAL_ONLY_COLUMNS
from fwa_agent.scoring import score
from fwa_agent.store import Store
from fwa_agent.validate import validate

ROOT = _config.ROOT
CONFIG_PATH = _config.CONFIG_PATH

# (step number, name, requirement ID, module)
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

__all__ = [
    "CONFIG_PATH",
    "ROOT",
    "STEPS",
    "AgentContext",
    "FileRejected",
    "RunOutput",
    "load_config",
    "run",
    "score_claim",
]


def load_config(path: Path = CONFIG_PATH) -> dict:
    return _config.load_config(path)


def _today() -> date:
    return datetime.now(UTC).date()


@dataclass
class AgentContext:
    """What one agent instance runs with: live config and reference data, the store and the audit log.

    `from_paths` builds a live context: config and reference data come from the database and are
    reloaded before every run (spec 006 FR-612). A context built directly (tests) has no `file_config`
    and keeps the values it was given.
    """

    config: dict
    reference: Reference
    store: Store
    audit: AuditLog
    file_config: dict | None = None   # thresholds.json as read from Git; None means a static context
    root: Path = ROOT                 # repo root, for population.reference_dir
    config_path: Path = CONFIG_PATH   # the thresholds file, re-read by reload_thresholds_file()

    @classmethod
    def from_paths(cls, config_path: Path = CONFIG_PATH, db_path: Path | str | None = None,
                   audit_path: Path | str | None = None, root: Path = ROOT) -> AgentContext:
        file_cfg = load_config(config_path)
        db = Database(db_path if db_path is not None else root / file_cfg["runtime"]["database"])
        reference_repo.seed_from_csv(db, file_cfg, root)      # first start only: data/reference -> DB
        config_repo.seed_from_file(db, file_cfg)              # first start, or a new file version
        audit = AuditLog(audit_path if audit_path is not None else root / file_cfg["runtime"]["audit_log"])
        context = cls(file_cfg, reference_repo.load(db), Store(db), audit,
                      file_config=file_cfg, root=Path(root), config_path=Path(config_path))
        try:
            context.reload()
        except FileRejected as exc:
            # FR-618: start anyway on the file config; uploads are rejected until the values are fixed.
            audit.append({"event": exc.reason, "detail": exc.detail, "config_version": file_cfg["version"]})
        return context

    @property
    def db(self) -> Database:
        return self.store.db

    # ---- reloads (the pipeline calls reload() before every run; the API calls the others)

    def reload(self) -> None:
        """Read the live config and reference tables from the database (FR-612, FR-613).

        Both are read first and then swapped in together, so a failure leaves the context as it was.
        """
        if self.file_config is None:
            return
        try:
            config = config_repo.load(self.db, self.file_config)
            reference = reference_repo.load(self.db)
        except _config.ConfigError as exc:
            raise FileRejected("CONFIG_INVALID", str(exc)) from exc
        except sqlite3.OperationalError as exc:  # e.g. the console holds a write lock (FR-625)
            raise FileRejected("DATABASE_BUSY", str(exc)) from exc
        self.config, self.reference = config, reference

    def import_reference_files(self) -> dict[str, int]:
        """Replace the reference tables with the CSVs in population.reference_dir. The caller reloads."""
        return reference_repo.import_csv(self.db, reference_repo.reference_dir(self.config, self.root))

    def reload_thresholds_file(self) -> int:
        """Re-read the thresholds file and make it the live config, dropping console edits (FR-617).

        The file is parsed and validated before the database is touched, so a bad file changes nothing.
        Returns the number of config_values rows written.
        """
        try:
            file_cfg = config_repo.read_file(self.config_path)
        except _config.ConfigError as exc:
            raise FileRejected("CONFIG_INVALID", str(exc)) from exc
        rows = config_repo.reseed(self.db, file_cfg)
        self.file_config = file_cfg
        self.reload()
        return rows

    def ensure_seeded(self, seed_csv: Path) -> int:
        """Load claim history into an empty store (CL-03). Eval-only columns are dropped. Returns lines added."""
        if self.store.count_lines():
            return 0
        rows = [{k: v for k, v in r.items() if k not in EVAL_ONLY_COLUMNS}
                for r in _parse_csv(Path(seed_csv).read_text(encoding="utf-8-sig"))]
        checked = validate(rows, self.reference, date.max, lambda _c, _n: None)
        added = self.store.seed_history(checked.valid)
        self.audit.append({"event": "SEEDED", "lines": added, "rejected": len(checked.rejected),
                           "config_version": self.config["version"]})
        return added


@dataclass
class RunOutput:
    run_id: str
    results: list[AgentResult]
    rejected_lines: list[Rejection] = field(default_factory=list)
    population_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "results": [r.to_dict() for r in self.results],
            "rejected_lines": [{"claim_id": r.claim_id, "line_no": r.line_no, "reason": r.reason}
                               for r in self.rejected_lines],
        }


@dataclass
class _Scorer:
    """Shared state for scoring claims against one population (steps 3 to 8)."""

    context: AgentContext
    as_of_date: date
    run_id: str
    population: list[ClaimLine]

    def __post_init__(self) -> None:
        cfg, ref = self.context.config, self.context.reference
        self.population_id = population_id(self.population)
        self.peers = PeerStats.build(self.population, ref, cfg)                    # step 4
        self.anomalies = score_anomaly(self.population, ref, cfg, self.peers)      # step 5
        self.env = RuleEnv(cfg, ref, self.population, self.peers)
        self.rules = enabled_rules(cfg)

    def score(self, claim: list[ClaimLine], rejected: list[Rejection]) -> AgentResult:
        cfg = self.context.config
        claim = sorted(claim, key=lambda ln: ln.line_no)
        hits: list[RuleHit] = []
        for rule in self.rules:                                                    # steps 3 and 4
            hit = rule.evaluate(claim, self.env)
            if hit is not None:
                hits.append(hit)
        hits = [_with_reason(h) for h in hits]                                     # step 8 (reasons)
        fired = [h.rule_id for h in hits]
        provider = claim[0].provider_id
        anomaly = self.anomalies.get(provider, AnomalyResult(0.0, False))
        risk, breakdown = score(fired, anomaly, cfg)                               # step 6
        decision, category = classify(risk, fired, cfg)                           # step 7
        flagged = {n for h in hits for n in h.line_nos}
        amount = round(sum(ln.billed_amount for ln in claim if ln.line_no in flagged), 2)
        return AgentResult(
            claim_id=claim[0].claim_id, risk_score=risk, decision=decision, likely_category=category,
            rules_fired=fired, rule_hits=hits, peer_comparison=self.peers.comparison(provider),
            anomaly=anomaly, score_breakdown=breakdown,
            summary=summary(hits, anomaly, breakdown, amount, decision),            # step 8
            amount_at_risk=amount, rule_versions={r.RULE_ID: r.VERSION for r in self.rules},
            config_version=cfg["version"], population_id=self.population_id, as_of_date=self.as_of_date,
            run_id=self.run_id, rejected_lines=sorted(rejected, key=lambda r: r.line_no),
        )


def _with_reason(hit: RuleHit) -> RuleHit:
    return replace(hit, reason=reason_for(hit))


def run(content: bytes, context: AgentContext, as_of_date: date | None = None) -> RunOutput:
    as_of = as_of_date or _today()
    if as_of > _today():
        raise ValueError("as_of_date is after today (UTC)")  # CL-02: else future lines enter the immutable store
    run_id = f"run-{uuid.uuid4().hex[:12]}"
    audit = context.audit
    try:
        context.reload()                                                           # live config + reference
        rows = parse_upload(content, context.config)                               # step 1
    except FileRejected as exc:
        audit.append({"event": "REJECTED_FILE", "run_id": run_id, "reason": exc.reason,
                      "config_version": context.config["version"], "as_of_date": as_of.isoformat()})
        raise

    try:
        return _store_and_score(rows, context, as_of, run_id)
    except sqlite3.OperationalError as exc:  # FR-625: the console holds a write lock past the busy timeout
        audit.append({"event": "REJECTED_FILE", "run_id": run_id, "reason": "DATABASE_BUSY", "detail": str(exc),
                      "config_version": context.config["version"], "as_of_date": as_of.isoformat()})
        raise FileRejected("DATABASE_BUSY", str(exc)) from exc


def _store_and_score(rows: list[dict[str, str]], context: AgentContext, as_of: date, run_id: str) -> RunOutput:
    """Steps 2 to 9: validate, store the new lines, score each claim and queue it."""
    store, audit = context.store, context.audit
    checked = validate(rows, context.reference, as_of, store.get_line)            # step 2
    new_lines = [ln for ln in checked.valid if (ln.claim_id, ln.line_no) not in checked.already_stored]
    store.insert_lines(new_lines, source=run_id)

    claim_ids = list(dict.fromkeys(ln.claim_id for ln in checked.valid))
    scored = set(claim_ids)
    rejected_by_claim: dict[str, list[Rejection]] = defaultdict(list)
    orphans: list[Rejection] = []
    for rej in checked.rejected:
        # A rejection without a usable line_no cannot sit in a result (schema line_no >= 1): report it per run.
        if rej.claim_id in scored and rej.line_no >= 1:
            rejected_by_claim[rej.claim_id].append(rej)
        else:
            orphans.append(rej)

    population = store.all_lines()
    pop_id = population_id(population)
    rule_versions = {r.RULE_ID: r.VERSION for r in enabled_rules(context.config)}
    for rej in checked.rejected:  # AC-009-1
        audit.append({"event": "REJECTED_LINE", "run_id": run_id, "claim_id": rej.claim_id,
                      "line_no": rej.line_no, "reason": rej.reason, "config_version": context.config["version"],
                      "as_of_date": as_of.isoformat(), "population_id": pop_id, "rule_versions": rule_versions})
    if not claim_ids:
        return RunOutput(run_id, [], orphans, pop_id)
    scorer = _Scorer(context, as_of, run_id, population)
    results = []
    for cid in claim_ids:
        result = scorer.score(store.claim_lines(cid), rejected_by_claim.get(cid, []))
        record(result, store, audit)                                               # step 9
        results.append(result)
    return RunOutput(run_id, results, orphans, scorer.population_id)


def score_claim(claim_id: str, context: AgentContext, as_of_date: date | None = None) -> AgentResult:
    """Score one stored claim without queueing it (no step 9)."""
    context.reload()
    claim = context.store.claim_lines(claim_id)
    if not claim:
        raise KeyError(claim_id)
    scorer = _Scorer(context, as_of_date or _today(), f"run-{uuid.uuid4().hex[:12]}", context.store.all_lines())
    return scorer.score(claim, [])
