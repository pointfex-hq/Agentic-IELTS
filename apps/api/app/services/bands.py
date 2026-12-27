"""Table-driven IELTS band lookup per module and exam type (§8, §R2; R-03).

Tables live in ``apps/api/app/services/band_tables/``:
- ``listening.json`` (Listening, ``exam_type=None``)
- ``reading_academic.json`` (Reading, ``exam_type="academic"``)
- ``reading_general.json`` (Reading, ``exam_type="general"``)

Pure deterministic lookup with no I/O after first cached load and no LLM calls (P1, R-P1).
"""

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

_TABLES_DIR = Path(__file__).with_name("band_tables")
_MIN_RAW = 0
_MAX_RAW = 40

BandRow = tuple[int, int, float | None]


@dataclass(frozen=True)
class BandResult:
    band: float | None
    label: str


def _table_filename(module: str, exam_type: str | None) -> str:
    if module == "listening":
        if exam_type is not None:
            raise ValueError(f"Listening does not take exam_type (got {exam_type!r})")
        return "listening.json"
    if module == "reading":
        if exam_type not in ("academic", "general"):
            raise ValueError(
                f"Reading requires exam_type 'academic' or 'general' (got {exam_type!r})"
            )
        return f"reading_{exam_type}.json"
    raise ValueError(f"Unknown module {module!r}; expected 'listening' or 'reading'")


@cache
def _load_table(filename: str) -> tuple[tuple[BandRow, ...], float]:
    raw_rows = json.loads((_TABLES_DIR / filename).read_text(encoding="utf-8"))
    rows: list[BandRow] = [
        (int(low), int(high), None if value is None else float(value))
        for low, high, value in raw_rows
    ]
    # Validate contiguous coverage of 0..40 so a malformed table fails immediately.
    expected_low = _MIN_RAW
    for low, high, _ in rows:
        if low != expected_low or high < low:
            raise ValueError(f"Band table {filename} is not contiguous at [{low}, {high}]")
        expected_low = high + 1
    if expected_low != _MAX_RAW + 1:
        raise ValueError(f"Band table {filename} must cover 0..40")
    lowest_band = next((value for _, _, value in rows if value is not None), None)
    if lowest_band is None:
        raise ValueError(f"Band table {filename} has no non-null band rows")
    return tuple(rows), lowest_band


def _format_band(value: float) -> str:
    return str(int(value)) if value == int(value) else f"{value:g}"


def band_for(module: str, exam_type: str | None, raw: int) -> BandResult:
    """Return the estimated band and label for a 40-question raw score ``raw`` (0..40)."""
    if isinstance(raw, bool) or not _MIN_RAW <= raw <= _MAX_RAW:
        raise ValueError(f"raw score must be between {_MIN_RAW} and {_MAX_RAW}, got {raw!r}")
    filename = _table_filename(module, exam_type)
    rows, lowest_band = _load_table(filename)
    band = next(value for low, high, value in rows if low <= raw <= high)
    if band is None:
        return BandResult(band=None, label=f"Below Band {_format_band(lowest_band)} (no estimate)")
    return BandResult(band=band, label="Estimated")
