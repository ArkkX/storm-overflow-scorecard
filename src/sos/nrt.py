"""National Storm Overflow Hub near real-time feeds (company ArcGIS Feature Services).

Each feed holds ONE row per overflow describing its current state (Status 1=Start, 0=Stop,
-1=Offline) and its most recent event. There is no history in the feed, so to reconstruct
events you must poll repeatedly and keep every snapshot. This module appends one snapshot
per run; duplicate rows (same overflow, same LastUpdated) are ignored on insert.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import pandas as pd

from .config import Settings
from .http import get_json

log = logging.getLogger(__name__)

# Field names verified on the TWL and SWS layers (3 Dec 2026). Matching is case-insensitive.
FIELDS = {
    "id": "overflow_id",
    "company": "company_name",
    "status": "status",
    "statusstart": "status_start_utc",
    "latesteventstart": "latest_event_start_utc",
    "latesteventend": "latest_event_end_utc",
    "lastupdated": "last_updated_utc",
    "latitude": "latitude",
    "longitude": "longitude",
    "receivingwatercourse": "receiving_water",
}
DATE_COLS = ["status_start_utc", "latest_event_start_utc", "latest_event_end_utc", "last_updated_utc"]


def fetch_layer(url: str) -> list[dict]:
    meta = get_json(url, {"f": "json"})
    page = int(meta.get("maxRecordCount") or 1000)
    oid = meta.get("objectIdField") or "OBJECTID"
    names = {f["name"].lower(): f["name"] for f in meta.get("fields", [])}
    missing = [k for k in FIELDS if k not in names]
    if missing:
        log.warning("%s is missing expected fields %s; they will be null", url, missing)
    rows, offset = [], 0
    while True:
        data = get_json(f"{url}/query", {
            "where": "1=1", "outFields": "*", "returnGeometry": "false",
            "orderByFields": oid, "resultOffset": offset, "resultRecordCount": page, "f": "json",
        })
        feats = data.get("features", [])
        rows.extend(f["attributes"] for f in feats)
        if not feats or not (data.get("exceededTransferLimit") or len(feats) == page):
            break
        offset += len(feats)
    return [{FIELDS[k.lower()]: v for k, v in r.items() if k.lower() in FIELDS} for r in rows]


def snapshot(s: Settings) -> pd.DataFrame:
    fetched = datetime.now(timezone.utc).replace(microsecond=0)
    frames = []
    for code, url in s.section("nrt")["feeds"].items():
        if not s.in_scope(code):
            continue
        try:
            rows = fetch_layer(url)
        except Exception as e:  # one broken feed must not stop the others
            log.error("NRT feed %s failed: %s", code, e)
            continue
        df = pd.DataFrame.from_records(rows, columns=list(FIELDS.values()))
        df.insert(0, "company_code", code)
        df.insert(0, "fetched_at_utc", fetched)
        frames.append(df)
        log.info("nrt %s: %d overflows", code, len(df))
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    for c in DATE_COLS:  # ArcGIS dates are epoch milliseconds, UTC
        out[c] = pd.to_datetime(out[c], unit="ms", utc=True)
    out["status"] = pd.to_numeric(out["status"], errors="coerce").astype("Int64")
    return out
