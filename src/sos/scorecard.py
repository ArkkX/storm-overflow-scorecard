"""Data-quality scorecard: one score per overflow and per company.

Every score is about how far the published data can be TRUSTED, not about how much an
overflow spills. Five components, each 0-100 (NA when there is nothing to test):

  count_agreement     annual-return count and hours vs our 12/24 recount of the EA start/stop data
  completeness        EDM operation % in the return, minus a penalty for malformed records
  live_feed           is the overflow in the company's live feed, is the feed's status consistent
                      with the EA data, and do the feed's events appear in the EA data
  location            distance between the feed's location and the return's outlet
  rain_independence   evidence of spilling that rain does not explain

overall = weighted mean of the available components (weights in DEFAULTS, equal by default).
Company score = mean of its overflows' overall scores.

Every problem found is written to score_flags with the evidence behind it. All flags are
named 'suspect_*': they say the data needs checking, not that a monitor is faulty. Groundwater
and tide-locked outfalls can make a working monitor look like the rain-independence flags; where
the company's own return cites groundwater/infiltration that is shown next to the flag.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

COMPONENTS = ["count_agreement", "completeness", "live_feed", "location", "rain_independence"]

DEFAULTS = {
    "year": 2025,
    "weights": {c: 0.2 for c in COMPONENTS},
    "min_components_for_grade": 3,
    "grades": [[90, "A"], [75, "B"], [60, "C"], [40, "D"], [0, "E"]],
    # count_agreement
    "count_score": {"exact": 100, "variant": 90, "close": 75, "other": 0},
    "count_weight_in_component": 0.7,           # rest is duration agreement
    # completeness
    "record_flag_penalty": 10,                  # per flag: bad durations, duplicates/overlaps
    "low_edm_pct": 90,                          # EA's own reporting threshold
    # location (metres)
    "location_bands": [[50, 100], [200, 75], [1000, 40]],   # else 0
    "location_flag_m": 200,
    "id_match_m": 50,                           # unmatched feed ID this close to an outlet = likely alias
    "id_mismatch_score": 50,                    # live_feed score when the overflow is only there under another ID
    # missing from the feed scores 0 only if the EA data shows discharges after the score year
    "missing_feed_needs_later_discharges": True,
    # rain independence
    "min_starts": 10,                           # fewer spill starts: too little to judge
    "excess_p": 0.001, "excess_ratio": 2.0,     # Poisson tail and observed/expected ratio
    "dry_p": 0.001, "min_dry_starts": 3,
}


def _has(con, name: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?",
                            [name]).fetchone()[0])


def _df(con, name: str, sql: str, params=None) -> pd.DataFrame:
    return con.execute(sql, params or []).df() if _has(con, name) else pd.DataFrame()


def grade(score, n_components, cfg) -> str:
    if pd.isna(score) or n_components < cfg["min_components_for_grade"]:
        return "not graded"
    for lo, g in cfg["grades"]:
        if score >= lo:
            return g
    return cfg["grades"][-1][1]


def location_score(d, bands) -> float:
    if pd.isna(d):
        return np.nan
    for hi, sc in bands:
        if d < hi:
            return float(sc)
    return 0.0


def _fmt(x, nd=1):
    return "?" if pd.isna(x) else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


# ------------------------------------------------------------------ components
def count_component(rec: pd.DataFrame, sens: pd.DataFrame, cfg) -> tuple[pd.DataFrame, list]:
    cs = cfg["count_score"]
    var = {}
    if not sens.empty and "variants_matching" in sens:
        var = sens.set_index(["overflow_id", "year"])["variants_matching"].dropna().to_dict()
    rows, flags = [], []
    for r in rec.itertuples(index=False):
        v = var.get((r.overflow_id, r.year))
        st = r.count_status
        if st == "exact":
            c = cs["exact"]
        elif st in ("close", "mismatch") and v:
            c = cs["variant"]
        elif st == "close":
            c = cs["close"]
        elif st == "no_data_either_side":
            c = np.nan
        else:
            c = cs["other"]
        d = {"match": 100.0, "match_union": 100.0, "mismatch": 0.0}.get(r.duration_status, np.nan)
        w = cfg["count_weight_in_component"]
        score = c if pd.isna(d) else (d if pd.isna(c) else w * c + (1 - w) * d)
        rows.append({"overflow_id": r.overflow_id, "count_agreement": score,
                     "count_status": st, "count_variant_matching": v, "duration_status": r.duration_status})
        if st not in ("exact", "no_data_either_side"):
            flags.append((r.overflow_id, "count_agreement", "suspect_count_disagrees",
                          f"{r.year} return reports {_fmt(r.reported_spills)} spills; 12/24 recount of the EA "
                          f"start/stop records gives {r.count_literal} ({st})"
                          + (f"; reproduced by rule variant(s): {v}" if v else "; no tested rule variant reproduces it")))
        if r.duration_status == "mismatch":
            flags.append((r.overflow_id, "count_agreement", "suspect_duration_disagrees",
                          f"{r.year} return reports {_fmt(r.reported_hours)} h; EA records sum to {_fmt(r.sum_hours)} h "
                          f"(union {_fmt(r.union_hours)} h)"))
    return pd.DataFrame(rows), flags


def completeness_component(rec: pd.DataFrame, mon: pd.DataFrame, cfg) -> tuple[pd.DataFrame, list]:
    m = mon.set_index("overflow_id") if not mon.empty else pd.DataFrame()
    rows, flags = [], []
    for r in rec.itertuples(index=False):
        pct = r.edm_operation_pct
        bad = dup = False
        if r.overflow_id in m.index:
            mr = m.loc[r.overflow_id]
            bad, dup = bool(mr["flag_bad_duration"]), bool(mr["flag_dup_or_overlap"])
            if bad:
                flags.append((r.overflow_id, "completeness", "suspect_malformed_records",
                              f"{int(mr['n_zero'])} zero-length and {int(mr['n_negative'])} negative-length records in {r.year}"))
            if dup:
                flags.append((r.overflow_id, "completeness", "suspect_duplicate_records",
                              f"{int(mr['n_duplicate_extra'])} duplicate and {int(mr['n_overlapping'])} overlapping records in {r.year}"))
        score = np.nan if pd.isna(pct) else max(0.0, min(100.0, float(pct)) - cfg["record_flag_penalty"] * (bad + dup))
        if not pd.isna(pct) and pct < cfg["low_edm_pct"]:
            flags.append((r.overflow_id, "completeness", "suspect_low_monitor_uptime",
                          f"return gives EDM operation {pct:.1f}% in {r.year} (below the EA's {cfg['low_edm_pct']}% threshold)"
                          + (f"; company reason: {r.edm_reason_lt90}" if isinstance(r.edm_reason_lt90, str) and r.edm_reason_lt90.strip() else "")))
        rows.append({"overflow_id": r.overflow_id, "completeness": score, "edm_operation_pct": pct})
    return pd.DataFrame(rows), flags


def live_feed_component(ids: pd.DataFrame, nrt: pd.DataFrame, off: pd.DataFrame, lat: pd.DataFrame,
                        loc: pd.DataFrame, cfg, unm: pd.DataFrame | None = None,
                        active: dict | None = None) -> tuple[pd.DataFrame, list]:
    """active: {(company, overflow): latest EA discharge start after the score year}. None = treat every
    overflow as active (the 8 Dec 2026 rule: missing from the feed always scores 0)."""
    polled = set(nrt["company_code"]) if not nrt.empty else set()
    first_poll = (f"{pd.to_datetime(nrt['first_poll']).min():%d %b %Y}"
                  if not nrt.empty and "first_poll" in nrt else "the poller started")
    # Keyed on (company, overflow): a feed can carry another company's IDs.
    K = ["company_code", "overflow_id"]
    n = nrt.set_index(K) if not nrt.empty else pd.DataFrame()
    o = off.set_index(K)["check_status"].to_dict() if not off.empty else {}
    if not lat.empty:
        t = lat[lat["check_status"].isin(["found_in_ea", "missing_from_ea"])]
        ev = t.groupby(K)["check_status"].agg(
            found=lambda s: int((s == "found_in_ea").sum()), tested="count")
    else:
        ev = pd.DataFrame(columns=["found", "tested"], index=pd.MultiIndex.from_tuples([], names=K))
    lc = loc.set_index(K)[["distance_m", "band"]] if not loc.empty else pd.DataFrame()
    # Feed IDs in no return that sit within id_match_m of a returned outlet: probably this overflow
    # under another ID (e.g. SWS9xxxx), so "missing" is an ID problem rather than no feed.
    alias = {}
    if unm is not None and not unm.empty:
        u = unm[unm["nearest_ar_m"] <= cfg["id_match_m"]]
        for x in u.itertuples(index=False):
            alias.setdefault((x.company_code, x.nearest_ar_id), []).append((x.overflow_id, x.nearest_ar_m))
    rows, flags = [], []
    for r in ids.itertuples(index=False):
        oid, key = r.overflow_id, (r.company_code, r.overflow_id)
        row = {"overflow_id": oid, "in_live_feed": None, "live_feed": np.nan, "location": np.nan,
               "feed_events_tested": 0, "feed_events_found_in_ea": 0, "feed_distance_m": np.nan}
        if r.company_code not in polled:
            rows.append(row)
            continue
        if key not in n.index and key in alias:
            al = ", ".join(f"{a} ({m:.0f} m)" for a, m in alias[key])
            row.update(in_live_feed=False, live_feed=float(cfg["id_mismatch_score"]), feed_alias_ids=al)
            flags.append((oid, "live_feed", "suspect_feed_uses_different_id",
                          f"not in {r.company_code}'s live feed under this ID, but feed ID(s) {al} that are in no annual "
                          "return sit at this outlet"))
            rows.append(row)
            continue
        if key not in n.index:
            # The feed has only been polled since the poller started (December 2026), long after the
            # score year. Absence today is evidence about the score year only if the overflow is
            # still operating: the EA start/stop data shows it discharging after the score year.
            # Otherwise it may have been closed or renamed since, so the check is not assessable.
            since = None if active is None else active.get(key)
            row["in_live_feed"] = False
            if active is None or since is not None:
                row["live_feed"] = 0.0
                ev_txt = "" if since is None else f"; the EA start/stop data shows it still discharging after {cfg['year']} (latest start {since:%Y-%m-%d})"
                flags.append((oid, "live_feed", "suspect_missing_from_live_feed",
                              f"in the {cfg['year']} annual return but never seen in {r.company_code}'s live feed "
                              f"(polled since {first_poll}){ev_txt}"))
            else:
                flags.append((oid, "live_feed", "suspect_missing_from_live_feed_not_scored",
                              f"in the {cfg['year']} annual return but never seen in {r.company_code}'s live feed "
                              f"(polled since {first_poll}). Not scored: the EA data has no discharges after "
                              f"{cfg['year']}, so it may have closed or changed ID since"))
            rows.append(row)
            continue
        row["in_live_feed"] = True
        parts = [100.0]
        nr = n.loc[key]
        if bool(nr["flag_offline_throughout"]):
            st = o.get(key)
            if st == "ea_has_discharges_while_feed_offline":
                parts.append(0.0)
                flags.append((oid, "live_feed", "suspect_feed_offline_while_discharging",
                              f"feed shows 'offline' in all {int(nr['polls'])} polls since {nr['latest_status_since']:%Y-%m-%d}, "
                              "but the EA start/stop data has discharges after that date"))
            else:
                parts.append(50.0)
                flags.append((oid, "live_feed", "suspect_feed_offline",
                              f"feed shows 'offline' in all {int(nr['polls'])} polls since {nr['latest_status_since']:%Y-%m-%d}"))
        else:
            parts.append(100.0)
        if key in ev.index and ev.loc[key, "tested"] > 0:
            f, tt = int(ev.loc[key, "found"]), int(ev.loc[key, "tested"])
            parts.append(100.0 * f / tt)
            row.update(feed_events_tested=tt, feed_events_found_in_ea=f)
            if f < tt:
                flags.append((oid, "live_feed", "suspect_feed_event_not_in_ea",
                              f"{tt - f} of {tt} events reported by the live feed (within EA coverage) have no matching "
                              "EA start/stop record within 30 minutes"))
        row["live_feed"] = float(np.mean(parts))
        if key in lc.index:
            dist = float(lc.loc[key, "distance_m"])
            row["feed_distance_m"] = dist
            row["location"] = location_score(dist, cfg["location_bands"])
            if dist >= cfg["location_flag_m"]:
                flags.append((oid, "location", "suspect_location_mismatch",
                              f"live feed places the overflow {dist:,.0f} m from the outlet grid reference in the annual return"))
        rows.append(row)
    return pd.DataFrame(rows), flags


def rain_component(ids: pd.DataFrame, resp: pd.DataFrame, lr: pd.DataFrame, gw_ids: set, cfg) -> tuple[pd.DataFrame, list]:
    """Rain evidence from the score year AND every later data year (e.g. 2025 and 2026 YTD): the
    annual return can only be checked to 2025, but start/stop and rain data run later, and a
    monitor that goes wrong in 2026 should not keep an A. Evidence text names the year."""
    rs = {k: g.sort_values("year") for k, g in resp.groupby("overflow_id")} if not resp.empty else {}
    lrd = {}
    if not lr.empty:
        y = pd.to_datetime(lr["start_utc"], utc=True).dt.year
        sel = lr[(y >= cfg["year"]) & lr["rain_reading"].astype(str).str.startswith("suspect_")]
        for r in sel.itertuples(index=False):
            lrd.setdefault(r.overflow_id, []).append(r)
    rows, flags = [], []
    for r in ids.itertuples(index=False):
        oid = r.overflow_id
        f = []
        gw = oid in gw_ids
        note = " [company's stated reason for high spills cites groundwater/infiltration: may explain this]" if gw else ""
        n_starts = np.nan
        judged = False
        for x in (rs[oid].to_dict("records") if oid in rs else []):
            yx = int(x["year"])
            ns = x["spill_start_days"]
            n_starts = ns if pd.isna(n_starts) else n_starts + ns
            judged |= ns >= cfg["min_starts"]
            rfo = x.get("rate_from_other_years")
            rfo = bool(rfo) if pd.notna(rfo) else False
            if rfo and ns >= cfg["min_starts"] and x["p_excess_starts"] < cfg["excess_p"] and \
                    x["obs_over_exp"] >= cfg["excess_ratio"]:
                f.append(("suspect_excess_spill_starts",
                          f"{yx}: {int(ns)} spill starts vs {x['expected_starts']:.1f} expected from rainfall "
                          f"and this overflow's other years ({x['obs_over_exp']:.1f}x, Poisson p={x['p_excess_starts']:.1e})"))
            if (x.get("observed_dry_starts") or 0) >= cfg["min_dry_starts"] and \
                    (x.get("p_excess_dry_starts") if pd.notna(x.get("p_excess_dry_starts")) else 1) < cfg["dry_p"]:
                f.append(("suspect_dry_day_spill_starts",
                          f"{yx}: {int(x['observed_dry_starts'])} spill starts on dry days (EA definition, <=0.25 mm that day and the day before) "
                          f"vs {x['expected_dry_starts']:.1f} expected (Poisson p={x['p_excess_dry_starts']:.1e})"))
            if x["response_type"] == "rain_decoupled":
                f.append(("suspect_rain_decoupled",
                          f"{yx}: spill starts barely track rain: AUC {x['auc_storm_2d']:.2f} for 2-day rain and "
                          f"{x['auc_antecedent_30d']:.2f} for 30-day rain (0.5 = no relationship)"))
        for lrr in lrd.get(oid, []):
            f.append(("suspect_long_discharge_in_dry_weather",
                      f"{lrr.days:.1f}-day discharge from {lrr.start_utc:%Y-%m-%d}: {lrr.rain_reading.replace('_', ' ')}"
                      + (f"; longest dry run {int(lrr.longest_dry_run_days)} days" if pd.notna(lrr.longest_dry_run_days) else "")))
        judged = judged or bool(f)
        score = np.nan if not judged else (100.0 if not f else 50.0 if len(f) == 1 else 0.0)
        for name, ev in f:
            flags.append((oid, "rain_independence", name, ev + note))
        rows.append({"overflow_id": oid, "rain_independence": score, "spill_starts": n_starts,
                     "company_cites_groundwater": gw})
    return pd.DataFrame(rows), flags


# ------------------------------------------------------------------ entry point
def build(con, cfg: dict | None = None) -> dict[str, pd.DataFrame]:
    cfg = {**DEFAULTS, **(cfg or {})}
    yr = int(cfg["year"])
    rec = _df(con, "fct_reconciliation", """
        SELECT * FROM fct_reconciliation WHERE year = ? AND in_annual_return ORDER BY overflow_id""", [yr])
    if rec.empty:
        log.warning("no reconciliation rows for %s: run `sos analyse` first", yr)
        return {}
    ids = rec[["overflow_id", "company_code", "site_name_ea"]].drop_duplicates("overflow_id")
    sens = _df(con, "val_count_sensitivity", "SELECT * FROM val_count_sensitivity WHERE year = ?", [yr])
    mon = _df(con, "fct_monitor_flags", "SELECT * FROM fct_monitor_flags WHERE year = ?", [yr])
    nrt = _df(con, "nrt_monitor_summary", "SELECT * FROM nrt_monitor_summary")
    off = _df(con, "val_nrt_offline", "SELECT company_code, overflow_id, check_status FROM val_nrt_offline")
    lat = _df(con, "nrt_latest_event_check", "SELECT company_code, overflow_id, check_status FROM nrt_latest_event_check")
    unm = _df(con, "val_nrt_unmatched_ids", "SELECT company_code, overflow_id, nearest_ar_id, nearest_ar_m FROM val_nrt_unmatched_ids")
    loc = _df(con, "val_nrt_location_check", "SELECT company_code, overflow_id, distance_m, band FROM val_nrt_location_check")
    active = None
    if cfg.get("missing_feed_needs_later_discharges", True) and _has(con, "ea_startstop_events"):
        a = con.execute("""SELECT company_code, overflow_id, max(start_utc) AS last_start FROM ea_startstop_events
                           WHERE year(start_utc) > ? AND duration_s > 0 GROUP BY 1, 2""", [yr]).df()
        active = {(x.company_code, x.overflow_id): x.last_start for x in a.itertuples(index=False)}
    resp = _df(con, "fct_rain_response", "SELECT * FROM fct_rain_response WHERE year >= ?", [yr])
    lr = _df(con, "fct_long_record_rain", "SELECT * FROM fct_long_record_rain")
    # Groundwater context: only where the company gives groundwater/infiltration as a REASON for
    # high spill counts. Investigation/improvement text mentions infiltration work routinely, so
    # it is not used here (it made the note appear on most flags).
    gw_ids = set()
    if _has(con, "ea_annual_return"):
        from .rainmodel import GW
        txt = con.execute("""SELECT overflow_id, concat_ws(' ', high_spill_reason_year, high_spill_reason_lta) AS t
                             FROM ea_annual_return""").df()
        gw_ids |= set(txt.loc[txt["t"].fillna("").str.contains(GW), "overflow_id"])

    flags = []
    parts = []
    for fn, args, kw in [(count_component, (rec, sens), {}), (completeness_component, (rec, mon), {}),
                         (live_feed_component, (ids, nrt, off, lat, loc), {"unm": unm, "active": active}),
                         (rain_component, (ids, resp, lr, gw_ids), {})]:
        df, fl = fn(*args, cfg, **kw)
        parts.append(df)
        flags += fl
    ov = ids.copy()
    for p in parts:
        ov = ov.merge(p, on="overflow_id", how="left")
    w = pd.Series(cfg["weights"])[COMPONENTS]
    vals = ov[COMPONENTS].astype(float)
    avail = vals.notna()
    ov["components_scored"] = avail.sum(axis=1)
    ov["overall"] = (vals.fillna(0) * w).sum(axis=1) / (avail * w).sum(axis=1).replace(0, np.nan)
    ov["grade"] = [grade(s, k, cfg) for s, k in zip(ov["overall"], ov["components_scored"])]
    fl = pd.DataFrame(flags, columns=["overflow_id", "component", "flag", "evidence"])
    nflags = fl.groupby("overflow_id").size()
    ov["suspect_flags"] = ov["overflow_id"].map(nflags).fillna(0).astype(int)
    ov.insert(0, "score_year", yr)
    ov = ov.sort_values(["company_code", "overall", "overflow_id"])
    fl = fl.merge(ids, on="overflow_id", how="left")[["company_code", "overflow_id", "site_name_ea",
                                                      "component", "flag", "evidence"]]
    fl.insert(0, "score_year", yr)

    # company level
    comp = ov.groupby("company_code").agg(
        overflows=("overflow_id", "count"), score=("overall", "mean"),
        **{f"{c}_mean": (c, "mean") for c in COMPONENTS},
        **{f"{c}_scored": (c, "count") for c in COMPONENTS},
        overflows_with_flags=("suspect_flags", lambda s: int((s > 0).sum())),
        suspect_flags=("suspect_flags", "sum")).reset_index()
    for g in ["A", "B", "C", "D", "E", "not graded"]:
        comp[f"grade_{g.replace(' ', '_')}"] = comp["company_code"].map(
            ov[ov["grade"] == g].groupby("company_code").size()).fillna(0).astype(int)
    # data outside the per-overflow view: feed IDs in no return, EA records with no return row
    if not nrt.empty:
        comp["feed_ids_not_in_any_return"] = comp["company_code"].map(
            nrt[~nrt["in_annual_return"]].groupby("company_code").size()).fillna(0).astype(int)
    extra = _df(con, "fct_reconciliation", """SELECT company_code, count(*) AS n FROM fct_reconciliation
                   WHERE year = ? AND NOT in_annual_return GROUP BY 1""", [yr])
    comp["ea_records_without_return_row"] = comp["company_code"].map(
        extra.set_index("company_code")["n"] if not extra.empty else {}).fillna(0).astype(int)
    comp["grade"] = [grade(s, 5, cfg) for s in comp["score"]]
    comp.insert(0, "score_year", yr)
    fs = fl.groupby(["company_code", "component", "flag"]).size().rename("overflows").reset_index() \
        if not fl.empty else pd.DataFrame()
    return {"score_overflow": ov, "score_flags": fl, "score_company": comp, "score_flag_summary": fs}


def run(con, cfg: dict | None = None) -> dict[str, pd.DataFrame]:
    out = build(con, cfg)
    for name, df in out.items():
        con.execute(f"DROP TABLE IF EXISTS {name}")
        if df is not None and not df.empty:
            con.register("_df", df)
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM _df")
            con.unregister("_df")
        log.info("%-22s %6d rows", name, 0 if df is None else len(df))
    return out


# ------------------------------------------------------------------ dashboard snapshot
DASHBOARD_TABLES = {
    "score_overflow": "SELECT * FROM score_overflow",
    "score_flags": "SELECT * FROM score_flags",
    "score_company": "SELECT * FROM score_company",
    "score_flag_summary": "SELECT * FROM score_flag_summary",
    "fct_rain_model_score": "SELECT * FROM fct_rain_model_score",
    "fct_rain_response": "SELECT * FROM fct_rain_response",
    "fct_long_record_rain": "SELECT * FROM fct_long_record_rain",
    "fct_reconciliation": """SELECT year, overflow_id, company_code, site_name_ea, reported_spills, count_literal,
                                    reported_hours, sum_hours, count_status, duration_status, edm_operation_pct
                             FROM fct_reconciliation WHERE in_annual_return""",
    # one row per overflow per water day: rain and spill behaviour, for the drill-down charts
    "fct_overflow_day": """SELECT overflow_id, company_code, year, wday, r0 AS rain_mm, spill_start, spilling,
                                  ongoing_at_start, dry_day FROM fct_overflow_day""",
    "nrt_monitor_summary": """SELECT company_code, overflow_id, polls, first_poll, last_poll, share_offline,
                                     share_spilling, latest_status, latest_status_since FROM nrt_monitor_summary""",
}


def export_dashboard(con, out_dir) -> dict[str, int]:
    """Write the tables the dashboard reads to Parquet, so the app never opens the live DuckDB
    file (the 15-minute poller writes to it and DuckDB allows one writer process)."""
    import json
    from datetime import datetime, timezone
    from pathlib import Path
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    n = {}
    for name, sql in DASHBOARD_TABLES.items():
        base = sql.split("FROM")[-1].split()[0]
        if not _has(con, base):
            continue
        p = (out_dir / f"{name}.parquet").as_posix()
        con.execute(f"COPY ({sql}) TO '{p}' (FORMAT PARQUET)")
        n[name] = con.execute(f"SELECT count(*) FROM '{p}'").fetchone()[0]
    meta = {"built_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "score_year": int(con.execute("SELECT max(score_year) FROM score_overflow").fetchone()[0]),
            "rows": n}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    log.info("dashboard snapshot: %d tables -> %s", len(n), out_dir)
    return n
