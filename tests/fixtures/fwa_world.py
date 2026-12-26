"""Integration helpers: a small synthetic world under tmp (spec 001 T057, T070, T071).

Reference tables are written by generate.write_reference(GeneratorSettings small) into a tmp root, history
comes from generate.generate_claims, and three upload claims (FRAUD, ABUSE, WASTE) are built from that
reference with new synthetic claim IDs. No threshold is copied: every choice reads config or the reference.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from fwa_test_support import line_to_row, rows_to_csv_bytes, to_claim_line, with_reference_dir

from fwa_agent import generate as gen
from fwa_agent.models import ClaimLine

SMALL = gen.GeneratorSettings(providers_per_specialty=6, members=200, claims_per_provider=30,
                              planted_claims_per_scheme=3)
AS_OF = SMALL.end_date + timedelta(days=30)
FRAUD_CLAIM, ABUSE_CLAIM, WASTE_CLAIM, REJECT_CLAIM = "C-900001", "C-900002", "C-900003", "C-900099"
PEER_SCHEMES = {"R3_EM_UPCODING", "R7_MODIFIER_OVERUSE", "P1_EXCESS_UNITS"}


@dataclass
class World:
    root: Path
    config: dict
    history: list[ClaimLine]
    labels: list[dict]
    reference_rows: dict[str, list[dict]]
    upload_lines: list[ClaimLine]
    upload: bytes
    as_of: date


def _alive(member: dict, on: date) -> bool:
    return not member["date_of_death"] and date.fromisoformat(member["birth_date"]) < on - timedelta(days=365 * 20)


def build_world(root: Path, config: dict) -> World:
    ref_dir = root / "data" / "reference"
    gen.write_reference(ref_dir, SMALL)
    ref = gen.read_reference(ref_dir)
    rows, labels = gen.generate_claims(ref, config, SMALL)
    history = [to_claim_line(r) for r in rows]

    cfg = with_reference_dir(config, "data/reference")
    cfg = copy.deepcopy(cfg)
    cfg["population"]["seed_history"] = "data/generated/claims_history.csv"
    cfg["runtime"] = {"audit_log": "logs/audit.jsonl", "mcp_log": "logs/mcp_calls.jsonl",
                      "database": "data/runtime/fwa.db"}

    specialty = {p["provider_id"]: p["specialty"] for p in ref["providers"]}
    excluded = {e["provider_id"]: e for e in ref["exclusions"]}
    restricted = {r["cpt"] for r in ref["procedure_age_sex"]}
    paired = {c for r in ref["unbundling_pairs"] for c in (r["comprehensive_cpt"], r["component_cpt"])}
    flagged_providers = {history[i].provider_id for i, lb in enumerate(labels) if lb["fraud_label"]}
    busy = {(ln.member_id, ln.provider_id, ln.dos) for ln in history}
    members = [m for m in ref["members"] if _alive(m, AS_OF)]

    def free_member(provider: str, dos: date) -> str:
        return next(m["member_id"] for m in members if (m["member_id"], provider, dos) not in busy)

    # FRAUD: excluded provider (no reinstatement), DOS after the exclusion date.
    fraud_provider, exc = next((p, e) for p, e in excluded.items() if not e["reinstatement_date"])
    fraud_dos = date.fromisoformat(exc["exclusion_date"]) + timedelta(days=5)
    fraud_cpt = next(c for c in gen.SPECIALTY_CODES[specialty[fraud_provider]] if c not in restricted | paired)
    fraud = [ClaimLine(FRAUD_CLAIM, 1, free_member(fraud_provider, fraud_dos), fraud_provider, fraud_dos, fraud_cpt,
                       95.0)]

    # ABUSE: pair with modifier_allowed 0, untimed codes, by a clean provider not excluded.
    timed = set(gen.SPECIALTY_CODES[gen.TIMED_SPECIALTY])
    pair = next(r for r in ref["unbundling_pairs"] if r["modifier_allowed"] == "0"
                and not ({r["comprehensive_cpt"], r["component_cpt"]} & (timed | restricted)))
    abuse_provider = next(p for p, s in specialty.items() if s != gen.TIMED_SPECIALTY and p not in excluded
                          and p not in flagged_providers)
    abuse_dos = SMALL.start_date + timedelta(days=100)
    while any(ln.provider_id == abuse_provider and ln.dos == abuse_dos for ln in history):
        abuse_dos += timedelta(days=1)
    abuse_member = free_member(abuse_provider, abuse_dos)
    abuse = [
        ClaimLine(ABUSE_CLAIM, 1, abuse_member, abuse_provider, abuse_dos, pair["comprehensive_cpt"], 40.0),
        ClaimLine(ABUSE_CLAIM, 2, abuse_member, abuse_provider, abuse_dos, pair["component_cpt"], 20.0),
    ]

    # WASTE: exact copy of a clean history line from an unflagged provider, under a new claim_id.
    key_count: dict[tuple, int] = {}
    for ln in history:
        k = (ln.member_id, ln.provider_id, ln.dos, ln.cpt)
        key_count[k] = key_count.get(k, 0) + 1
    member_rows = {m["member_id"]: m for m in ref["members"]}
    original = next(
        ln for i, ln in enumerate(history)
        if not labels[i]["fraud_label"] and ln.provider_id not in flagged_providers
        and ln.provider_id not in excluded and specialty[ln.provider_id] != gen.TIMED_SPECIALTY
        and ln.cpt not in restricted | paired and ln.minutes == 0
        and key_count[(ln.member_id, ln.provider_id, ln.dos, ln.cpt)] == 1
        and _alive(member_rows[ln.member_id], AS_OF)
    )
    waste = [ClaimLine(WASTE_CLAIM, 1, original.member_id, original.provider_id, original.dos, original.cpt,
                       original.billed_amount, original.modifier, original.units, original.minutes)]

    upload_lines = fraud + abuse + waste
    upload_rows = [line_to_row(ln) for ln in upload_lines]
    # A claim whose only line is rejected (unknown member): no result, rejection reported (AC-002-5).
    upload_rows.append({**line_to_row(fraud[0]), "claim_id": REJECT_CLAIM, "member_id": "M-999999"})
    return World(root=root, config=cfg, history=history, labels=labels, reference_rows=ref,
                 upload_lines=upload_lines, upload=rows_to_csv_bytes(upload_rows), as_of=AS_OF)


def make_context(world: World, db_path: str | Path, audit_path: Path):
    """A static context (no reload) on the world's DB: reference rows are imported from the world's
    reference_dir into the store's Database, then read back with reference_repo.load (spec 006)."""
    from fwa_agent import reference_repo
    from fwa_agent.audit import AuditLog
    from fwa_agent.pipeline import AgentContext
    from fwa_agent.store import Store

    store = Store(db_path)
    store.init_schema()
    if not reference_repo.is_seeded(store.db):
        reference_repo.import_csv(store.db, reference_repo.reference_dir(world.config, world.root))
    store.seed_history(world.history)
    audit = AuditLog(audit_path)
    reference = reference_repo.load(store.db)
    return AgentContext(config=world.config, reference=reference, store=store, audit=audit)
