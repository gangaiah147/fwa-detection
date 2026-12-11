"""HTTP API (spec 001 T070, T071: US-01, US-02, US-04, FR-011, AC-001-2, AC-009-3, AC-009-5, AC-011-1 to
AC-011-5, AC-NFR-007-1; contracts/openapi.yaml).

The app is built with create_app(context) on the synthetic tmp world, with a file-backed store under tmp.
Expected to FAIL until src/fwa_agent/api.py and the pipeline exist.
"""

from __future__ import annotations

import pytest
from fwa_test_support import banned_keys
from fwa_world import ABUSE_CLAIM, FRAUD_CLAIM, REJECT_CLAIM, WASTE_CLAIM, make_context

FLAGGED = {"HIGH_RISK_INVESTIGATE", "MEDIUM_RISK_REVIEW"}
INVESTIGATOR = "INV-TEST-01"


@pytest.fixture(scope="module")
def api(world):
    from fastapi.testclient import TestClient

    from fwa_agent.api import create_app

    context = make_context(world, world.root / "data" / "runtime" / "api.db", world.root / "logs" / "api_audit.jsonl")
    client = TestClient(create_app(context))
    return client, context


@pytest.fixture(scope="module")
def uploaded(api, world):
    client, _ = api
    resp = client.post("/upload", files={"file": ("../../etc/passwd.csv", world.upload, "text/csv")},
                       data={"as_of_date": world.as_of.isoformat()})
    return resp


def post_upload(client, world):
    return client.post("/upload", files={"file": ("claims.csv", world.upload, "text/csv")},
                       data={"as_of_date": world.as_of.isoformat()})


def test_health_ok(api):
    """NFR-005: GET /health returns 200."""
    client, _ = api
    assert client.get("/health").status_code == 200


def test_fr_001_upload_csv_ok(uploaded, agent_result_validator):
    """FR-001 / AC-001-1 / AC-NFR-007-1: multipart CSV upload (hostile file name) returns 200 with run_id,
    results and rejected_lines; every result matches the contract."""
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    assert body["run_id"]
    assert sorted(r["claim_id"] for r in body["results"]) == sorted([FRAUD_CLAIM, ABUSE_CLAIM, WASTE_CLAIM])
    assert [r["claim_id"] for r in body["rejected_lines"]] == [REJECT_CLAIM]
    for r in body["results"]:
        assert not list(agent_result_validator.iter_errors(r))


def test_ac_nfr_007_1_file_name_not_used_as_path(uploaded, world):
    """AC-NFR-007-1: the uploaded file name '../../etc/passwd.csv' is never used to create a file."""
    assert uploaded.status_code == 200
    for base in (world.root, world.root.parent):
        assert not list(base.rglob("passwd.csv"))


def test_ac_001_2_oversize_413(api, config, tmp_path):
    """AC-001-2: an upload over intake.max_file_mb returns 413 with reason FILE_TOO_LARGE."""
    from oversize import make_oversize_file

    client, _ = api
    content = make_oversize_file(tmp_path / "big.csv", config).read_bytes()
    resp = client.post("/upload", files={"file": ("big.csv", content, "text/csv")})
    assert resp.status_code == 413
    assert resp.json()["reason"] == "FILE_TOO_LARGE"


def test_ac_001_2_too_many_lines_400(api, config, tmp_path):
    """AC-001-2: an upload over intake.max_lines returns 400 with reason TOO_MANY_LINES."""
    from oversize import make_too_many_lines_file

    client, _ = api
    content = make_too_many_lines_file(tmp_path / "many.csv", config).read_bytes()
    resp = client.post("/upload", files={"file": ("many.csv", content, "text/csv")})
    assert resp.status_code == 400
    assert resp.json()["reason"] == "TOO_MANY_LINES"


def test_ac_001_2_junk_400(api):
    """AC-001-2: binary junk returns 400 with reason UNPARSEABLE, even when named .csv (content decides)."""
    client, _ = api
    resp = client.post("/upload", files={"file": ("claims.csv", bytes(range(256)) * 4, "text/csv")})
    assert resp.status_code == 400
    assert resp.json()["reason"] == "UNPARSEABLE"


