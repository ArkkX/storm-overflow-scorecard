"""Format-agnostic readers and value parsers.

Every rule here exists because a real EA or company file needed it. See docs/GOTCHAS.md.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable

EXCEL_EPOCH = datetime(1899, 12, 30, tzinfo=timezone.utc)
ZIP_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0"  # legacy .xls


# ---------------------------------------------------------------- reading tables
def sniff_format(data: bytes) -> str:
    """Decide by content, not extension: the EA's 'Thames 2024 ... .csv' is really an xlsx."""
    if data[:4] == ZIP_MAGIC:
        return "xlsx"
    if data[:4] == OLE_MAGIC:
        return "xls"
    return "csv"


def decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise AssertionError("latin-1 never fails")


def read_tables(data: bytes) -> list[tuple[str, list[list[Any]]]]:
    """Return [(sheet_name, rows)] for a CSV or workbook. Cells keep their native type."""
    fmt = sniff_format(data)
    if fmt == "csv":
        rows = list(csv.reader(io.StringIO(decode_text(data))))
        return [("csv", rows)]
    if fmt == "xls":
        raise ValueError("legacy .xls not supported (none seen in EA data so far)")
    from python_calamine import CalamineWorkbook

    wb = CalamineWorkbook.from_filelike(io.BytesIO(data))
    out = []
    for name in wb.sheet_names:
        sheet = wb.get_sheet_by_name(name)
        out.append((name, sheet.to_python(skip_empty_area=False)))
    return out


def is_blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def clean_header(v: Any) -> str:
    if v is None:
        return ""
    return re.sub(r"\s+", " ", str(v)).strip()


def find_header_row(rows: list[list[Any]], required: dict[str, re.Pattern],
                    max_scan: int = 20) -> tuple[int, dict[str, int]] | None:
    """Find the first row whose cells match every required pattern.

    Returns (row_index, {canonical_name: column_index}). Matching by pattern rather than
    position copes with typos ("Discharge Strat"), renamed columns ("End"/"Stop"/"Finish"),
    and columns that move (Dwr Cymru 2026 adds PermitNo in column A for some months).
    """
    for i, row in enumerate(rows[:max_scan]):
        headers = [clean_header(c).lower() for c in row]
        mapping: dict[str, int] = {}
        for canon, pat in required.items():
            for j, h in enumerate(headers):
                if j in mapping.values():
                    continue
                if h and pat.search(h):
                    mapping[canon] = j
                    break
        if len(mapping) == len(required):
            return i, mapping
    return None


def map_optional(header_row: list[Any], optional: dict[str, re.Pattern],
                 taken: Iterable[int]) -> dict[str, int]:
    taken = set(taken)
    headers = [clean_header(c).lower() for c in header_row]
    out: dict[str, int] = {}
    for canon, pat in optional.items():
        for j, h in enumerate(headers):
            if j in taken:
                continue
            if h and pat.search(h):
                out[canon] = j
                taken.add(j)
                break
    return out


# ---------------------------------------------------------------- timestamps
_ISO_SLASH = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})")
_UK = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?$")
_NUMERIC = re.compile(r"^-?\d+(\.\d+)?$")


def _from_excel_serial(v: float) -> datetime | None:
    if not (20000 < v < 80000):  # ~1954..2119; anything else is not a plausible date
        return None
    ts = EXCEL_EPOCH + timedelta(days=v)
    # Excel floats carry ~1e-5 s noise; round to the nearest second.
    return (ts + timedelta(microseconds=500_000)).replace(microsecond=0)


