"""Claims store, audit log and population ID (spec 001 T050b: AC-002-7, AC-009-3 to AC-009-5, AC-010-3,
NFR-007, NFR-008).

Expected to FAIL until src/fwa_agent/store.py, audit.py and population.py exist.
"""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fwa_test_support import make_result, read_claim_lines

from fwa_agent.models import Category, ClaimLine, Decision

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
POP_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
INJECTION_ID = "C-000001'; DROP TABLE claim_lines;--"


def new_store():
    from fwa_agent.store import Store

    s = Store(":memory:")
    s.init_schema()
    return s


@pytest.fixture()
def lines() -> list[ClaimLine]:
    return read_claim_lines(FIXTURES / "claims_r2_hit.csv") + read_claim_lines(FIXTURES / "claims_r5_hit.csv")


# ---------------------------------------------------------------------------- store round trip


def test_ac_002_7_store_round_trip(lines):
    """AC-002-7: inserted lines read back equal, in ingestion order, with typed fields."""
    s = new_store()
    s.insert_lines(lines, source="test-upload")
    assert s.count_lines() == len(lines)
    assert s.all_lines() == lines
    for ln in lines:
        assert s.get_line(ln.claim_id, ln.line_no) == ln


def test_ac_002_7_get_missing_line_is_none(lines):
    """AC-002-7: looking up a claim line that is not stored returns None."""
    s = new_store()
    s.insert_lines(lines[:1], source="test-upload")
    assert s.get_line("C-999999", 1) is None
    assert s.get_line(lines[0].claim_id, lines[0].line_no + 100) is None


def test_ac_002_7_empty_store(lines):
    """AC-002-7 edge (empty input): a fresh store has no lines."""
    s = new_store()
    assert s.count_lines() == 0
    assert s.all_lines() == []


def test_ac_002_7_init_schema_idempotent(lines):
    """AC-002-7: init_schema can run again without losing stored lines."""
    s = new_store()
    s.insert_lines(lines, source="test-upload")
    s.init_schema()
    assert s.count_lines() == len(lines)


def test_ac_002_7_store_has_no_line_update_or_delete():
    """AC-002-7: claim lines are immutable; the store exposes no update or delete of lines."""
    from fwa_agent.store import Store

    names = {n.lower() for n in dir(Store)}
    for banned in ("update_line", "delete_line", "delete_lines", "update_lines", "remove_line"):
        assert banned not in names


def test_ac_002_7_file_store_persists(lines, tmp_path):
    """AC-002-7: a file-backed store keeps lines across instances."""
    from fwa_agent.store import Store

    path = tmp_path / "fwa.db"
    s1 = Store(path)
    s1.init_schema()
    s1.insert_lines(lines, source="test-upload")
    s2 = Store(path)
    s2.init_schema()
    assert s2.all_lines() == lines


# ---------------------------------------------------------------------------- seed_history


def test_cl_03_seed_history_when_empty(lines):
    """CL-03 / AC-010-3: seed_history loads history into an empty store and returns the count."""
    s = new_store()
    assert s.seed_history(lines) == len(lines)
    assert s.count_lines() == len(lines)


def test_cl_03_seed_history_only_when_empty(lines):
    """CL-03: seed_history does nothing when the store already has lines (returns 0)."""
    s = new_store()
    s.seed_history(lines[:2])
    assert s.seed_history(lines) == 0
    assert s.count_lines() == 2


# ---------------------------------------------------------------------------- NFR-007 SQL injection


def test_nfr_007_sql_metacharacters_stored_literally(lines):
    """AC-NFR-007-1 / NFR-007: a claim_id with SQL metacharacters is stored and read back literally."""
    s = new_store()
    evil = dataclasses.replace(lines[0], claim_id=INJECTION_ID)
    s.insert_lines([evil] + lines[1:], source="x'); DROP TABLE claim_lines;--")
    assert s.get_line(INJECTION_ID, evil.line_no) == evil
    assert s.count_lines() == len(lines)
    assert s.all_lines()[0].claim_id == INJECTION_ID


