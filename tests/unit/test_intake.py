"""Step 1 intake (spec 001 T050: FR-001, AC-001-2, AC-001-3, NFR-007).

Limits come from config["intake"] through tests/fixtures/oversize.py. Expected to FAIL until
src/fwa_agent/intake.py exists.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fwa_test_support import read_rows, rows_to_csv_bytes

from fwa_agent.schemas import CLAIM_LINE_COLUMNS, EVAL_ONLY_COLUMNS

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
R2_HIT = FIXTURES / "claims_r2_hit.csv"


def intake():
    from fwa_agent import intake as mod

    return mod


def csv_bytes(path: Path) -> bytes:
    return path.read_bytes()


def expected_rows() -> list[dict[str, str]]:
    return read_rows(R2_HIT)


# ---------------------------------------------------------------------------- FR-001 parse


def test_fr_001_csv_parses_to_string_rows(config):
    """FR-001: a CSV claim file parses to one dict per line with string values."""
    rows = intake().parse_upload(csv_bytes(R2_HIT), config)
    assert rows == expected_rows()
    assert all(isinstance(v, str) for r in rows for v in r.values())


def test_fr_001_json_list_parses(config):
    """FR-001: a JSON list of claim objects parses; numbers become strings, null becomes ''."""
    src = expected_rows()
    objs = []
    for r in src:
        o: dict = dict(r)
        o["line_no"] = int(r["line_no"])
        o["billed_amount"] = float(r["billed_amount"])
        o["units"] = int(r["units"])
        o["minutes"] = int(r["minutes"])
        o["modifier"] = r["modifier"] or None
        objs.append(o)
    rows = intake().parse_upload(json.dumps(objs).encode("utf-8"), config)
    assert len(rows) == len(src)
    for got, want in zip(rows, src):
        assert all(isinstance(v, str) for v in got.values())
        assert got["claim_id"] == want["claim_id"]
        assert int(got["line_no"]) == int(want["line_no"])
        assert float(got["billed_amount"]) == float(want["billed_amount"])
        assert got["modifier"] == want["modifier"]  # null -> ""


def test_fr_001_json_claims_object_parses(config):
    """FR-001: a JSON object {"claims": [...]} parses like the list form."""
    src = expected_rows()
    as_list = intake().parse_upload(json.dumps(src).encode("utf-8"), config)
    as_obj = intake().parse_upload(json.dumps({"claims": src}).encode("utf-8"), config)
    assert as_obj == as_list == src


def test_fr_001_json_missing_key_is_empty_string(config):
    """FR-001 edge: a JSON object missing an optional field yields '' for it, not an error."""
    src = expected_rows()[0]
    obj = {k: v for k, v in src.items() if k != "modifier"}
    rows = intake().parse_upload(json.dumps([obj]).encode("utf-8"), config)
    assert rows[0].get("modifier", "") == ""


def test_fr_001_header_only_csv_is_empty(config):
    """FR-001 edge (empty input): a CSV with only a header yields no rows."""
    content = (",".join(CLAIM_LINE_COLUMNS) + "\n").encode("utf-8")
    assert intake().parse_upload(content, config) == []


def test_fr_001_empty_json_list_is_empty(config):
    """FR-001 edge (empty input): an empty JSON list yields no rows."""
    assert intake().parse_upload(b"[]", config) == []


def test_fr_001_empty_file_not_a_crash(config):
    """FR-001 / AC-001-2 edge: a zero-byte upload is rejected as UNPARSEABLE or yields no rows."""
    mod = intake()
    try:
        rows = mod.parse_upload(b"", config)
    except mod.FileRejected as exc:
        assert exc.reason == "UNPARSEABLE"
    else:
        assert rows == []


# ---------------------------------------------------------------------------- NFR-007 format by content


def test_nfr_007_json_detected_after_leading_whitespace(config):
    """NFR-007: format is decided by content; JSON with leading whitespace is parsed as JSON."""
    src = expected_rows()
    content = b"  \n\t" + json.dumps(src).encode("utf-8")
    assert intake().parse_upload(content, config) == src


def test_nfr_007_csv_with_json_like_value_stays_csv(config):
    """NFR-007: a CSV whose first byte is not [ or { is parsed as CSV even if a field looks like JSON."""
    rows = expected_rows()
    rows[0] = {**rows[0], "modifier": ""}
    content = rows_to_csv_bytes(rows)
    assert content.lstrip()[:1] not in (b"[", b"{")
    assert intake().parse_upload(content, config) == rows


def test_nfr_007_parse_upload_takes_no_file_name():
    """NFR-007: parse_upload has no file-name parameter, so a name can never pick the format or a path."""
    import inspect

    params = list(inspect.signature(intake().parse_upload).parameters)
    assert params == ["content", "config"]


def test_ac_nfr_007_1_sql_metacharacters_kept_literally(config):
    """AC-NFR-007-1: SQL metacharacters in a field are returned literally (processed by content only)."""
    rows = expected_rows()
    rows[0] = {**rows[0], "claim_id": "C-000001'; DROP TABLE claim_lines;--"}
    got = intake().parse_upload(rows_to_csv_bytes(rows), config)
    assert got[0]["claim_id"] == "C-000001'; DROP TABLE claim_lines;--"


# ---------------------------------------------------------------------------- AC-001-3 eval columns


def test_ac_001_3_csv_eval_columns_dropped(config):
    """AC-001-3: fraud_label and scheme columns in a CSV are dropped at intake."""
    rows = [{**r, "fraud_label": "true", "scheme": "R2_UNBUNDLING"} for r in expected_rows()]
    content = rows_to_csv_bytes(rows, list(CLAIM_LINE_COLUMNS) + list(EVAL_ONLY_COLUMNS))
    got = intake().parse_upload(content, config)
    assert got == expected_rows()
    for r in got:
        for col in EVAL_ONLY_COLUMNS:
            assert col not in r


def test_ac_001_3_json_eval_columns_dropped(config):
    """AC-001-3: fraud_label and scheme keys in JSON objects are dropped at intake."""
    rows = [{**r, "fraud_label": True, "scheme": "R2_UNBUNDLING"} for r in expected_rows()]
    got = intake().parse_upload(json.dumps({"claims": rows}).encode("utf-8"), config)
    assert got == expected_rows()


def test_ac_nfr_006_1_same_rows_with_or_without_eval_columns(config):
    """AC-NFR-006-1: removing fraud_label and scheme from the input gives the same parsed rows."""
    with_cols = rows_to_csv_bytes([{**r, "fraud_label": "false", "scheme": ""} for r in expected_rows()],
                                  list(EVAL_ONLY_COLUMNS) + list(CLAIM_LINE_COLUMNS))
    assert intake().parse_upload(with_cols, config) == intake().parse_upload(csv_bytes(R2_HIT), config)


# ---------------------------------------------------------------------------- AC-001-2 file rejection


def test_ac_001_2_file_rejected_is_value_error():
    """AC-001-2: FileRejected is a ValueError carrying a `reason`."""
    mod = intake()
    assert issubclass(mod.FileRejected, ValueError)


def test_ac_001_2_oversize_file_rejected(config, tmp_path):
    """AC-001-2: a file larger than intake.max_file_mb is rejected with FILE_TOO_LARGE."""
    from oversize import make_oversize_file

    content = make_oversize_file(tmp_path / "big.csv", config).read_bytes()
    mod = intake()
    with pytest.raises(mod.FileRejected) as exc:
        mod.parse_upload(content, config)
    assert exc.value.reason == "FILE_TOO_LARGE"


def test_ac_001_2_too_many_lines_rejected(config, tmp_path):
    """AC-001-2: a file with intake.max_lines + 1 lines (just above) is rejected with TOO_MANY_LINES."""
    from oversize import make_too_many_lines_file, max_file_bytes

    content = make_too_many_lines_file(tmp_path / "many.csv", config).read_bytes()
    assert len(content) <= max_file_bytes(config), "precondition: only the line limit is broken"
    mod = intake()
    with pytest.raises(mod.FileRejected) as exc:
        mod.parse_upload(content, config)
    assert exc.value.reason == "TOO_MANY_LINES"


def test_ac_001_2_exactly_max_lines_accepted(config):
    """AC-001-2 boundary: a file with exactly intake.max_lines lines is accepted."""
    from oversize import _row

    n = int(config["intake"]["max_lines"])
    content = (",".join(CLAIM_LINE_COLUMNS) + "\n" + "".join(_row(i) for i in range(n))).encode("utf-8")
    rows = intake().parse_upload(content, config)
    assert len(rows) == n


def test_ac_001_2_json_too_many_lines_rejected(config):
    """AC-001-2: a JSON list with intake.max_lines + 1 claim lines is rejected with TOO_MANY_LINES."""
    n = int(config["intake"]["max_lines"]) + 1
    one = expected_rows()[0]
    content = ("[" + ",".join([json.dumps(one)] * n) + "]").encode("utf-8")
    from oversize import max_file_bytes

    if len(content) > max_file_bytes(config):
        pytest.skip("config makes this JSON file also too large; covered by the CSV test")
    mod = intake()
    with pytest.raises(mod.FileRejected) as exc:
        mod.parse_upload(content, config)
    assert exc.value.reason == "TOO_MANY_LINES"


@pytest.mark.parametrize(
    "content",
    [
        bytes(range(256)) * 8,
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00",
        b"{not json at all",
        b"[1, 2, 3]",
        b'{"rows": "not claims"}',
        b"\xff\xfe\x00\x00garbage\x00",
    ],
    ids=["binary-range", "png-header", "broken-json", "json-scalars", "json-wrong-shape", "bad-utf8"],
)
def test_ac_001_2_unparseable_rejected(config, content):
    """AC-001-2: content that is not a CSV or JSON claim file is rejected with UNPARSEABLE."""
    mod = intake()
    with pytest.raises(mod.FileRejected) as exc:
        mod.parse_upload(content, config)
    assert exc.value.reason == "UNPARSEABLE"


# ---------------------------------------------------------------------------- review regressions (AC-001-2)

# Python's csv module default field_size_limit; a longer cell raises csv.Error unless intake handles it.
CSV_DEFAULT_FIELD_LIMIT = 131072


def deeply_nested_json() -> bytes:
    """200000 '[' bytes: json.loads hits RecursionError on this (well under intake.max_file_mb)."""
    return b"[" * 200000


def oversized_header_cell_csv() -> bytes:
    """A CSV header that names claim_id but has one cell longer than the csv module's default field limit."""
    return ("claim_id,line_no," + "h" * (CSV_DEFAULT_FIELD_LIMIT + 1) + "\n").encode("utf-8")


def test_ac_001_2_deeply_nested_json_unparseable(config):
    """AC-001-2: deeply nested JSON is rejected as FileRejected(UNPARSEABLE), not a RecursionError."""
    mod = intake()
    content = deeply_nested_json()
    assert len(content) <= config["intake"]["max_file_mb"] * 1024 * 1024, "precondition: under the size limit"
    with pytest.raises(mod.FileRejected) as exc:
        mod.parse_upload(content, config)
    assert exc.value.reason == "UNPARSEABLE"


def test_ac_001_2_csv_header_cell_over_field_limit_unparseable(config):
    """AC-001-2: a CSV header cell longer than 131072 chars is FileRejected(UNPARSEABLE), not csv.Error."""
    mod = intake()
    content = oversized_header_cell_csv()
    assert len(content) <= config["intake"]["max_file_mb"] * 1024 * 1024, "precondition: under the size limit"
    with pytest.raises(mod.FileRejected) as exc:
        mod.parse_upload(content, config)
    assert exc.value.reason == "UNPARSEABLE"
