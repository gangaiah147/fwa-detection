"""Step 2: validate claim lines (spec 001 FR-002, AC-002-1 to AC-002-7; task T050)."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from fwa_agent.models import ClaimLine, Rejection
from fwa_agent.reference import Reference
from fwa_agent.schemas import (
    CLAIM_ID_PATTERN,
    CLAIM_LINE_REQUIRED,
    CPT_PATTERN,
    MEMBER_ID_PATTERN,
    MODIFIER_PATTERN,
    PROVIDER_ID_PATTERN,
)


@dataclass
class ValidationResult:
    valid: list[ClaimLine] = field(default_factory=list)
    rejected: list[Rejection] = field(default_factory=list)
    already_stored: set[tuple[str, int]] = field(default_factory=set)


class _Invalid(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


def _parse(row: dict[str, str]) -> ClaimLine:
    for name in CLAIM_LINE_REQUIRED:
        if not row.get(name, "").strip():
            raise _Invalid(f"MISSING_FIELD:{name}")

    def num(name: str, conv, minimum, default=None):
        raw = row.get(name, "").strip()
        if raw == "" and default is not None:
            return default
        try:
            value = conv(raw)
        except ValueError:
            raise _Invalid(f"INVALID_VALUE:{name}") from None
        if math.isnan(value) or math.isinf(value) or value < minimum:
            raise _Invalid(f"INVALID_VALUE:{name}")
        return value

    for name, pattern in (("claim_id", CLAIM_ID_PATTERN), ("member_id", MEMBER_ID_PATTERN),
                          ("provider_id", PROVIDER_ID_PATTERN), ("cpt", CPT_PATTERN)):
        if not pattern.match(row[name].strip()):
            raise _Invalid(f"INVALID_VALUE:{name}")
    modifier = row.get("modifier", "").strip()
    if not MODIFIER_PATTERN.match(modifier):
        raise _Invalid("INVALID_VALUE:modifier")
    try:
        dos = date.fromisoformat(row["dos"].strip())
    except ValueError:
        raise _Invalid("INVALID_VALUE:dos") from None
    return ClaimLine(
        claim_id=row["claim_id"].strip(),
        line_no=num("line_no", int, 1),
        member_id=row["member_id"].strip(),
        provider_id=row["provider_id"].strip(),
        dos=dos,
        cpt=row["cpt"].strip(),
        billed_amount=round(num("billed_amount", float, 0.0), 2),
        modifier=modifier,
        units=num("units", int, 1, default=1),
        minutes=num("minutes", int, 0, default=0),
    )


def validate(
    rows: list[dict[str, str]],
    reference: Reference,
    as_of_date: date,
    stored: Callable[[str, int], ClaimLine | None],
) -> ValidationResult:
    result = ValidationResult()
    parsed: list[tuple[int, ClaimLine]] = []
    seen_keys: set[tuple[str, int]] = set()

    for idx, row in enumerate(rows):
        claim_id = row.get("claim_id", "").strip()
        line_no_raw = row.get("line_no", "").strip()
        line_no = int(line_no_raw) if line_no_raw.isdigit() else 0
        try:
            line = _parse(row)
            if line.dos > as_of_date:
                raise _Invalid("FUTURE_DOS")
            if line.member_id not in reference.members:
                raise _Invalid("UNKNOWN_REFERENCE:member_id")
            if line.provider_id not in reference.providers:
                raise _Invalid("UNKNOWN_REFERENCE:provider_id")
            key = (line.claim_id, line.line_no)
            if key in seen_keys:
                raise _Invalid("DUPLICATE_LINE_KEY")
            seen_keys.add(key)
        except _Invalid as bad:
            result.rejected.append(Rejection(claim_id, line_no, bad.reason))
            continue
        parsed.append((idx, line))

    anchors: dict[str, ClaimLine] = {}
    for _, line in sorted(parsed, key=lambda p: (p[1].claim_id, p[1].line_no)):
        anchors.setdefault(line.claim_id, line)

    for _, line in parsed:  # file order
        anchor = anchors[line.claim_id]
        reason = None
        for name in ("member_id", "provider_id"):
            if getattr(line, name) != getattr(anchor, name):
                reason = f"INCONSISTENT_CLAIM:{name}"
                break
        if reason is None:
            existing = stored(line.claim_id, line.line_no)
            if existing is not None:
                if existing != line:
                    reason = "CONFLICTING_RESUBMISSION"
                else:
                    result.already_stored.add((line.claim_id, line.line_no))
        if reason:
            result.rejected.append(Rejection(line.claim_id, line.line_no, reason))
        else:
            result.valid.append(line)
    return result
