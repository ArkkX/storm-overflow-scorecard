"""EA Hydrology API rainfall (https://environment.data.gov.uk/hydrology, OGL v3).

We use Hydrology rather than the flood-monitoring API because flood-monitoring only keeps
recent readings (its daily archive files for early 2025 return 404), while Hydrology holds
quality-flagged long-run series. Daily totals are 09:00-09:00 GMT 'water days', labelled
by the start date (a reading dated 2025-01-05 has dateTime 2025-01-05T09:00:00).
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .config import Settings
from .http import get_json

log = logging.getLogger(__name__)


def stations(s: Settings) -> pd.DataFrame:
    base = s.section("rainfall")["base_url"]
    data = get_json(f"{base}/id/stations", {"observedProperty": "rainfall", "_limit": 5000})
    recs = []
    for it in data.get("items", []):
        measures = it.get("measures") or []
        if isinstance(measures, dict):
            measures = [measures]
        by_period = {}
        for m in measures:
            mid = m.get("@id", "").rsplit("/", 1)[-1]
            by_period[int(m.get("period") or 0)] = mid
        status = it.get("status")
        if isinstance(status, list):
            status = status[0] if status else None
        recs.append({
            "station_id": it.get("notation"),
            "station_reference": it.get("stationReference"),
            "wiski_id": it.get("wiskiID"),
            "label": it.get("label") if isinstance(it.get("label"), str) else json.dumps(it.get("label")),
            "easting": it.get("easting"), "northing": it.get("northing"),
            "latitude": it.get("lat"), "longitude": it.get("long"),
            "date_opened": it.get("dateOpened"), "date_closed": it.get("dateClosed"),
            "status": (status or {}).get("label") if isinstance(status, dict) else status,
            "measure_daily": by_period.get(86400), "measure_15min": by_period.get(900),
        })
    df = pd.DataFrame.from_records(recs)
    for c in ("easting", "northing", "latitude", "longitude"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def nearest_station_links(overflows: pd.DataFrame, st: pd.DataFrame, max_m: float, k: int = 3) -> pd.DataFrame:
    """For each overflow with coordinates, the k nearest rain gauges within max_m (BNG metres)."""
    o = overflows.dropna(subset=["easting", "northing"])
    g = st.dropna(subset=["easting", "northing"]).reset_index(drop=True)
    if o.empty or g.empty:
        return pd.DataFrame(columns=["overflow_id", "station_id", "distance_m", "rank"])
    d = np.hypot(o["easting"].to_numpy()[:, None] - g["easting"].to_numpy()[None, :],
                 o["northing"].to_numpy()[:, None] - g["northing"].to_numpy()[None, :])
    rows = []
    for i, oid in enumerate(o["overflow_id"].to_numpy()):
        order = np.argsort(d[i])[:k]
        for r, j in enumerate(order, start=1):
            if d[i, j] <= max_m:
                rows.append({"overflow_id": oid, "station_id": g.at[j, "station_id"],
                             "distance_m": float(d[i, j]), "rank": r})
    return pd.DataFrame(rows)


def _year_ranges(start: date, end: date):
    y = start.year
    while y <= end.year:
        a = max(start, date(y, 1, 1))
        b = min(end, date(y, 12, 31))
        yield y, a, b
        y += 1


def readings(s: Settings, measure_ids: list[str], refresh: bool = False) -> pd.DataFrame:
    """Fetch readings per measure per calendar year. Completed years are cached as raw JSON;
    the current year is always refetched so reruns pick up new and re-qualified data."""
    cfg = s.section("rainfall")
    start = date.fromisoformat(cfg["start_date"])
    end = date.fromisoformat(cfg["end_date"]) if cfg.get("end_date") else date.today()
    cache = s.raw_dir / "rainfall"
    cache.mkdir(parents=True, exist_ok=True)
    frames = []
    for n, mid in enumerate(measure_ids, start=1):
        for y, a, b in _year_ranges(start, end):
            f = cache / f"{mid}_{y}.json"
            if f.exists() and not refresh and y < date.today().year:
                items = json.loads(f.read_text())
            else:
                data = get_json(f"{cfg['base_url']}/id/measures/{mid}/readings",
                                {"mineq-date": a.isoformat(), "max-date": (b + timedelta(days=1)).isoformat(), "_limit": 200000})
                items = data.get("items", [])
                f.write_text(json.dumps(items))
            if items:
                df = pd.DataFrame.from_records(items)
                df["measure_id"] = mid
                frames.append(df)
        if n % 10 == 0:
            log.info("rainfall: %d/%d measures", n, len(measure_ids))
    if not frames:
        return pd.DataFrame(columns=["measure_id", "date", "datetime_utc", "value_mm", "quality", "completeness"])
    df = pd.concat(frames, ignore_index=True)
    out = pd.DataFrame({
        "measure_id": df["measure_id"],
        "date": pd.to_datetime(df.get("date"), errors="coerce").dt.date,
        # Hydrology dateTimes carry no offset. Treated as UTC/GMT: UNVERIFIED, check on Day 3.
        "datetime_utc": pd.to_datetime(df.get("dateTime"), errors="coerce", utc=True),
        "value_mm": pd.to_numeric(df.get("value"), errors="coerce"),
        "quality": df.get("quality"),
        "completeness": df.get("completeness"),
    })
    return out.drop_duplicates(["measure_id", "datetime_utc"])
