"""Step 2 validate (spec 001 T050: FR-002, AC-002-1 to AC-002-7).

Driven by tests/fixtures/invalid_lines.csv and invalid_lines.expected.json (as_of_date read from the json).
Expected to FAIL until src/fwa_agent/validate.py and reference.py exist.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from fwa_test_support import read_rows, to_claim_line

from fwa_agent.models import ClaimLine, Rejection

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
EXPECTED = json.loads((FIXTURES / "invalid_lines.expected.json").read_text(encoding="utf-8"))
AS_OF = date.fromisoformat(EXPECTED["as_of_date"])


def no_store(claim_id: str, line_no: int) -> ClaimLine | None:
    return None


def validate(rows, reference, as_of=AS_OF, stored=no_store):
    from fwa_agent.validate import validate as fn

    return fn(rows, reference, as_of, stored)


@pytest.fixture(scope="module")
def invalid_rows() -> list[dict[str, str]]:
    return read_rows(FIXTURES / "invalid_lines.csv")


@pytest.fixture(scope="module")
def result(invalid_rows, fixture_reference):
    return validate(invalid_rows, fixture_reference)


def key(claim_id: str, line_no: int) -> str:
    return f"{claim_id}:{line_no}"


def rejection_map(res) -> dict[str, str]:
    return {key(r.claim_id, r.line_no): r.reason for r in res.rejected}


# ---------------------------------------------------------------------------- fixture-driven


@pytest.mark.parametrize("line_key, reason", sorted(EXPECTED["rejections"].items()))
def test_ac_002_fixture_rejection_reason(result, line_key, reason):
    """AC-002-1 to AC-002-6: every expected rejection in invalid_lines.expected.json has its exact reason."""
    got = rejection_map(result)
    assert got.get(line_key) == reason


def test_ac_002_fixture_valid_lines(result):
    """AC-002-1 to AC-002-6: exactly the expected lines are valid (the batch continues past bad lines)."""
    got = sorted(key(v.claim_id, v.line_no) for v in result.valid)
    assert got == sorted(EXPECTED["valid"])


def test_ac_002_fixture_every_line_accounted_for(result, invalid_rows):
    """AC-002-1: every input line is either valid or rejected, never both and never dropped."""
    assert len(result.valid) + len(result.rejected) == len(invalid_rows)


def test_ac_002_fixture_rejection_types(result):
    """AC-002-1: rejections are Rejection objects with claim_id, line_no and reason."""
    assert result.rejected
    for r in result.rejected:
        assert isinstance(r, Rejection)
        assert isinstance(r.line_no, int)


def test_ac_002_5_claims_without_result(result, invalid_rows):
    """AC-002-5: claims whose every line is rejected have no valid line (so no result)."""
    all_claims = {r["claim_id"] for r in invalid_rows}
    valid_claims = {v.claim_id for v in result.valid}
    assert sorted(all_claims - valid_claims) == sorted(EXPECTED["claims_without_result"])


def test_ac_002_valid_lines_are_typed(result):
    """FR-002: valid lines are ClaimLine objects with parsed types."""
    for v in result.valid:
        assert isinstance(v, ClaimLine)
        assert isinstance(v.dos, date)
        assert isinstance(v.billed_amount, float)
        assert isinstance(v.units, int) and isinstance(v.minutes, int) and isinstance(v.line_no, int)


def test_ac_002_4_first_occurrence_kept(result, invalid_rows):
    """AC-002-4: of two lines with the same key, the first is valid (with its own values), the second rejected."""
    dup_keys = [k for k, r in EXPECTED["rejections"].items() if r == "DUPLICATE_LINE_KEY"]
    assert dup_keys
    for k in dup_keys:
        cid, ln = k.split(":")
        first = next(r for r in invalid_rows if r["claim_id"] == cid and r["line_no"] == ln)
        kept = [v for v in result.valid if v.claim_id == cid and v.line_no == int(ln)]
        assert len(kept) == 1
        assert kept[0].cpt == first["cpt"]
        assert kept[0].billed_amount == float(first["billed_amount"])


def test_ac_002_2_dos_on_as_of_date_is_valid(fixture_reference):
    """AC-002-2 boundary: a DOS exactly on as_of_date is valid; one day later is FUTURE_DOS."""
    rows = read_rows(FIXTURES / "claims_r6_near_miss.csv")[:1]
    on_day = [{**rows[0], "claim_id": "C-195001", "dos": AS_OF.isoformat()}]
    after = [{**rows[0], "claim_id": "C-195002", "dos": (AS_OF + timedelta(days=1)).isoformat()}]
    assert [v.claim_id for v in validate(on_day, fixture_reference).valid] == ["C-195001"]
    res = validate(after, fixture_reference)
    assert [r.reason for r in res.rejected] == ["FUTURE_DOS"]


def test_ac_002_2_as_of_date_is_the_reference(fixture_reference):
    """AC-002-2: FUTURE_DOS is judged against the run's as_of_date, not today's date."""
    row = {**read_rows(FIXTURES / "claims_r5_hit.csv")[0], "claim_id": "C-195003"}
    dos = date.fromisoformat(row["dos"])
    assert validate([row], fixture_reference, as_of=dos).valid
    res = validate([row], fixture_reference, as_of=dos - timedelta(days=1))
    assert [r.reason for r in res.rejected] == ["FUTURE_DOS"]


# ---------------------------------------------------------------------------- INVALID_VALUE cases


@pytest.mark.parametrize(
    "field, value",
    [
        ("line_no", "0"),
        ("line_no", "x"),
        ("dos", "2025-13-01"),
        ("dos", "07/01/2025"),
        ("billed_amount", "abc"),
        ("billed_amount", "-0.01"),
        ("units", "0"),
        ("units", "1.5"),
        ("minutes", "-1"),
        ("claim_id", "C-12"),
        ("member_id", "X-900001"),
        ("provider_id", "P-1"),
        ("cpt", "9921"),
        ("modifier", "2"),
    ],
)
def test_ac_002_2_invalid_value(fixture_reference, field, value):
    """AC-002-2: an unparseable or out-of-range value is rejected with INVALID_VALUE:<field>."""
    row = {**read_rows(FIXTURES / "claims_r6_near_miss.csv")[0], "claim_id": "C-196001", field: value}
    res = validate([row], fixture_reference)
    assert not res.valid
    assert [r.reason for r in res.rejected] == [f"INVALID_VALUE:{field}"]


def test_ac_002_2_zero_billed_amount_is_valid(fixture_reference):
    """AC-002-2 boundary: billed_amount 0 is valid (only negative is rejected)."""
    row = {**read_rows(FIXTURES / "claims_r6_near_miss.csv")[0], "claim_id": "C-196002", "billed_amount": "0.00"}
    assert len(validate([row], fixture_reference).valid) == 1


def test_ac_002_1_optional_fields_may_be_blank(fixture_reference):
    """AC-002-1: blank modifier, units and minutes are not required fields; the line is valid."""
    row = {**read_rows(FIXTURES / "claims_r6_near_miss.csv")[0], "claim_id": "C-196003",
           "modifier": "", "units": "", "minutes": ""}
    res = validate([row], fixture_reference)
    assert len(res.valid) == 1 and not res.rejected
    assert res.valid[0].minutes == 0


def test_ac_002_1_first_missing_field_reported(fixture_reference):
    """AC-002-1: with several required fields missing, the first in CLAIM_LINE_REQUIRED order is reported."""
    from fwa_agent.schemas import CLAIM_LINE_REQUIRED

    base = {**read_rows(FIXTURES / "claims_r6_near_miss.csv")[0], "claim_id": "C-196004"}
    blank = CLAIM_LINE_REQUIRED[-3:]
    row = {**base, **{f: "" for f in blank}}
    res = validate([row], fixture_reference)
    assert [r.reason for r in res.rejected] == [f"MISSING_FIELD:{blank[0]}"]


def test_fr_002_empty_input(fixture_reference):
    """FR-002 edge (empty input): no rows gives no valid lines, no rejections, nothing already stored."""
    res = validate([], fixture_reference)
    assert res.valid == [] and res.rejected == [] and not res.already_stored


def test_fr_002_same_day_multiple_lines_all_valid(fixture_reference):
    """FR-002 edge: several lines of one claim on the same day with distinct line_no are all valid."""
    rows = read_rows(FIXTURES / "claims_r2_hit.csv")
    same_claim = [r for r in rows if r["claim_id"] == rows[0]["claim_id"]]
    assert len(same_claim) >= 2 and len({r["dos"] for r in same_claim}) == 1
    res = validate(same_claim, fixture_reference)
    assert len(res.valid) == len(same_claim) and not res.rejected


# ---------------------------------------------------------------------------- AC-002-7 resubmission


def test_ac_002_7_identical_resubmission_is_valid_and_already_stored(fixture_reference):
    """AC-002-7: a line already stored with identical values is valid and listed in already_stored."""
    rows = read_rows(FIXTURES / "claims_r5_hit.csv")
    stored = {(ln.claim_id, ln.line_no): ln for ln in map(to_claim_line, rows)}
    res = validate(rows, fixture_reference, stored=lambda c, n: stored.get((c, n)))
    assert not res.rejected
    assert {(v.claim_id, v.line_no) for v in res.valid} == set(stored)
    assert set(res.already_stored) == set(stored)


def test_ac_002_7_conflicting_resubmission_rejected(fixture_reference):
    """AC-002-7: a stored line resubmitted with a different value is rejected CONFLICTING_RESUBMISSION."""
    rows = read_rows(FIXTURES / "claims_r5_hit.csv")
    first = to_claim_line(rows[0])
    stored_line = dataclasses.replace(first, billed_amount=first.billed_amount + 1.0)
    lookup = {(first.claim_id, first.line_no): stored_line}
    res = validate(rows, fixture_reference, stored=lambda c, n: lookup.get((c, n)))
    assert rejection_map(res) == {key(first.claim_id, first.line_no): "CONFLICTING_RESUBMISSION"}
    assert (first.claim_id, first.line_no) not in res.already_stored
    assert len(res.valid) == len(rows) - 1


@pytest.mark.parametrize("field", ["modifier", "units", "minutes", "cpt", "dos"])
def test_ac_002_7_any_field_difference_conflicts(fixture_reference, field):
    """AC-002-7: a difference in any field value (not only amount) is a conflicting resubmission."""
    rows = read_rows(FIXTURES / "claims_r5_hit.csv")[:1]
    first = to_claim_line(rows[0])
    changes = {"modifier": "25", "units": first.units + 1, "minutes": first.minutes + 15, "cpt": "99212",
               "dos": first.dos - timedelta(days=1)}
    stored_line = dataclasses.replace(first, **{field: changes[field]})
    res = validate(rows, fixture_reference, stored=lambda c, n: stored_line)
    assert [r.reason for r in res.rejected] == ["CONFLICTING_RESUBMISSION"]


def test_ac_002_7_new_line_not_already_stored(fixture_reference):
    """AC-002-7 negative: a line with no stored counterpart is valid and not in already_stored."""
    rows = read_rows(FIXTURES / "claims_r5_hit.csv")
    res = validate(rows, fixture_reference)
    assert len(res.valid) == len(rows)
    assert not res.already_stored
