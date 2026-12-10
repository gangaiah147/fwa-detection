"""Column and ID schemas match data-model.md 1.1 and 1.2 and contracts/claim-line.schema.json (task T010)."""

from __future__ import annotations

import json
import re

import pytest

from fwa_agent import schemas

DATA_MODEL_CLAIM_LINE = ("claim_id", "line_no", "member_id", "provider_id", "dos", "cpt",
                         "billed_amount", "modifier", "units", "minutes")
SPEC_AC_002_1_REQUIRED = {"claim_id", "line_no", "member_id", "provider_id", "dos", "cpt", "billed_amount"}
DATA_MODEL_REFERENCE = {
    "members": ("member_id", "birth_date", "sex", "date_of_death"),
    "providers": ("provider_id", "specialty"),
    "exclusions": ("provider_id", "exclusion_date", "reinstatement_date"),
    "unbundling_pairs": ("comprehensive_cpt", "component_cpt", "modifier_allowed"),
    "procedure_age_sex": ("cpt", "allowed_sex", "min_age", "max_age"),
}


@pytest.fixture(scope="module")
def claim_schema(contracts_dir) -> dict:
    with open(contracts_dir / "claim-line.schema.json", encoding="utf-8") as f:
        return json.load(f)


def test_t010_claim_line_columns_match_data_model():
    """T010 / data-model 1.1: claim line columns in CSV order."""
    assert schemas.CLAIM_LINE_COLUMNS == DATA_MODEL_CLAIM_LINE


def test_t010_claim_line_columns_match_contract(claim_schema):
    """T010: claim columns equal contract properties minus the eval-only fields."""
    props = set(claim_schema["properties"]) - set(schemas.EVAL_ONLY_COLUMNS)
    assert set(schemas.CLAIM_LINE_COLUMNS) == props


def test_ac_002_1_required_fields_match_spec_and_contract(claim_schema):
    """AC-002-1: required fields are exactly the spec list and the contract's required list, and a subset of columns."""
    assert set(schemas.CLAIM_LINE_REQUIRED) == SPEC_AC_002_1_REQUIRED
    assert set(schemas.CLAIM_LINE_REQUIRED) == set(claim_schema["required"])
    assert set(schemas.CLAIM_LINE_REQUIRED) <= set(schemas.CLAIM_LINE_COLUMNS)


def test_nfr_006_eval_columns_disjoint_from_claim_columns():
    """NFR-006 / AC-001-3: fraud_label and scheme are eval-only and never claim columns."""
    assert set(schemas.EVAL_ONLY_COLUMNS) == {"fraud_label", "scheme"}
    assert not set(schemas.EVAL_ONLY_COLUMNS) & set(schemas.CLAIM_LINE_COLUMNS)


def test_t010_eval_label_columns():
    """T010 / data-model 2: eval_labels keyed by (claim_id, line_no) with fraud_label and scheme."""
    assert schemas.EVAL_LABEL_COLUMNS == ("claim_id", "line_no", "fraud_label", "scheme")


def test_t010_reference_tables_match_data_model():
    """T010 / data-model 1.2: five reference tables with the data-model columns."""
    assert dict(schemas.REFERENCE_TABLES) == DATA_MODEL_REFERENCE


def test_t010_sex_values():
    """T010 / data-model 1.2: member sex is F, M or U."""
    assert schemas.SEX_VALUES == frozenset({"F", "M", "U"})


@pytest.mark.parametrize("field, attr", [
    ("claim_id", "CLAIM_ID_PATTERN"), ("member_id", "MEMBER_ID_PATTERN"), ("provider_id", "PROVIDER_ID_PATTERN"),
    ("cpt", "CPT_PATTERN"), ("modifier", "MODIFIER_PATTERN"),
])
def test_t010_id_pattern_matches_contract(claim_schema, field, attr):
    """T010: each ID regex is the same pattern string as contracts/claim-line.schema.json."""
    assert getattr(schemas, attr).pattern == claim_schema["properties"][field]["pattern"]


SAMPLES = {
    "CLAIM_ID_PATTERN": (["C-000001", "C-999999"], ["C-00001", "C-0000001", "X-000001", "c-000001", ""]),
    "MEMBER_ID_PATTERN": (["M-000001", "M-910060"], ["M-12345", "P-000001", "M-1234567"]),
    "PROVIDER_ID_PATTERN": (["P-100", "P-2001", "P-123456"], ["P-12", "P-1234567", "M-2001"]),
    "CPT_PATTERN": (["99213", "0001U", "J1234"], ["9921", "992133", "99a13"]),
    "MODIFIER_PATTERN": (["", "25", "59", "GT"], ["5", "255", "a5"]),
}


@pytest.mark.parametrize("attr", list(SAMPLES))
def test_t010_id_pattern_samples_agree_with_contract(claim_schema, attr):
    """T010: synthetic sample IDs (valid, edge and invalid) get the same verdict from schemas and the contract."""
    field = {"CLAIM_ID_PATTERN": "claim_id", "MEMBER_ID_PATTERN": "member_id",
             "PROVIDER_ID_PATTERN": "provider_id", "CPT_PATTERN": "cpt", "MODIFIER_PATTERN": "modifier"}[attr]
    contract = re.compile(claim_schema["properties"][field]["pattern"])
    good, bad = SAMPLES[attr]
    for s in good:
        assert getattr(schemas, attr).match(s) and contract.match(s), s
    for s in bad:
        assert not getattr(schemas, attr).match(s) and not contract.match(s), s
