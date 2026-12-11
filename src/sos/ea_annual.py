"""EA 'Event Duration Monitoring - Storm Overflows - Annual Returns' (2024 onwards).

One ZIP per year containing an 'all water and sewerage companies' workbook with one sheet per
company (2025 also has an 'All WaSC' sheet, which we skip in favour of the company sheets).
The header row moves between years (row 2 in 2024, row 6 in 2025), so it is located by content.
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
    "overflow_id": re.compile(r"^unique id$"),
    "counted_spills": re.compile(r"counted spills"),
    "total_duration": re.compile(r"total duration"),
}
OPTIONAL = {
    "company_name": re.compile(r"water company name"),
    "site_name_ea": re.compile(r"site name.*ea consents"),
    "site_name_wasc": re.compile(r"site name.*wasc operational"),
    "permit_ref_ea": re.compile(r"ea permit reference"),
    "permit_ref_wasc": re.compile(r"wasc supplementary permit"),
    "activity_ref": re.compile(r"activity reference"),
    "asset_type": re.compile(r"asset type"),
    "outlet_ngr": re.compile(r"outlet discharge ngr"),
    "wfd_waterbody_id": re.compile(r"wfd waterbody id"),
    "wfd_waterbody_name": re.compile(r"wfd waterbody catchment name"),
    "receiving_water": re.compile(r"receiving water"),
    "shellfish_water": re.compile(r"shellfish water"),
    "bathing_water": re.compile(r"bathing water"),
    "treatment_method": re.compile(r"treatment method"),
    "lta_spill_count": re.compile(r"long-term average spill count"),
    "data_start_year": re.compile(r"data start"),
    "edm_operation_pct": re.compile(r"% of reporting period edm operational"),
    "edm_reason_lt90": re.compile(r"primary reason <90"),
    "edm_action": re.compile(r"action taken"),
    "high_spill_reason_year": re.compile(r"single year reason"),
    "high_spill_reason_lta": re.compile(r"long-term average reason"),
    "investigation_activity": re.compile(r"investigation activity"),
    "improvement_activity": re.compile(r"improvement activity"),
    "soaf_status": re.compile(r"uwwtr|soaf"),
    "old_unique_id": re.compile(r"old format unique id"),
}
TEXT_FIELDS = [k for k in OPTIONAL if k not in ("lta_spill_count", "data_start_year", "edm_operation_pct")]


def fetch(s: Settings, refresh: bool = False) -> list[Path]:
    cfg = s.section("ea_annual")
    out = []
    for year, name in cfg["files"].items():
        dest = s.raw_dir / "ea_annual" / name
        download(ea_file_url(cfg["base_url"], name), dest, refresh=refresh)
        out.append(dest)
    return out


def parse_sheet(rows, *, year, source_file, sheet, s: Settings) -> list[dict]:
    hdr = N.find_header_row(rows, REQUIRED, max_scan=15)
    if hdr is None:
        return []
    hi, req = hdr
    cols = {**req, **N.map_optional(rows[hi], OPTIONAL, req.values())}
    sheet_company = s.company_from_filename(sheet)
    out = []
    for i, row in enumerate(rows[hi + 1:], start=hi + 2):
        get = lambda k: row[cols[k]] if k in cols and cols[k] < len(row) else None  # noqa: E731
        oid = N.normalise_overflow_id(get("overflow_id"))
        if oid is None:
            continue
        code = oid[:3] if N.UNIQUE_ID.match(oid) else sheet_company
        if not s.in_scope(code):
            continue
        dur_h, dur_kind = N.parse_duration_hours(get("total_duration"))
        spills = N.parse_number(get("counted_spills"))
        e, n = N.ngr_to_en(get("outlet_ngr"))
        rec = {
            "report_year": year, "source_file": source_file, "sheet": sheet, "row_num": i,
            "company_code": code, "overflow_id": oid,
            "counted_spills": spills,
            "counted_spills_raw": N.as_text(get("counted_spills")),
            "total_duration_hrs": dur_h, "total_duration_raw": N.as_text(get("total_duration")),
            "total_duration_kind": dur_kind,
            "lta_spill_count": N.parse_number(get("lta_spill_count")),
            "data_start_year": N.parse_number(get("data_start_year")),
            "edm_operation_pct": N.parse_number(get("edm_operation_pct")),
            "outlet_easting": e, "outlet_northing": n,
        }
        for k in TEXT_FIELDS:
            rec[k] = N.as_text(get(k))
        out.append(rec)
    return out


def parse_zip(path: Path, s: Settings, year: int) -> pd.DataFrame:
    recs: list[dict] = []
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            name = Path(info.filename).name
            if info.is_dir() or "all water and sewerage companies" not in name.lower():
                continue  # skip summary workbook and PDFs
            for sheet, rows in N.read_tables(zf.read(info)):
                if sheet.strip().lower().startswith("all wasc"):
                    continue
                r = parse_sheet(rows, year=year, source_file=name, sheet=sheet, s=s)
                log.info("annual %s :: %-28s %6d rows", year, sheet, len(r))
                recs.extend(r)
    return pd.DataFrame.from_records(recs)


def build(s: Settings, paths: list[Path]) -> pd.DataFrame:
    years = list(s.section("ea_annual")["files"])
    frames = [parse_zip(p, s, int(y)) for p, y in zip(paths, years)]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