def test_nfr_007_injection_in_lookup_is_harmless(lines):
    """NFR-007: a lookup with SQL metacharacters finds nothing and leaves the table intact."""
    s = new_store()
    s.insert_lines(lines, source="test-upload")
    assert s.get_line("x' OR '1'='1", 1) is None
    assert s.latest_result("x' OR '1'='1") is None
    assert s.queue_entry("x' OR '1'='1") is None
    assert s.count_lines() == len(lines)


def test_nfr_007_injection_result_round_trip():
    """NFR-007: a result whose summary has SQL metacharacters is saved and read back literally."""
    s = new_store()
    res = make_result("C-000777", 50, Decision.MEDIUM_RISK_REVIEW, Category.ABUSE, 10.0).to_dict()
    res["summary"] = "R2: '); DELETE FROM queue; -- amount $10.00."
    s.save_result(res)
    assert s.latest_result("C-000777")["summary"] == res["summary"]


# ---------------------------------------------------------------------------- results


def test_ac_009_1_latest_result_returns_newest():
    """AC-009-1 / AC-009-4: latest_result returns the most recent saved result; none for unknown claims."""
    s = new_store()
    first = make_result("C-000010", 80, Decision.HIGH_RISK_INVESTIGATE, Category.FRAUD, 5.0, run_id="RUN-A")
    second = make_result("C-000010", 45, Decision.MEDIUM_RISK_REVIEW, Category.WASTE, 6.0, run_id="RUN-B")
    s.save_result(first.to_dict())
    s.save_result(second.to_dict())
    assert s.latest_result("C-000010") == second.to_dict()
    assert s.latest_result("C-000011") is None


# ---------------------------------------------------------------------------- queue


def queue_ids(s, **kw) -> list[str]:
    return [e["claim_id"] for e in s.queue(**kw)]


def test_ac_009_3_queue_order():
    """AC-009-3: queue ordered by risk_score desc, then amount_at_risk desc, then claim_id asc."""
    s = new_store()
    specs = [
        ("C-000001", 50, 999.0, Decision.MEDIUM_RISK_REVIEW),
        ("C-000003", 90, 100.0, Decision.HIGH_RISK_INVESTIGATE),
        ("C-000004", 90, 200.0, Decision.HIGH_RISK_INVESTIGATE),
        ("C-000002", 90, 200.0, Decision.HIGH_RISK_INVESTIGATE),
        ("C-000005", 100, 1.0, Decision.HIGH_RISK_INVESTIGATE),
    ]
    for cid, score, amount, decision in specs:
        s.upsert_queue(make_result(cid, score, decision, Category.FRAUD, amount).to_dict())
    assert queue_ids(s) == ["C-000005", "C-000002", "C-000004", "C-000003", "C-000001"]


def test_ac_009_3_queue_entry_fields():
    """AC-009-3: queue entries carry claim_id, run_id, risk_score, decision, likely_category, amount, status."""
    s = new_store()
    s.upsert_queue(make_result("C-000020", 75, Decision.HIGH_RISK_INVESTIGATE, Category.FRAUD, 12.5,
                               run_id="RUN-Q").to_dict())
    (entry,) = s.queue()
    assert entry["claim_id"] == "C-000020"
    assert entry["run_id"] == "RUN-Q"
    assert entry["risk_score"] == 75
    assert entry["decision"] == "HIGH_RISK_INVESTIGATE"
    assert entry["likely_category"] == "FRAUD"
    assert entry["amount_at_risk"] == pytest.approx(12.5)
    assert entry["status"] == "OPEN"
    assert s.queue_entry("C-000020")["status"] == "OPEN"


def test_ac_009_3_queue_limit_and_empty():
    """AC-009-3 edge: an empty queue is []; limit caps the number of entries returned."""
    s = new_store()
    assert s.queue() == []
    for i in range(5):
        s.upsert_queue(make_result(f"C-0001{i:02d}", 60 + i, Decision.MEDIUM_RISK_REVIEW, Category.WASTE,
                                   1.0).to_dict())
    assert len(s.queue(limit=3)) == 3
    assert queue_ids(s, limit=3) == queue_ids(s)[:3]
    assert s.queue(status="CLOSED") == []