def test_results_200(api, uploaded, agent_result_validator):
    """openapi /results/{claim_id}: 200 with the latest result for an uploaded claim."""
    client, _ = api
    resp = client.get(f"/results/{FRAUD_CLAIM}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["claim_id"] == FRAUD_CLAIM
    assert not list(agent_result_validator.iter_errors(body))


def test_results_404(api, uploaded):
    """openapi /results/{claim_id}: 404 with a reason for an unknown claim (and for the rejected claim)."""
    client, _ = api
    for cid in ("C-999999", REJECT_CLAIM):
        resp = client.get(f"/results/{cid}")
        assert resp.status_code == 404
        assert "reason" in resp.json()


def test_ac_009_3_queue_ordered(api, uploaded):
    """AC-009-3: GET /queue is ordered by risk_score desc, amount_at_risk desc, claim_id asc, all OPEN."""
    client, _ = api
    resp = client.get("/queue")
    assert resp.status_code == 200
    q = resp.json()
    flagged = {r["claim_id"] for r in uploaded.json()["results"] if r["decision"] in FLAGGED}
    assert flagged <= {e["claim_id"] for e in q}
    keys = [(-e["risk_score"], -e["amount_at_risk"], e["claim_id"]) for e in q]
    assert keys == sorted(keys)
    assert all(e["status"] == "OPEN" for e in q)


def test_ac_011_2_invalid_decision_422(api, uploaded):
    """AC-011-2: a decision value outside CONFIRMED/NOT_FRAUD/NEEDS_MORE_INFO is 422 and records nothing."""
    client, context = api
    before = len(context.audit.read_all())
    for bad in ("DENY", "APPROVED", "confirmed", ""):
        resp = client.post("/decisions", json={"claim_id": ABUSE_CLAIM, "investigator_id": INVESTIGATOR,
                                               "decision": bad})
        assert resp.status_code == 422, bad
        assert "reason" in resp.json()
    assert len(context.audit.read_all()) == before
    assert context.store.queue_entry(ABUSE_CLAIM)["status"] == "OPEN"


def test_ac_011_5_not_in_queue_404(api, uploaded):
    """AC-011-5: a decision for a claim with no queue entry is 404 with reason NOT_IN_QUEUE."""
    client, context = api
    before = len(context.audit.read_all())
    resp = client.post("/decisions", json={"claim_id": "C-999998", "investigator_id": INVESTIGATOR,
                                           "decision": "CONFIRMED"})
    assert resp.status_code == 404
    assert resp.json()["reason"] == "NOT_IN_QUEUE"
    assert len(context.audit.read_all()) == before


def test_ac_011_4_needs_more_info_stays_open(api, uploaded):
    """AC-011-1 / AC-011-4: NEEDS_MORE_INFO is 201, audit-logged with investigator and run_id, entry stays open."""
    client, context = api
    run_id = context.store.queue_entry(WASTE_CLAIM)["run_id"]
    resp = client.post("/decisions", json={"claim_id": WASTE_CLAIM, "investigator_id": INVESTIGATOR,
                                           "decision": "NEEDS_MORE_INFO", "note": "Synthetic note."})
    assert resp.status_code == 201
    assert context.store.queue_entry(WASTE_CLAIM)["status"] == "OPEN"
    entries = [e for e in context.audit.read_all() if e.get("claim_id") == WASTE_CLAIM
               and "NEEDS_MORE_INFO" in str(e)]
    assert len(entries) == 1
    e = entries[0]
    assert "ts" in e and INVESTIGATOR in str(e) and run_id in str(e) and "Synthetic note." in str(e)


def test_ac_011_4_confirmed_closes_then_ac_009_5_reopens(api, uploaded, world):
    """AC-011-4: CONFIRMED closes the entry. AC-009-5: rescoring the closed claim as HIGH/MEDIUM reopens it."""
    client, context = api
    resp = client.post("/decisions", json={"claim_id": FRAUD_CLAIM, "investigator_id": INVESTIGATOR,
                                           "decision": "CONFIRMED"})
    assert resp.status_code == 201
    assert context.store.queue_entry(FRAUD_CLAIM)["status"] == "CLOSED"
    closed = client.get("/queue", params={"status": "CLOSED"}).json()
    assert FRAUD_CLAIM in [e["claim_id"] for e in closed]
    assert FRAUD_CLAIM not in [e["claim_id"] for e in client.get("/queue").json()]

    again = post_upload(client, world)
    assert again.status_code == 200
    entry = context.store.queue_entry(FRAUD_CLAIM)
    assert entry["status"] == "OPEN"
    assert entry["run_id"] == again.json()["run_id"]


def test_ac_011_4_not_fraud_closes(api, uploaded):
    """AC-011-4: NOT_FRAUD closes the entry."""
    client, context = api
    resp = client.post("/decisions", json={"claim_id": ABUSE_CLAIM, "investigator_id": INVESTIGATOR,
                                           "decision": "NOT_FRAUD"})
    assert resp.status_code == 201
    assert context.store.queue_entry(ABUSE_CLAIM)["status"] == "CLOSED"


def test_ac_011_3_decisions_never_change_payment_status(api, uploaded):
    """AC-011-3 / AC-009-2: no response, result, queue entry or audit entry carries a payment-status field."""
    client, context = api
    resp = client.post("/decisions", json={"claim_id": WASTE_CLAIM, "investigator_id": INVESTIGATOR,
                                           "decision": "NEEDS_MORE_INFO"})
    assert resp.status_code == 201
    docs = [uploaded.json(), client.get("/queue").json(), client.get("/queue", params={"status": "CLOSED"}).json(),
            client.get(f"/results/{WASTE_CLAIM}").json(), context.audit.read_all()]
    if resp.content:
        docs.append(resp.json())
    for d in docs:
        assert banned_keys(d) == []


def test_ac_011_2_extra_field_rejected(api, uploaded):
    """openapi /decisions additionalProperties false: an extra field like payment_status is 422."""
    client, _ = api
    resp = client.post("/decisions", json={"claim_id": WASTE_CLAIM, "investigator_id": INVESTIGATOR,
                                           "decision": "NEEDS_MORE_INFO", "payment_status": "DENIED"})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------- review regressions

FUTURE_CLAIM = "C-900021"


@pytest.mark.parametrize(
    "content",
    [b"[" * 200000, ("claim_id,line_no," + "h" * (131072 + 1) + "\n").encode("utf-8")],
    ids=["deep-json", "csv-header-cell-over-field-limit"],
)
def test_ac_001_2_pathological_content_400_unparseable(api, content):
    """AC-001-2: deeply nested JSON and a CSV header cell over 131072 chars return 400 {"reason": "UNPARSEABLE"}
    (no 500 from RecursionError or csv.Error)."""
    client, _ = api
    resp = client.post("/upload", files={"file": ("claims.csv", content, "text/csv")})
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "UNPARSEABLE"


def test_cl_02_future_as_of_date_400(api, world):
    """CL-02 / AC-002-2: POST /upload with as_of_date later than today (UTC) returns 400 INVALID_REQUEST and
    stores nothing."""
    from datetime import UTC, datetime, timedelta

    from fwa_test_support import line_to_row, rows_to_csv_bytes

    client, context = api
    before = context.store.count_lines()
    content = rows_to_csv_bytes([{**line_to_row(world.upload_lines[0]), "claim_id": FUTURE_CLAIM}])
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    resp = client.post("/upload", files={"file": ("claims.csv", content, "text/csv")},
                       data={"as_of_date": tomorrow.isoformat()})
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "INVALID_REQUEST"
    assert context.store.count_lines() == before
    assert context.store.latest_result(FUTURE_CLAIM) is None
