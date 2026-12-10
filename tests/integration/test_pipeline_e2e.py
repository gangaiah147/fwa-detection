"""End-to-end pipeline run (spec 001 T057: US-01, AC-001-1, AC-002-5, AC-002-7, AC-009-1, AC-009-2, AC-009-4,
AC-010-1 to AC-010-3, AC-CAT-1, AC-NFR-007-1, NFR-007).

A synthetic world (generated reference + history in tmp, Store(":memory:"), AuditLog in tmp) receives one
upload with a FRAUD, an ABUSE and a WASTE claim plus a fully rejected claim, then the identical file again.
Expected to FAIL until pipeline.run and every step module exist.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fwa_test_support import banned_keys
from fwa_world import ABUSE_CLAIM, FRAUD_CLAIM, REJECT_CLAIM, WASTE_CLAIM, make_context

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv", "venv", "node_modules"}
FLAGGED = {"HIGH_RISK_INVESTIGATE", "MEDIUM_RISK_REVIEW"}


def snapshot(root: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info")]
        for f in filenames:
            if f == ".coverage" or f.startswith(".coverage."):
                continue
            p = Path(dirpath) / f
            out[str(p)] = p.stat().st_mtime
    return out


@pytest.fixture(scope="module")
def runs(world):
    """Run the upload twice on one context; return (context, first RunOutput, second RunOutput, repo diff)."""
    from fwa_agent.pipeline import run

    before = snapshot(ROOT)
    context = make_context(world, ":memory:", world.root / "logs" / "audit.jsonl")
    lines_before = context.store.count_lines()
    first = run(world.upload, context, as_of_date=world.as_of)
    lines_after_first = context.store.count_lines()
    second = run(world.upload, context, as_of_date=world.as_of)
    after = snapshot(ROOT)
    changed = sorted(p for p in after if before.get(p) != after[p])
    return {
        "context": context, "first": first, "second": second, "changed": changed,
        "lines_before": lines_before, "lines_after_first": lines_after_first,
        "lines_after_second": context.store.count_lines(),
    }


def by_claim(out) -> dict:
    return {r.claim_id: r for r in out.results}


# ---------------------------------------------------------------------------- the three cases


def test_ac_cat_1_fraud_case_excluded_provider(runs, config):
    """AC-R5-1 / AC-CAT-1 / AC-007-1: excluded provider after exclusion date -> R5, FRAUD, HIGH."""
    r = by_claim(runs["first"])[FRAUD_CLAIM]
    assert "R5_EXCLUDED_PROVIDER" in r.rules_fired
    assert r.likely_category.value == "FRAUD"
    assert config["risk_score"]["rule_weights"]["R5_EXCLUDED_PROVIDER"] >= config["bands"]["high"], "precondition"
    assert r.decision.value == "HIGH_RISK_INVESTIGATE"
    assert r.risk_score >= config["bands"]["high"]


def test_ac_cat_1_abuse_case_unbundling(runs, config):
    """AC-R2-1 / AC-CAT-1 / AC-007-4: unbundled pair same member/provider/DOS -> R2, ABUSE, MEDIUM or HIGH."""
    r = by_claim(runs["first"])[ABUSE_CLAIM]
    assert "R2_UNBUNDLING" in r.rules_fired
    assert r.likely_category.value == "ABUSE"
    assert r.decision.value in FLAGGED
    hit = next(h for h in r.rule_hits if h.rule_id == "R2_UNBUNDLING")
    assert list(hit.line_nos) == [2]


def test_ac_cat_1_waste_case_exact_duplicate(runs, config):
    """AC-R1-1 / AC-R1-5 / AC-CAT-1: exact copy of a stored history line -> R1 exact, WASTE, MEDIUM or HIGH."""
    r = by_claim(runs["first"])[WASTE_CLAIM]
    assert "R1_DUPLICATE_EXACT" in r.rules_fired
    assert "R1_DUPLICATE_ALTERED" not in r.rules_fired
    assert r.likely_category.value == "WASTE"
    assert r.decision.value in FLAGGED


# ---------------------------------------------------------------------------- results and contract


def test_ac_001_1_one_result_per_claim_with_valid_line(runs):
    """AC-001-1: exactly one result per distinct claim with a valid line; none for the fully rejected claim."""
    ids = [r.claim_id for r in runs["first"].results]
    assert sorted(ids) == sorted([FRAUD_CLAIM, ABUSE_CLAIM, WASTE_CLAIM])


def test_ac_002_5_rejected_claim_reported(runs):
    """AC-002-5: the fully rejected claim appears in run-level rejected_lines with its reason."""
    rej = [r for r in runs["first"].rejected_lines if r.claim_id == REJECT_CLAIM]
    assert [r.reason for r in rej] == ["UNKNOWN_REFERENCE:member_id"]


def test_section_6_results_validate_against_schema(runs, agent_result_validator):
    """Spec section 6: every result validates against contracts/agent-result.schema.json."""
    for out in (runs["first"], runs["second"]):
        for r in out.results:
            errors = list(agent_result_validator.iter_errors(r.to_dict()))
            assert not errors, f"{r.claim_id}: {[e.message for e in errors]}"


def test_ac_010_1_versions_recorded(runs, config):
    """AC-010-1 / AC-003-4: every result records config version and a version for every enabled rule."""
    enabled = {rid for rid, rc in config["rules"].items() if rc.get("enabled")}
    for r in runs["first"].results:
        assert r.config_version == config["version"]
        assert set(r.rule_versions) == enabled


def test_cl_02_as_of_date_recorded(runs, world):
    """CL-02 / AC-009-1: every result records the run's as_of_date and run_id."""
    for r in runs["first"].results:
        assert r.as_of_date == world.as_of
        assert r.run_id == runs["first"].run_id


