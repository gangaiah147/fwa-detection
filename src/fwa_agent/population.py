"""Scoring population identity (spec 001 AC-010-3; task T050b)."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

from fwa_agent.models import ClaimLine


def _canonical(line: ClaimLine) -> str:
    return "|".join((line.claim_id, str(line.line_no), line.member_id, line.provider_id, line.dos.isoformat(),
                     line.cpt, f"{line.billed_amount:.2f}", line.modifier, str(line.units), str(line.minutes)))


def population_id(lines: Iterable[ClaimLine]) -> str:
    """SHA-256 over the sorted canonical lines: changes when and only when the set of lines changes."""
    digest = hashlib.sha256()
    for text in sorted(_canonical(ln) for ln in lines):
        digest.update(text.encode("utf-8"))
        digest.update(b"\n")
    return "sha256:" + digest.hexdigest()
