"""Runtime generators for files that break the intake limits (spec 001 AC-001-2, task T013).

Files are written at test time (for example into pytest's tmp_path) and never committed. Sizes come from
config["intake"], so they follow config changes. All rows are synthetic and use the IDs of
tests/fixtures/reference so the only thing wrong with each file is its size or line count.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fwa_agent.schemas import CLAIM_LINE_COLUMNS

MEMBER_ID = "M-900001"
PROVIDER_ID = "P-2001"
BYTES_PER_MB = 1024 * 1024  # the larger reading of "megabyte", so the file is over the limit either way


def _row(i: int) -> str:
    claim_no = 500000 + i // 10
    line_no = i % 10 + 1
    day = 1 + i % 28
    return f"C-{claim_no:06d},{line_no},{MEMBER_ID},{PROVIDER_ID},2025-01-{day:02d},99213,95.00,,1,0\n"


def max_file_bytes(config: dict) -> int:
    return int(float(config["intake"]["max_file_mb"]) * BYTES_PER_MB)


def make_oversize_file(path: Path, config: dict) -> Path:
    """Write a well-formed claim CSV strictly larger than intake.max_file_mb. Returns the path.

    Note: with ~60-byte rows the file also has more than intake.max_lines lines. Use
    make_too_many_lines_file to exercise the line-count limit on its own.
    """
    path = Path(path)
    limit = max_file_bytes(config)
    header = ",".join(CLAIM_LINE_COLUMNS) + "\n"
    written = 0
    i = 0
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(header)
        written += len(header.encode("utf-8"))
        while written <= limit:
            chunk = "".join(_row(i + k) for k in range(1000))
            f.write(chunk)
            written += len(chunk.encode("utf-8"))
            i += 1000
    return path


def make_too_many_lines_file(path: Path, config: dict) -> Path:
    """Write a claim CSV with intake.max_lines + 1 data lines, under the size limit when config allows."""
    path = Path(path)
    n = int(config["intake"]["max_lines"]) + 1
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(",".join(CLAIM_LINE_COLUMNS) + "\n")
        f.writelines(_row(i) for i in range(n))
    return path