def test_ac_003_1_rules_fired_have_hits_and_summary(runs):
    """AC-003-1 / AC-003-2: each fired rule has one hit whose reason appears in the summary."""
    for r in runs["first"].results:
        assert [h.rule_id for h in r.rule_hits] == list(r.rules_fired) or \
            sorted(h.rule_id for h in r.rule_hits) == sorted(r.rules_fired)
        assert len(set(r.rules_fired)) == len(r.rules_fired)
        for h in r.rule_hits:
            assert h.reason and h.reason in r.summary


def test_section_6_amount_at_risk_is_union_of_hit_lines(runs, world):
    """Spec section 6: amount_at_risk sums billed_amount over distinct lines with a hit."""
    amounts = {(ln.claim_id, ln.line_no): ln.billed_amount for ln in world.upload_lines}
    for r in runs["first"].results:
        lines = {n for h in r.rule_hits for n in h.line_nos}
        assert r.amount_at_risk == pytest.approx(sum(amounts[(r.claim_id, n)] for n in lines))


def test_ac_009_2_no_payment_status_anywhere(runs):
    """AC-009-2 / Article I: no result or queue entry has a payment, deny, hold, approve or adjust field."""
    for r in runs["first"].results:
        assert banned_keys(r.to_dict()) == []
    assert banned_keys(runs["context"].store.queue(limit=500)) == []


# ---------------------------------------------------------------------------- queue and audit


def test_ac_009_1_audit_result_entry_per_result(runs, config):
    """AC-009-1: every result has an audit entry with ts, run_id, claim_id, RESULT, config_version, population_id."""
    entries = runs["context"].audit.read_all()
    for out in (runs["first"], runs["second"]):
        for r in out.results:
            mine = [e for e in entries if e.get("claim_id") == r.claim_id and e.get("run_id") == out.run_id
                    and "RESULT" in {str(v) for v in e.values()}]
            assert len(mine) == 1, r.claim_id
            e = mine[0]
            assert "ts" in e
            text = str(e)
            assert config["version"] in text and r.population_id in text and r.as_of_date.isoformat() in text


def test_ac_002_5_audit_entry_for_rejected_line(runs):
    """AC-002-5 / AC-009-1: a rejected line has its own audit entry with the rejection reason."""
    entries = runs["context"].audit.read_all()
    assert any(e.get("claim_id") == REJECT_CLAIM and "UNKNOWN_REFERENCE:member_id" in str(e) for e in entries)


def test_fr_009_high_and_medium_queued(runs):
    """FR-009: HIGH and MEDIUM results are in the open queue, once each, ordered per AC-009-3."""
    queue = runs["context"].store.queue(limit=500)
    ids = [e["claim_id"] for e in queue]
    for r in runs["first"].results:
        if r.decision.value in FLAGGED:
            assert ids.count(r.claim_id) == 1
    keys = [(-e["risk_score"], -e["amount_at_risk"], e["claim_id"]) for e in queue]
    assert keys == sorted(keys)


