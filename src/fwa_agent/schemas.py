"""Column schemas for synthetic inputs (spec 001 data-model.md sections 1.1 to 1.3, task T010).

Single source of truth for column names and ID formats, shared by the generator and, later, intake.
"""

from __future__ import annotations

import re

# 1.1 Claim line (upload and claims store). Order is the CSV column order.
CLAIM_LINE_COLUMNS: tuple[str, ...] = (
    "claim_id", "line_no", "member_id", "provider_id", "dos", "cpt",
    "billed_amount", "modifier", "units", "minutes",
)
CLAIM_LINE_REQUIRED: tuple[str, ...] = (
    "claim_id", "line_no", "member_id", "provider_id", "dos", "cpt", "billed_amount",
)
# Eval-only columns (NFR-006). Never in the claims file, never a rule input or feature.
EVAL_ONLY_COLUMNS: tuple[str, ...] = ("fraud_label", "scheme")
EVAL_LABEL_COLUMNS: tuple[str, ...] = ("claim_id", "line_no", "fraud_label", "scheme")

# 1.2 Reference files (data/reference/).
MEMBER_COLUMNS: tuple[str, ...] = ("member_id", "birth_date", "sex", "date_of_death")
PROVIDER_COLUMNS: tuple[str, ...] = ("provider_id", "specialty")
EXCLUSION_COLUMNS: tuple[str, ...] = ("provider_id", "exclusion_date", "reinstatement_date")
UNBUNDLING_PAIR_COLUMNS: tuple[str, ...] = ("comprehensive_cpt", "component_cpt", "modifier_allowed")
PROCEDURE_AGE_SEX_COLUMNS: tuple[str, ...] = ("cpt", "allowed_sex", "min_age", "max_age")

REFERENCE_TABLES: dict[str, tuple[str, ...]] = {
    "members": MEMBER_COLUMNS,
    "providers": PROVIDER_COLUMNS,
    "exclusions": EXCLUSION_COLUMNS,
    "unbundling_pairs": UNBUNDLING_PAIR_COLUMNS,
    "procedure_age_sex": PROCEDURE_AGE_SEX_COLUMNS,
}

SEX_VALUES: frozenset[str] = frozenset({"F", "M", "U"})

# Synthetic ID formats (Constitution Article VI). Match contracts/claim-line.schema.json.
CLAIM_ID_PATTERN = re.compile(r"^C-\d{6}$")
MEMBER_ID_PATTERN = re.compile(r"^M-\d{6}$")
PROVIDER_ID_PATTERN = re.compile(r"^P-\d{3,6}$")
CPT_PATTERN = re.compile(r"^[0-9A-Z]{5}$")
MODIFIER_PATTERN = re.compile(r"^([0-9A-Z]{2})?$")
