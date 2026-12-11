"""Day 4: checks on the specific cases Day 2 flagged.

  val_long_records        7+ day discharges with Day 3 rain evidence, company explanations from
                          the annual return, and blank columns for the manual verdict
  val_count_sensitivity   every overflow-year whose recount is not exact: which alternative
                          reading of the 12/24 rule (if any) reproduces the reported count
  val_blocks_<id>_<year>  block-by-block 12/24 breakdown for named cases (Crossness 2024)
  val_nrt_unmatched_ids   live-feed IDs that are in no annual return (SWS9xxxx): behaviour,
                          location and the nearest annual-return outlet
  val_nrt_offline         monitors offline in every poll: since when, and whether the EA
                          start/stop data still has discharges after that date
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .geo import wgs84_to_bng
from .spillcount import count_1224, merge_touching

log = logging.getLogger(__name__)

VARIANTS = {
    "literal": {},
    "touch_counts": {"touch_counts": True},
    "new_starts_only": {"count_continuations": False},
    "drop_zero": {"min_s": 1},
    "drop_under_1min": {"min_s": 60},
    "drop_under_2min": {"min_s": 120},
    "merge_gap_1min": {"gap_s": 60},
    "merge_gap_15min": {"gap_s": 900},
    "merge_gap_1h": {"gap_s": 3600},
    "clip_to_year": {"clip": True},
}


def count_variant(s, e, year, min_s=0, gap_s=0, clip=False, touch_counts=False,
                  count_continuations=True) -> int:
    s, e = np.asarray(s, float), np.asarray(e, float)
    ok = (e - s) >= min_s
    s, e = s[ok], e[ok]
    if clip:
        lo = pd.Timestamp(f"{year}-01-01", tz="UTC").timestamp()
        hi = pd.Timestamp(f"{year + 1}-01-01", tz="UTC").timestamp()
        s, e = np.clip(s, lo, hi), np.clip(e, lo, hi)
    if gap_s:
        s, e = merge_touching(s, e, gap_s)
    return count_1224(s, e, touch_counts=touch_counts, count_continuations=count_continuations)


def _events(con, where: str = "", params=None) -> pd.DataFrame:
    return con.execute(f"""
        SELECT overflow_id, data_year AS year, epoch(start_utc) AS s, epoch(stop_utc) AS e
        FROM ea_startstop_events
        WHERE overflow_id IS NOT NULL AND start_utc IS NOT NULL AND stop_utc IS NOT NULL {where}
    """, params or []).df()


def count_sensitivity(con) -> pd.DataFrame:
    rec = con.execute("""SELECT overflow_id, year, company_code, site_name_ea, reported_spills,
                                count_literal, count_status
                         FROM fct_reconciliation WHERE count_status IN ('close', 'mismatch')""").df()
    if rec.empty:
        return rec
    ev = _events(con, "AND overflow_id IN (SELECT unnest(?))", [rec["overflow_id"].unique().tolist()])
    groups = {k: g for k, g in ev.groupby(["overflow_id", "year"])}
    rows = []
    for r in rec.itertuples(index=False):
        g = groups.get((r.overflow_id, r.year))
        row = r._asdict()
        if g is None:
            rows.append(row)
            continue
        for name, kw in VARIANTS.items():
            row[name] = count_variant(g["s"], g["e"], r.year, **kw)
        row["variants_matching"] = ",".join(n for n in VARIANTS if row[n] == r.reported_spills) or None
        rows.append(row)
    return pd.DataFrame(rows)


def block_breakdown(con, overflow_id: str, year: int) -> pd.DataFrame:
    """Records and the 12/24 blocks they fall in, for one overflow-year."""
    ev = _events(con, "AND overflow_id = ? AND data_year = ?", [overflow_id, year]).sort_values(["s", "e"])
    _, blocks = count_1224(ev["s"], ev["e"], return_blocks=True)
    rows = []
    for i, b in enumerate(blocks, start=1):
        inside = ev[(ev["s"] < b.block_end) & ((ev["e"] > b.block_start) | ((ev["s"] >= b.block_start) & (ev["s"] < b.block_end)))]
        rows.append({
            "spill_no": i, "seq_start": pd.Timestamp(b.seq_start, unit="s", tz="UTC"),
            "block_start": pd.Timestamp(b.block_start, unit="s", tz="UTC"),
            "block_end": pd.Timestamp(b.block_end, unit="s", tz="UTC"),
            "first_block_of_sequence": b.block_start == b.seq_start,
            "records_touching": len(inside),
            "minutes_in_block": round(float(np.clip(inside["e"], b.block_start, b.block_end).sub(
                np.clip(inside["s"], b.block_start, b.block_end)).sum()) / 60, 1),
            "new_starts_in_block": int(((ev["s"] >= b.block_start) & (ev["s"] < b.block_end)).sum()),
            "shortest_full_record_min": round(float((inside["e"] - inside["s"]).min()) / 60, 1) if len(inside) else None,
        })
    return pd.DataFrame(rows)


def nrt_unmatched_ids(con) -> pd.DataFrame:
    nrt = con.execute("""
        SELECT company_code, overflow_id, count(*) AS polls,
               avg(CASE WHEN status = 1 THEN 1.0 ELSE 0 END) AS share_spilling,
               avg(CASE WHEN status = -1 THEN 1.0 ELSE 0 END) AS share_offline,
               arg_max(status, fetched_at_utc) AS latest_status,
               count(DISTINCT latest_event_start_utc) AS distinct_latest_events,
               min(latest_event_start_utc) AS earliest_latest_event,
               max(latest_event_start_utc) AS newest_latest_event,
               arg_max(latitude, fetched_at_utc) AS latitude, arg_max(longitude, fetched_at_utc) AS longitude,
               arg_max(receiving_water, fetched_at_utc) AS receiving_water
        FROM nrt_snapshot WHERE overflow_id IS NOT NULL GROUP BY ALL""").df()
    ar = con.execute("""SELECT overflow_id, company_code, any_value(site_name_ea) AS site_name_ea,
                               any_value(receiving_water) AS ar_receiving_water,
                               any_value(outlet_easting) AS e, any_value(outlet_northing) AS n
                        FROM ea_annual_return WHERE outlet_easting IS NOT NULL GROUP BY ALL""").df()
    in_ar = set(con.execute("SELECT DISTINCT overflow_id FROM ea_annual_return").df()["overflow_id"])
    in_ss = con.execute("""SELECT overflow_id, count(*) AS ea_startstop_records,
                                  list(DISTINCT data_year ORDER BY data_year) AS ea_years
                           FROM ea_startstop_events WHERE overflow_id IS NOT NULL GROUP BY 1""").df()
    E, N = wgs84_to_bng(nrt["latitude"], nrt["longitude"])
    nrt["easting"], nrt["northing"] = E, N
    out = nrt[~nrt["overflow_id"].isin(in_ar)].copy()
    if out.empty:
        return out
    # nearest annual-return outlet of the same company, and other live-feed IDs at the same spot
    near = []
    for r in out.itertuples(index=False):
        a = ar[ar["company_code"] == r.company_code]
        d = np.hypot(a["e"].to_numpy() - r.easting, a["n"].to_numpy() - r.northing)
        j = int(np.nanargmin(d)) if len(d) and np.isfinite(d).any() else None
        same = nrt[(nrt["company_code"] == r.company_code) & (nrt["overflow_id"] != r.overflow_id)]
        dd = np.hypot(same["easting"].to_numpy() - r.easting, same["northing"].to_numpy() - r.northing)
        near.append({
            "nearest_ar_id": a.iloc[j]["overflow_id"] if j is not None else None,
            "nearest_ar_site": a.iloc[j]["site_name_ea"] if j is not None else None,
            "nearest_ar_receiving_water": a.iloc[j]["ar_receiving_water"] if j is not None else None,
            "nearest_ar_m": round(float(d[j]), 0) if j is not None else None,
            "feed_ids_within_50m": ",".join(same.loc[dd <= 50, "overflow_id"]) or None,
        })
    out = pd.concat([out.reset_index(drop=True), pd.DataFrame(near)], axis=1)
    out = out.merge(in_ss, on="overflow_id", how="left")
    out["ea_startstop_records"] = out["ea_startstop_records"].fillna(0).astype(int)
    return out.sort_values(["company_code", "overflow_id"])


def nrt_location_check(con) -> pd.DataFrame:
    """Distance between where the live feed puts each overflow and the outlet in its latest
    annual return. Large distances mean one of the two locations is wrong (or the ID was reused)."""
    nrt = con.execute("""SELECT company_code, overflow_id, arg_max(latitude, fetched_at_utc) AS lat,
                                arg_max(longitude, fetched_at_utc) AS lon
                         FROM nrt_snapshot WHERE overflow_id IS NOT NULL AND latitude IS NOT NULL
                         GROUP BY ALL""").df()
    ar = con.execute("""SELECT overflow_id, arg_max(site_name_ea, report_year) AS site_name_ea,
                               arg_max(outlet_ngr, report_year) AS outlet_ngr,
                               arg_max(outlet_easting, report_year) AS ar_e, arg_max(outlet_northing, report_year) AS ar_n
                        FROM ea_annual_return WHERE outlet_easting IS NOT NULL GROUP BY 1""").df()
    if nrt.empty or ar.empty:
        return pd.DataFrame()
    nrt["feed_e"], nrt["feed_n"] = wgs84_to_bng(nrt["lat"], nrt["lon"])
    df = nrt.merge(ar, on="overflow_id")
    df["distance_m"] = np.hypot(df["feed_e"] - df["ar_e"], df["feed_n"] - df["ar_n"]).round(0)
    df["band"] = pd.cut(df["distance_m"], [-1, 50, 200, 1000, np.inf], labels=["<50", "50-200", "200-1000", ">1000"]).astype(str)
    return df.sort_values("distance_m", ascending=False)


def nrt_offline(con) -> pd.DataFrame:
    return con.execute("""
        WITH off AS (
            SELECT company_code, overflow_id, polls, latest_status_since AS offline_since,
                   latest_event_start_utc, latest_event_end_utc, in_annual_return
            FROM nrt_monitor_summary WHERE flag_offline_throughout
        ), ea AS (
            SELECT overflow_id, max(stop_utc) AS last_ea_stop, count(*) AS ea_records_2026
            FROM ea_startstop_events WHERE data_year = 2026 GROUP BY 1
        ), cov AS (
            SELECT company_code, max(stop_utc) AS ea_coverage_end FROM ea_startstop_events
            WHERE data_year = 2026 GROUP BY 1
        ), ar AS (
            SELECT overflow_id, arg_max(edm_operation_pct, report_year) AS edm_pct_latest_return,
                   arg_max(edm_reason_lt90, report_year) AS edm_reason_lt90,
                   arg_max(edm_action, report_year) AS edm_action,
                   arg_max(site_name_ea, report_year) AS site_name_ea
            FROM ea_annual_return GROUP BY 1
        )
        SELECT o.*, ar.site_name_ea, date_diff('day', o.offline_since, now()) AS days_offline,
               ea.ea_records_2026, ea.last_ea_stop, c.ea_coverage_end,
               (SELECT count(*) FROM ea_startstop_events e WHERE e.overflow_id = o.overflow_id
                  AND e.start_utc > o.offline_since) AS ea_records_after_offline_since,
               ar.edm_pct_latest_return, ar.edm_reason_lt90, ar.edm_action,
               CASE WHEN o.offline_since > c.ea_coverage_end THEN 'offline_after_ea_coverage'
                    WHEN (SELECT count(*) FROM ea_startstop_events e WHERE e.overflow_id = o.overflow_id
                            AND e.start_utc > o.offline_since) > 0 THEN 'ea_has_discharges_while_feed_offline'
                    ELSE 'consistent_no_ea_discharges_since' END AS check_status
        FROM off o LEFT JOIN ea USING (overflow_id) LEFT JOIN cov c USING (company_code)
        LEFT JOIN ar USING (overflow_id)
        ORDER BY company_code, offline_since""").df()


def long_record_review(con) -> pd.DataFrame:
    if not con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name='fct_long_record_rain'").fetchone()[0]:
        return pd.DataFrame()
    df = con.execute("""
        SELECT l.*, ar.site_name_ea, ar.asset_type, ar.edm_operation_pct,
               ar.high_spill_reason_year, ar.investigation_activity, ar.edm_reason_lt90,
               NULL::VARCHAR AS manual_verdict, NULL::VARCHAR AS manual_notes
        FROM fct_long_record_rain l
        LEFT JOIN ea_annual_return ar ON ar.overflow_id = l.overflow_id
             AND ar.report_year = year(l.start_utc)
        ORDER BY l.days DESC""").df()
    return df


def run(con, cases=(("TWL00123", 2024),)) -> dict[str, pd.DataFrame]:
    out = {"val_long_records": long_record_review(con),
           "val_count_sensitivity": count_sensitivity(con),
           "val_nrt_unmatched_ids": nrt_unmatched_ids(con),
           "val_nrt_location_check": nrt_location_check(con),
           "val_nrt_offline": nrt_offline(con)}
    for oid, yr in cases:
        out[f"val_blocks_{oid}_{yr}"] = block_breakdown(con, oid, yr)
    for name, df in out.items():
        con.execute(f"DROP TABLE IF EXISTS {name}")
        if df is not None and not df.empty:
            con.register("_df", df)
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM _df")
            con.unregister("_df")
        log.info("%-28s %6d rows", name, 0 if df is None else len(df))
    return out