def test_ac_009_4_rerun_keeps_one_open_entry(runs):
    """AC-009-4: after the rerun each claim still has exactly one open queue entry, pointing at the new run."""
    store = runs["context"].store
    for r in runs["second"].results:
        if r.decision.value in FLAGGED:
            entry = store.queue_entry(r.claim_id)
            assert entry["status"] == "OPEN"
            assert entry["run_id"] == runs["second"].run_id
            assert [e["claim_id"] for e in store.queue(limit=500)].count(r.claim_id) == 1


def test_ac_009_1_latest_result_saved(runs):
    """AC-009-1: the store's latest result for each claim is the rerun's result."""
    for r in runs["second"].results:
        assert runs["context"].store.latest_result(r.claim_id) == r.to_dict()


# ---------------------------------------------------------------------------- reproducibility


def test_ac_010_2_rerun_same_outputs(runs):
    """AC-010-2: the identical file rerun gives the same scores, decisions, categories, hits and summaries."""
    a, b = by_claim(runs["first"]), by_claim(runs["second"])
    assert set(a) == set(b)
    for cid in a:
        x, y = a[cid].to_dict(), b[cid].to_dict()
        for k in ("risk_score", "decision", "likely_category", "rules_fired", "rule_hits", "summary",
                  "amount_at_risk", "score_breakdown", "anomaly", "peer_comparison"):
            assert x[k] == y[k], (cid, k)


def test_ac_002_7_identical_resubmission_not_stored_again(runs, world):
    """AC-002-7: the first run stores the batch's valid lines; the identical rerun stores nothing new."""
    assert runs["lines_after_first"] == runs["lines_before"] + len(world.upload_lines)
    assert runs["lines_after_second"] == runs["lines_after_first"]


def test_ac_010_3_population_id_unchanged_on_rerun(runs):
    """AC-010-3: the rerun's population is the same set of lines, so population_id is unchanged."""
    assert runs["first"].population_id == runs["second"].population_id
    for r in runs["first"].results + runs["second"].results:
        assert r.population_id == runs["first"].population_id


def test_ac_010_3_population_id_matches_store(runs):
    """AC-010-3 / CL-03: population_id identifies store + batch (now all in the store)."""
    from fwa_agent.population import population_id

    assert runs["first"].population_id == population_id(runs["context"].store.all_lines())


def test_ac_010_3_population_id_differs_from_history_only(runs, world):
    """AC-010-3: adding the batch changed the population, so the id differs from history alone."""
    from fwa_agent.population import population_id

    assert runs["first"].population_id != population_id(world.history)


def test_run_output_to_dict_shape(runs):
    """openapi /upload 200: RunOutput.to_dict() has run_id, results and rejected_lines with claim_id."""
    d = runs["first"].to_dict()
    assert set(d) >= {"run_id", "results", "rejected_lines"}
    assert all({"claim_id", "line_no", "reason"} <= set(r) for r in d["rejected_lines"])


# ---------------------------------------------------------------------------- NFR-007


def test_nfr_007_no_file_written_in_repo(runs):
    """NFR-007 / AC-NFR-007-1: the runs created or changed no file in the repository (only under tmp)."""
    assert runs["changed"] == []


def test_ac_001_2_rejected_file_audited_and_nothing_scored(world, config):
    """AC-001-2: an unparseable upload raises FileRejected, scores nothing and writes one REJECTED_FILE entry."""
    from fwa_agent.intake import FileRejected
    from fwa_agent.pipeline import run

    context = make_context(world, ":memory:", world.root / "logs" / "audit_rejected.jsonl")
    before = context.store.count_lines()
    with pytest.raises(FileRejected) as exc:
        run(bytes(range(256)) * 4, context, as_of_date=world.as_of)
    assert exc.value.reason == "UNPARSEABLE"
    entries = context.audit.read_all()
    assert len(entries) == 1 and "REJECTED_FILE" in str(entries[0])
    assert context.store.count_lines() == before
    assert context.store.queue() == []


# ---------------------------------------------------------------------------- review regressions

BAD_LINE_NO_CLAIM = "C-900010"
FUTURE_CLAIM = "C-900020"
SHA256_ID = r"^sha256:[0-9a-f]{64}$"