def parse_timestamp(v: Any) -> tuple[datetime | None, str]:
    """Parse one EDM timestamp to an aware UTC datetime.

    Returns (value, kind) where kind records which rule fired, so format drift is auditable.
    All EA start/stop columns are labelled GMT, so naive values are treated as UTC.
    """
    if is_blank(v):
        return None, "blank"
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).astimezone(timezone.utc), "native_datetime"
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day, tzinfo=timezone.utc), "native_date"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        ts = _from_excel_serial(float(v))
        return (ts, "excel_serial") if ts else (None, "unparseable")
    s = str(v).strip()
    if _NUMERIC.match(s):
        ts = _from_excel_serial(float(s))
        return (ts, "excel_serial") if ts else (None, "unparseable")
    m = _UK.match(s)
    if m:
        d, mo, y, hh, mi, ss = m.groups()
        try:
            return datetime(int(y), int(mo), int(d), int(hh), int(mi), int(ss or 0),
                            tzinfo=timezone.utc), "uk_dayfirst"
        except ValueError:
            return None, "unparseable"
    kind = "iso"
    if _ISO_SLASH.match(s):
        s = _ISO_SLASH.sub(lambda m: f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}", s)
        kind = "iso_slash"
    s = s.replace("Z", "+00:00").replace(" ", "T", 1) if "T" not in s else s.replace("Z", "+00:00")
    try:
        ts = datetime.fromisoformat(s)
    except ValueError:
        return None, "unparseable"
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc), kind


# ---------------------------------------------------------------- durations
_HMS = re.compile(r"^(\d+):(\d{1,2})(?::(\d{1,2}(?:\.\d+)?))?$")


def parse_duration_hours(v: Any) -> tuple[float | None, str]:
    """Annual-return 'Total Duration (hh:mm:ss)'. Excel stores it as a fraction of a day,
    and the 'All WaSC' sheet stores it as text; both, plus timedelta/time, are handled."""
    if is_blank(v):
        return None, "blank"
    if isinstance(v, timedelta):
        return v.total_seconds() / 3600, "timedelta"
    if isinstance(v, time):
        return v.hour + v.minute / 60 + v.second / 3600, "time"
    if isinstance(v, datetime):
        # [h]:mm:ss over 24h can surface as a datetime offset from the Excel epoch.
        naive = v.replace(tzinfo=None)
        return (naive - datetime(1899, 12, 30)).total_seconds() / 3600, "datetime_offset"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v) * 24.0, "excel_days"
    s = str(v).strip()
    m = _HMS.match(s)
    if m:
        h, mi, sec = m.groups()
        return int(h) + int(mi) / 60 + float(sec or 0) / 3600, "hms_text"
    if _NUMERIC.match(s):
        return float(s) * 24.0, "excel_days_text"
    return None, "unparseable"


def parse_number(v: Any) -> float | None:
    if is_blank(v):
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = str(v).strip().replace(",", "").rstrip("%")
    try:
        return float(s)
    except ValueError:
        return None


def as_text(v: Any) -> str | None:
    if is_blank(v):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


# ---------------------------------------------------------------- identifiers
UNIQUE_ID = re.compile(r"^[A-Z]{3}\d{5}$")


def normalise_overflow_id(v: Any) -> str | None:
    t = as_text(v)
    return t.upper() if t else None


# ---------------------------------------------------------------- grid references
_LETTERS = "ABCDEFGHJKLMNOPQRSTUVWXYZ"  # OS grid omits I


def ngr_to_en(ngr: Any) -> tuple[float | None, float | None]:
    """Convert an OS National Grid reference like 'TQ1390095400' to (easting, northing)."""
    t = as_text(ngr)
    if not t:
        return None, None
    s = re.sub(r"\s+", "", t).upper()
    m = re.match(r"^([A-HJ-Z]{2})(\d*)$", s)
    if not m or len(m[2]) % 2:
        return None, None
    l1, l2 = _LETTERS.index(m[1][0]), _LETTERS.index(m[1][1])
    e100 = ((l1 - 2) % 5) * 5 + (l2 % 5)
    n100 = (19 - (l1 // 5) * 5) - (l2 // 5)
    digits = m[2]
    half = len(digits) // 2
    if half == 0:
        return float(e100 * 100000), float(n100 * 100000)
    scale = 10 ** (5 - half)
    e = e100 * 100000 + int(digits[:half]) * scale
    n = n100 * 100000 + int(digits[half:]) * scale
    return float(e), float(n)