def test_ac_009_4_rescore_updates_open_entry():
    """AC-009-4: rescoring a claim with an open entry updates it; there is never a second open entry."""
    s = new_store()
    s.upsert_queue(make_result("C-000030", 90, Decision.HIGH_RISK_INVESTIGATE, Category.FRAUD, 50.0,
                               run_id="RUN-1").to_dict())
    s.upsert_queue(make_result("C-000030", 55, Decision.MEDIUM_RISK_REVIEW, Category.ABUSE, 40.0,
                               run_id="RUN-2").to_dict())
    entries = [e for e in s.queue() if e["claim_id"] == "C-000030"]
    assert len(entries) == 1
    assert entries[0]["run_id"] == "RUN-2"
    assert entries[0]["risk_score"] == 55
    assert entries[0]["likely_category"] == "ABUSE"


def test_ac_009_4_rescore_low_keeps_entry_open():
    """AC-009-4: an open entry rescored LOW is updated to the LOW result and stays open."""
    s = new_store()
    s.upsert_queue(make_result("C-000031", 90, Decision.HIGH_RISK_INVESTIGATE, Category.FRAUD, 50.0,
                               run_id="RUN-1").to_dict())
    s.upsert_queue(make_result("C-000031", 0, Decision.LOW_RISK_CLEAN, Category.NONE, 0.0,
                               run_id="RUN-2").to_dict())
    entry = s.queue_entry("C-000031")
    assert entry["status"] == "OPEN"
    assert entry["decision"] == "LOW_RISK_CLEAN"
    assert entry["run_id"] == "RUN-2"
    assert len([e for e in s.queue() if e["claim_id"] == "C-000031"]) == 1


def test_ac_011_5_no_entry_for_unqueued_claim():
    """AC-011-5 support: queue_entry is None for a claim never queued."""
    s = new_store()
    assert s.queue_entry("C-000099") is None


# ---------------------------------------------------------------------------- audit log (NFR-008)


def audit_log(path):
    from fwa_agent.audit import AuditLog

    return AuditLog(path)


def test_nfr_008_audit_append_and_read(tmp_path):
    """NFR-008 / AC-009-1: append adds entries in order with a UTC ISO `ts`; read_all returns them."""
    log = audit_log(tmp_path / "audit.jsonl")
    log.append({"event": "RESULT", "claim_id": "C-000001", "run_id": "RUN-1"})
    log.append({"event": "REJECTED_LINE", "claim_id": "C-000002", "run_id": "RUN-1", "reason": "FUTURE_DOS"})
    entries = log.read_all()
    assert [e["claim_id"] for e in entries] == ["C-000001", "C-000002"]
    for e in entries:
        ts = datetime.fromisoformat(e["ts"].replace("Z", "+00:00"))
        assert ts.utcoffset() == timedelta(0)


def test_nfr_008_audit_has_no_update_or_delete():
    """NFR-008: AuditLog has no method to update, delete, clear or rewrite entries."""
    from fwa_agent.audit import AuditLog

    public = {n.lower() for n in dir(AuditLog) if not n.startswith("_")}
    banned = ("update", "delete", "remove", "clear", "truncate", "edit", "pop", "replace", "rewrite", "set")
    offenders = [n for n in public if any(n.startswith(b) or n == b for b in banned)]
    assert offenders == []


def test_nfr_008_audit_append_only_across_instances(tmp_path):
    """NFR-008: a new AuditLog on the same path keeps earlier entries and appends after them."""
    path = tmp_path / "audit.jsonl"
    audit_log(path).append({"event": "RESULT", "claim_id": "C-000001"})
    size_before = path.stat().st_size
    first_bytes = path.read_bytes()
    audit_log(path).append({"event": "RESULT", "claim_id": "C-000002"})
    assert path.stat().st_size > size_before
    assert path.read_bytes().startswith(first_bytes)
    assert [e["claim_id"] for e in audit_log(path).read_all()] == ["C-000001", "C-000002"]


