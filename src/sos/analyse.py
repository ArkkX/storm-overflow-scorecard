"""Day 2: recompute 12/24 counts, reconcile against annual returns, flag monitors.

Python does the 12/24 recount (sequential logic); everything else is SQL in sql/analysis.sql
so it stays inspectable in DuckDB.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .config import ROOT
from .spillcount import count_1224, merge_touching

log = logging.getLogger(__name__)
SQL = ROOT / "sql" / "analysis.sql"


def _year_bounds(year: int) -> tuple[float, float]:
    a = pd.Timestamp(f"{year}-01-01", tz="UTC").timestamp()
    b = pd.Timestamp(f"{year + 1}-01-01", tz="UTC").timestamp()
    return a, b


def _union_hours(s: np.ndarray, e: np.ndarray, lo: float, hi: float) -> float:
    s, e = np.clip(s, lo, hi), np.clip(e, lo, hi)
    ms, me = merge_touching(s, e)
    return float((me - ms).sum() / 3600) if ms.size else 0.0


def recount(events: pd.DataFrame) -> pd.DataFrame:
    """events: overflow_id, company_code, data_year, start_utc, stop_utc (rows with parse
    failures already removed). Returns one row per overflow per data_year."""
    ev = events.copy()
    ev["s"] = ev["start_utc"].map(lambda t: t.timestamp())
    ev["e"] = ev["stop_utc"].map(lambda t: t.timestamp())
    rows = []
    for oid, g in ev.groupby("overflow_id", sort=False):
        company = g["company_code"].iloc[0]
        # 'stitched' variant: all years together, touching/overlapping records merged, so a
        # spill cut at midnight on 1 January (or split across rows) is one discharge.
        ms, me = merge_touching(g["s"].to_numpy(), g["e"].to_numpy())
        _, stitched_blocks = count_1224(ms, me, return_blocks=True)
        stitched_by_year: dict[int, int] = {}
        for b in stitched_blocks:
            y = pd.Timestamp(b.block_start, unit="s", tz="UTC").year
            stitched_by_year[y] = stitched_by_year.get(y, 0) + 1
        for year, gy in g.groupby("data_year"):
            s, e = gy["s"].to_numpy(), gy["e"].to_numpy()
            lo, hi = _year_bounds(int(year))
            dur = e - s
            valid = dur >= 0
            rows.append({
                "overflow_id": oid, "company_code": company, "year": int(year),
                "n_records": int(len(gy)),
                "n_valid_records": int(valid.sum()),
                "n_merged_events": int(merge_touching(s[valid], e[valid])[0].size),
                "sum_hours": float(dur[valid].sum() / 3600),
                "union_hours": _union_hours(s[valid], e[valid], lo, hi),
                "count_literal": count_1224(s, e),
                "count_no_zero": count_1224(s[dur > 0], e[dur > 0]),
                "count_stitched": stitched_by_year.get(int(year), 0),
            })
    return pd.DataFrame(rows)


def run(con) -> dict[str, int]:
    ev = con.execute("""
        SELECT overflow_id, company_code, data_year, start_utc, stop_utc
        FROM ea_startstop_events
        WHERE overflow_id IS NOT NULL AND start_utc IS NOT NULL AND stop_utc IS NOT NULL
    """).df()
    rc = recount(ev) if not ev.empty else pd.DataFrame(columns=[
        "overflow_id", "company_code", "year", "n_records", "n_valid_records", "n_merged_events",
        "sum_hours", "union_hours", "count_literal", "count_no_zero", "count_stitched"])
    con.execute("DROP TABLE IF EXISTS fct_spill_count_1224")
    con.register("_rc", rc)
    con.execute("CREATE TABLE fct_spill_count_1224 AS SELECT * FROM _rc")
    con.unregister("_rc")
    con.execute(SQL.read_text())
    out = {}
    for t in ["fct_spill_count_1224", "fct_reconciliation", "fct_monitor_flags",
              "nrt_monitor_summary", "nrt_latest_event_check"]:
        out[t] = con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        log.info("%-24s %8d rows", t, out[t])
    return out
