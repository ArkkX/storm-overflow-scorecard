"""EA 'Event Duration Monitoring - Storm Overflow - Start/Stop Detailed Data'.

One ZIP per year, one file per company inside, CSV or XLSX, sometimes one sheet per month.
Output: one row per start/stop record, raw text kept beside parsed values.
"""
from __future__ import annotations

import logging
import re
import zipfile
from pathlib import Path

import pandas as pd

from . import normalise as N
from .config import Settings
from .http import download, ea_file_url

log = logging.getLogger(__name__)

REQUIRED = {
    "overflow_id": re.compile(r"\bun[a-z]*\s*id\b"),
    "start": re.compile(r"\bst(art|rat)\b"),
    "stop": re.compile(r"\b(stop|end|finish)\b"),
}
OPTIONAL = {
    "site_name": re.compile(r"site\s*name"),
    "permit_no": re.compile(r"permit"),
    "data_correction": re.compile(r"correction"),
}

COLUMNS = [
    "source_zip", "source_file", "sheet", "row_num", "data_year", "company_code",
    "file_company_code", "overflow_id", "site_name", "permit_no", "data_correction",
    "start_raw", "stop_raw", "start_utc", "stop_utc", "start_kind", "stop_kind",
    "duration_s", "issues",
]


def fetch(s: Settings, refresh: bool = False) -> list[Path]:
    cfg = s.section("ea_startstop")
    paths = []
    for year, name in cfg["files"].items():
        dest = s.raw_dir / "ea_startstop" / name
        download(ea_file_url(cfg["base_url"], name), dest, refresh=refresh)
        paths.append(dest)
    return paths


def year_from(zip_name: str, file_name: str) -> int | None:
    for text in (file_name, zip_name):
        m = re.search(r"(20\d\d)", text)
        if m:
            return int(m[1])
    return None


def parse_rows(rows, *, source_zip, source_file, sheet, data_year, file_company) -> list[dict]:
    hdr = N.find_header_row(rows, REQUIRED)
    if hdr is None:
        log.warning("no header found: %s / %s / sheet %s", source_zip, source_file, sheet)
        return []
    hi, req = hdr
    opt = N.map_optional(rows[hi], OPTIONAL, req.values())
    cols = {**req, **opt}
    out = []
    for i, row in enumerate(rows[hi + 1:], start=hi + 2):  # 1-based spreadsheet row number
        get = lambda k: row[cols[k]] if k in cols and cols[k] < len(row) else None  # noqa: E731
        oid_raw, start_raw, stop_raw = get("overflow_id"), get("start"), get("stop")
        if all(N.is_blank(v) for v in (oid_raw, start_raw, stop_raw)):
            continue  # padding rows (Southern 2025 has ~1M empty rows)
        start, sk = N.parse_timestamp(start_raw)
        stop, tk = N.parse_timestamp(stop_raw)
        oid = N.normalise_overflow_id(oid_raw)
        issues = []
        if oid is None:
            issues.append("missing_id")
        elif not N.UNIQUE_ID.match(oid):
            issues.append("nonstandard_id")
        id_company = oid[:3] if oid and N.UNIQUE_ID.match(oid) else None
        if id_company and file_company and id_company != file_company:
            issues.append("id_company_mismatch")
        if start is None:
            issues.append(f"start_{sk}")
        if stop is None:
            issues.append(f"stop_{tk}")
        dur = None
        if start and stop:
            dur = (stop - start).total_seconds()
            if dur < 0:
                issues.append("negative_duration")
            elif dur == 0:
                issues.append("zero_duration")
        site = N.as_text(get("site_name"))
        if site is None:
            issues.append("missing_site_name")
        out.append({
            "source_zip": source_zip, "source_file": source_file, "sheet": sheet,
            "row_num": i, "data_year": data_year,
            "company_code": id_company or file_company, "file_company_code": file_company,
            "overflow_id": oid, "site_name": site,
            "permit_no": N.as_text(get("permit_no")),
            "data_correction": N.as_text(get("data_correction")),
            "start_raw": N.as_text(start_raw) if not isinstance(start_raw, float) else repr(start_raw),
            "stop_raw": N.as_text(stop_raw) if not isinstance(stop_raw, float) else repr(stop_raw),
            "start_utc": start, "stop_utc": stop, "start_kind": sk, "stop_kind": tk,
            "duration_s": dur, "issues": ",".join(issues) or None,
        })
    return out


def parse_zip(path: Path, s: Settings) -> pd.DataFrame:
    records: list[dict] = []
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir() or info.filename.startswith("__MACOSX"):
                continue
            fname = Path(info.filename).name
            company = s.company_from_filename(fname)
            if not s.in_scope(company):
                continue
            data = zf.read(info)
            fmt = N.sniff_format(data)
            log.info("parse %s :: %s (%s, %s)", path.name, fname, fmt, company)
            for sheet, rows in N.read_tables(data):
                recs = parse_rows(rows, source_zip=path.name, source_file=fname, sheet=sheet,
                                  data_year=year_from(path.name, fname), file_company=company)
                log.info("   sheet %-18s %8d records", sheet, len(recs))
                records.extend(recs)
    return pd.DataFrame.from_records(records, columns=COLUMNS)


def build(s: Settings, paths: list[Path]) -> pd.DataFrame:
    frames = [parse_zip(p, s) for p in paths]
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)
    for c in ("start_utc", "stop_utc"):
        df[c] = pd.to_datetime(df[c], utc=True)
    return df
