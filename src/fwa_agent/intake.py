"""Step 1: parse an uploaded claim file (spec 001 FR-001, AC-001-2, AC-001-3, NFR-007; task T050).

The format is decided by content, never by the file name, and the file name is never used as a path.
"""

from __future__ import annotations

import csv
import io
import json

from fwa_agent.schemas import EVAL_ONLY_COLUMNS


class FileRejected(ValueError):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


def parse_upload(content: bytes, config: dict) -> list[dict[str, str]]:
    max_bytes = config["intake"]["max_file_mb"] * 1024 * 1024
    if len(content) > max_bytes:
        raise FileRejected("FILE_TOO_LARGE", f"{len(content)} bytes > intake.max_file_mb")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise FileRejected("UNPARSEABLE", "not UTF-8 text") from exc
    if "\x00" in text:
        raise FileRejected("UNPARSEABLE", "binary content")
    stripped = text.lstrip()
    rows = _parse_json(stripped) if stripped[:1] in ("[", "{") else _parse_csv(text)
    if len(rows) > config["intake"]["max_lines"]:
        raise FileRejected("TOO_MANY_LINES", f"{len(rows)} lines > intake.max_lines")
    return [{k: v for k, v in row.items() if k not in EVAL_ONLY_COLUMNS} for row in rows]


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    return str(value).strip()


def _parse_json(text: str) -> list[dict[str, str]]:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise FileRejected("UNPARSEABLE", "invalid JSON") from exc
    if isinstance(data, dict):
        data = data.get("claims")
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise FileRejected("UNPARSEABLE", "JSON must be a list of claim lines or {\"claims\": [...]}")
    return [{str(k): _cell(v) for k, v in r.items()} for r in data]


def _parse_csv(text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text))
    try:
        fieldnames = reader.fieldnames
    except csv.Error as exc:
        raise FileRejected("UNPARSEABLE", "malformed CSV header") from exc
    if not fieldnames or "claim_id" not in [f.strip() for f in fieldnames]:
        raise FileRejected("UNPARSEABLE", "CSV header must include claim_id")
    try:
        return [{(k or "").strip(): _cell(v) for k, v in row.items() if k is not None} for row in reader]
    except csv.Error as exc:
        raise FileRejected("UNPARSEABLE", "malformed CSV") from exc