def test_nfr_008_audit_does_not_mutate_caller_event(tmp_path):
    """NFR-008: appending does not change the caller's dict after the fact (entries are copies)."""
    log = audit_log(tmp_path / "audit.jsonl")
    event = {"event": "RESULT", "claim_id": "C-000001"}
    log.append(event)
    event["claim_id"] = "C-999999"
    assert log.read_all()[0]["claim_id"] == "C-000001"


def test_nfr_008_audit_empty(tmp_path):
    """NFR-008 edge (empty input): a new audit log reads back as []."""
    assert audit_log(tmp_path / "audit.jsonl").read_all() == []


def test_nfr_007_audit_stores_metacharacters_literally(tmp_path):
    """NFR-007: audit values with quotes, newlines and SQL text are stored and read back literally."""
    log = audit_log(tmp_path / "audit.jsonl")
    note = "line1\nline2 \"quoted\" '; DROP TABLE audit;--"
    log.append({"event": "DECISION", "claim_id": INJECTION_ID, "note": note})
    (entry,) = log.read_all()
    assert entry["note"] == note and entry["claim_id"] == INJECTION_ID


# ---------------------------------------------------------------------------- population_id (AC-010-3)


def population_id(ls):
    from fwa_agent.population import population_id as fn

    return fn(ls)


def test_ac_010_3_population_id_format(lines):
    """AC-010-3: population_id is 'sha256:' plus 64 lowercase hex characters."""
    assert POP_ID.match(population_id(lines))


def test_ac_010_3_population_id_order_independent(lines):
    """AC-010-3: the same set of lines in any order gives the same population_id."""
    assert population_id(lines) == population_id(list(reversed(lines)))
    assert population_id(lines) == population_id(sorted(lines, key=lambda x: (x.billed_amount, x.claim_id)))


def test_ac_010_3_population_id_accepts_iterables(lines):
    """AC-010-3: population_id takes any iterable of ClaimLine (e.g. a generator)."""
    assert population_id(ln for ln in lines) == population_id(lines)


def test_ac_010_3_population_id_changes_when_line_added(lines):
    """AC-010-3: adding a line changes population_id."""
    extra = dataclasses.replace(lines[0], claim_id="C-199999")
    assert population_id(lines + [extra]) != population_id(lines)


def test_ac_010_3_population_id_changes_when_line_removed(lines):
    """AC-010-3: removing a line changes population_id."""
    assert population_id(lines[1:]) != population_id(lines)


@pytest.mark.parametrize("field, value", [
    ("billed_amount", 0.01), ("modifier", "59"), ("units", 7), ("minutes", 15), ("cpt", "99215"),
    ("member_id", "M-900002"), ("provider_id", "P-2002"), ("line_no", 9),
])
def test_ac_010_3_population_id_changes_when_any_field_changes(lines, field, value):
    """AC-010-3: changing any single field of one line changes population_id."""
    changed = [dataclasses.replace(lines[0], **{field: value})] + lines[1:]
    assert population_id(changed) != population_id(lines)


def test_ac_010_3_population_id_changes_when_dos_changes(lines):
    """AC-010-3: changing one line's DOS by a day changes population_id."""
    changed = [dataclasses.replace(lines[0], dos=lines[0].dos + timedelta(days=1))] + lines[1:]
    assert population_id(changed) != population_id(lines)


def test_ac_010_3_population_id_empty_is_valid():
    """AC-010-3 edge (empty input): an empty population still gets a well-formed, stable id."""
    assert POP_ID.match(population_id([]))
    assert population_id([]) == population_id([])


def test_ac_010_3_population_id_stable_across_calls(lines):
    """AC-010-3: population_id is deterministic (no salt, time or randomness)."""
    assert population_id(lines) == population_id(list(lines))
    assert json.dumps(population_id(lines))  # plain string