def bad_line_no_upload(world) -> bytes:
    """One valid line plus three copies whose line_no is "x", "0" and "-2" (all synthetic)."""
    from fwa_test_support import line_to_row, rows_to_csv_bytes

    base = {**line_to_row(world.upload_lines[0]), "claim_id": BAD_LINE_NO_CLAIM, "line_no": "1"}
    rows = [base] + [{**base, "line_no": bad} for bad in ("x", "0", "-2")]
    return rows_to_csv_bytes(rows)


@pytest.fixture(scope="module")
def bad_line_no_run(world):
    from fwa_agent.pipeline import run

    context = make_context(world, ":memory:", world.root / "logs" / "audit_bad_line_no.jsonl")
    return context, run(bad_line_no_upload(world), context, as_of_date=world.as_of)


def test_ac_002_1_unusable_line_no_result_validates(bad_line_no_run, agent_result_validator):
    """AC-002-1 / AC-002-5 / agent-result.schema.json: a claim with one valid line and lines whose line_no is
    "x", "0" or "-2" still yields one result that validates (rejected_lines[].line_no minimum 1)."""
    _, out = bad_line_no_run
    results = [r for r in out.results if r.claim_id == BAD_LINE_NO_CLAIM]
    assert len(results) == 1
    errors = [e.message for e in agent_result_validator.iter_errors(results[0].to_dict())]
    assert errors == []


def test_ac_002_1_unusable_line_no_not_attached_to_result(bad_line_no_run):
    """AC-002-1: rejections without a usable line_no (int >= 1) are not attached to the claim's result."""
    _, out = bad_line_no_run
    result = next(r for r in out.results if r.claim_id == BAD_LINE_NO_CLAIM)
    assert all(isinstance(r.line_no, int) and r.line_no >= 1 for r in result.rejected_lines)
    assert result.rejected_lines == []


def test_ac_002_1_unusable_line_no_reported_at_run_level(bad_line_no_run):
    """AC-002-1 / AC-002-5: the three unusable-line_no rejections go to RunOutput.rejected_lines with their
    claim_id and reason INVALID_VALUE:line_no (line_no 0 is acceptable there)."""
    _, out = bad_line_no_run
    mine = [r for r in out.rejected_lines if r.claim_id == BAD_LINE_NO_CLAIM]
    assert len(mine) == 3
    assert {r.reason for r in mine} == {"INVALID_VALUE:line_no"}
    body = [r for r in out.to_dict()["rejected_lines"] if r["claim_id"] == BAD_LINE_NO_CLAIM]
    assert len(body) == 3


def test_ac_009_1_rejected_line_audit_entry_fields(runs, world):
    """AC-009-1: each REJECTED_LINE audit entry carries run_id, claim_id, line_no, reason, config_version,
    as_of_date, population_id (sha256 format) and rule_versions (every enabled rule to its version)."""
    import re

    from fwa_agent.rules import enabled_rules

    expected_versions = {r.RULE_ID: r.VERSION for r in enabled_rules(world.config)}
    run_ids = {runs["first"].run_id, runs["second"].run_id}
    entries = [e for e in runs["context"].audit.read_all() if e.get("event") == "REJECTED_LINE"]
    assert entries, "precondition: the upload has a rejected line"
    for e in entries:
        assert e.get("run_id") in run_ids
        assert e.get("claim_id") == REJECT_CLAIM
        assert isinstance(e.get("line_no"), int)
        assert e.get("reason")
        assert e.get("config_version") == world.config["version"], e
        assert e.get("as_of_date") == world.as_of.isoformat(), e
        assert re.fullmatch(SHA256_ID, str(e.get("population_id", ""))), e
        assert e.get("rule_versions") == expected_versions, e


def test_cl_02_future_as_of_date_raises(world):
    """CL-02 / AC-002-2: pipeline.run with an as_of_date later than today (UTC) raises ValueError and stores
    nothing."""
    from datetime import UTC, datetime, timedelta

    from fwa_test_support import line_to_row, rows_to_csv_bytes

    from fwa_agent.pipeline import run

    context = make_context(world, ":memory:", world.root / "logs" / "audit_future.jsonl")
    before = context.store.count_lines()
    content = rows_to_csv_bytes([{**line_to_row(world.upload_lines[0]), "claim_id": FUTURE_CLAIM}])
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    with pytest.raises(ValueError):
        run(content, context, as_of_date=tomorrow)
    assert context.store.count_lines() == before
    assert context.store.latest_result(FUTURE_CLAIM) is None
