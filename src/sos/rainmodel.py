"""Day 3: spill vs rainfall.

Three outputs, all at the resolution of the EA Hydrology daily gauge totals (09:00-09:00
"water days"), at the nearest linked gauge with usable data (rank 1, falling back to 2 and 3):

  fct_overflow_day      one row per overflow per water day: rain features, whether a
                        discharge started / was ongoing, dry-day flag (EA 0.25 mm definition)
  fct_rain_response     per overflow: spill starts, dry-day starts, how well rainfall ranks
                        spill-start days (AUC), and a pooled logistic model's observed/expected
  fct_long_record_rain  every discharge of 7+ days with the rainfall evidence around it and a
                        heuristic reading: plausible storm / plausible groundwater / suspect

The heuristics are screening rules for the Day 4 manual review, not verdicts. Daily totals
cannot resolve whether rain fell before or after a discharge started within the same day.
"""
from __future__ import annotations

import logging
import re

import numpy as np
import pandas as pd

from .spillcount import merge_touching

log = logging.getLogger(__name__)
DAY = 86400.0
FEATURES = ["l_r0", "l_r1", "l_a7", "l_a30", "winter"]


# ------------------------------------------------------------------ helpers
def auc(score: np.ndarray, label: np.ndarray) -> float:
    """Mann-Whitney AUC with tie correction; NaN if either class is empty."""
    ok = ~np.isnan(score)
    score, label = score[ok], label[ok].astype(bool)
    n1, n0 = label.sum(), (~label).sum()
    if n1 == 0 or n0 == 0:
        return float("nan")
    ranks = pd.Series(score).rank(method="average").to_numpy()
    return float((ranks[label].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 1e-3, iters: int = 50) -> np.ndarray:
    """Plain IRLS logistic regression with a tiny ridge for stability. X includes intercept."""
    w = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-np.clip(X @ w, -30, 30)))
        W = p * (1 - p)
        H = X.T @ (X * W[:, None]) + l2 * np.eye(X.shape[1])
        step = np.linalg.solve(H, X.T @ (y - p) - l2 * w)
        w += step
        if np.abs(step).max() < 1e-8:
            break
    return w


def predict(X: np.ndarray, w: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(X @ w, -30, 30)))


# ------------------------------------------------------------------ inputs
def overflow_daily_rain(con, cfg: dict) -> pd.DataFrame:
    """Daily gauge rain per overflow, best-ranked gauge with a usable value that day."""
    shift_h = 0 if cfg.get("label_is_period_start", True) else -24
    df = con.execute("""
        SELECT l.overflow_id, l.rank, l.distance_m, r.datetime_utc, r.value_mm
        FROM overflow_rain_station l
        JOIN rain_station s USING (station_id)
        JOIN rain_reading r ON r.measure_id = s.measure_daily
        WHERE r.value_mm IS NOT NULL AND r.value_mm >= 0
          AND coalesce(r.quality, '') NOT IN (SELECT unnest(?))
    """, [list(cfg.get("exclude_quality", ["Suspect", "Missing"]))]).df()
    if df.empty:
        return pd.DataFrame(columns=["overflow_id", "wday", "rain_mm", "gauge_rank"])
    start = pd.to_datetime(df["datetime_utc"], utc=True) + pd.Timedelta(hours=shift_h)
    df["wday"] = (start - pd.Timedelta(hours=cfg.get("day_start_hour_utc", 9))).dt.tz_localize(None).dt.normalize()
    df = df.sort_values(["overflow_id", "wday", "rank"]).drop_duplicates(["overflow_id", "wday"])
    return df.rename(columns={"value_mm": "rain_mm", "rank": "gauge_rank"})[
        ["overflow_id", "wday", "rain_mm", "gauge_rank"]]


def merged_discharges(con) -> pd.DataFrame:
    ev = con.execute("""
        SELECT overflow_id, any_value(company_code) AS company_code,
               list(epoch(start_utc) ORDER BY start_utc) AS s, list(epoch(stop_utc) ORDER BY start_utc) AS e,
               list(DISTINCT data_year) AS years
        FROM ea_startstop_events
        WHERE overflow_id IS NOT NULL AND start_utc IS NOT NULL AND stop_utc IS NOT NULL
          AND stop_utc >= start_utc
        GROUP BY overflow_id
    """).df()
    return ev


def coverage_end(con) -> dict[str, float]:
    rows = con.execute("""SELECT company_code, epoch(max(stop_utc)) FROM ea_startstop_events
                          WHERE data_year = (SELECT max(data_year) FROM ea_startstop_events)
                          GROUP BY 1""").fetchall()
    return {c: float(t) for c, t in rows}


# ------------------------------------------------------------------ the day panel
def build_overflow_days(ev: pd.DataFrame, rain: pd.DataFrame, cov_end: dict, cfg: dict) -> pd.DataFrame:
    thr = cfg.get("dry_threshold_mm", 0.25)
    h0 = cfg.get("day_start_hour_utc", 9) * 3600.0
    rain_by = {k: g.set_index("wday")["rain_mm"] for k, g in rain.groupby("overflow_id")}
    frames = []
    for r in ev.itertuples(index=False):
        if r.overflow_id not in rain_by:
            continue
        s, e = merge_touching(np.asarray(r.s, float), np.asarray(r.e, float))
        years = sorted(int(y) for y in r.years)
        end = cov_end.get(r.company_code, max(e))
        days = pd.date_range(f"{years[0]}-01-01", pd.Timestamp(end, unit="s").normalize(), freq="D")
        days = days[days.year.isin(years)]          # only years the overflow reported records
        if days.empty:
            continue
        T = ((days - pd.Timestamp("1970-01-01")) // pd.Timedelta(seconds=1)).to_numpy(float) + h0  # water-day start, epoch s
        T1 = T + DAY
        idx = np.searchsorted(s, T, side="left") - 1
        ongoing = (idx >= 0) & (e[np.clip(idx, 0, None)] > T)
        n_start = np.searchsorted(s, T1, side="left") - np.searchsorted(s, T, side="left")
        # rain features from the full daily series (so lags reach back before the first day)
        full = rain_by[r.overflow_id]
        rng = pd.date_range(min(full.index.min(), days[0]) - pd.Timedelta(days=40), days[-1], freq="D")
        x = full.reindex(rng)
        f = pd.DataFrame({
            "r0": x, "r1": x.shift(1),
            "a7": x.shift(2).rolling(6, min_periods=5).sum(),
            "a30": x.shift(8).rolling(30, min_periods=24).sum(),
            "a90": x.shift(8).rolling(90, min_periods=72).sum(),   # groundwater responds to months
        }).reindex(days)
        d = pd.DataFrame({
            "overflow_id": r.overflow_id, "company_code": r.company_code, "wday": days,
            "year": days.year, "month": days.month,
            "ongoing_at_start": ongoing, "n_starts": n_start,
        })
        d = pd.concat([d.reset_index(drop=True), f.reset_index(drop=True)], axis=1)
        frames.append(d)
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    df["spill_start"] = df["n_starts"] > 0
    df["spilling"] = df["spill_start"] | df["ongoing_at_start"]
    dry = ((df["r0"] <= thr) & (df["r1"] <= thr)).astype("boolean")
    dry[df["r0"].isna() | df["r1"].isna()] = pd.NA
    df["dry_day"] = dry
    df["winter"] = df["month"].isin([10, 11, 12, 1, 2, 3]).astype(float)
    for c in ["r0", "r1", "a7", "a30"]:
        df["l_" + c] = np.log1p(df[c])
    # each overflow's own a30 percentile (is this a wet spell *for this gauge*?)
    df["a30_pct"] = df.groupby("overflow_id")["a30"].rank(pct=True)
    df["a90_pct"] = df.groupby("overflow_id")["a90"].rank(pct=True)
    return df


# ------------------------------------------------------------------ per-overflow response
def rain_response(days: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    min_n = cfg.get("min_spill_starts_for_auc", 10)
    risk = days[~days["ongoing_at_start"]]
    rows = []
    for (oid, comp, year), g in risk.groupby(["overflow_id", "company_code", "year"]):
        y = g["spill_start"].to_numpy()
        have = g["r0"].notna() & g["r1"].notna()
        rows.append({
            "overflow_id": oid, "company_code": comp, "year": int(year),
            "days_at_risk": int(len(g)), "rain_coverage": float(have.mean()),
            "spill_start_days": int(y.sum()),
            "dry_day_starts": int((g["spill_start"] & g["dry_day"].fillna(False)).sum()),
            "starts_with_rain_data": int((g["spill_start"] & have).sum()),
            "auc_storm_2d": auc((g["r0"] + g["r1"]).to_numpy(float), y) if y.sum() >= min_n else np.nan,
            "auc_antecedent_30d": auc(g["a30"].to_numpy(float), y) if y.sum() >= min_n else np.nan,
        })
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out["dry_start_share"] = out["dry_day_starts"] / out["starts_with_rain_data"].replace(0, np.nan)
    a, b = out["auc_storm_2d"], out["auc_antecedent_30d"]
    out["response_type"] = np.select(
        [a.isna(), a >= 0.75, (b >= 0.70) & (a < 0.75), (a < 0.65) & (b < 0.65)],
        ["too_few_spills", "storm_responsive", "antecedent_wetness_driven", "rain_decoupled"],
        "weakly_rain_linked")
    return out


def _base_logit(tr: pd.DataFrame) -> pd.Series:
    rate = tr.groupby("overflow_id")["spill_start"].agg(["sum", "count"])
    return np.log((rate["sum"] + 0.5) / (rate["count"] - rate["sum"] + 0.5))


def _shift_to_total(logit: np.ndarray, target: float) -> float:
    """Intercept shift d so that sum(sigmoid(logit + d)) == target (calibration-in-the-large)."""
    if target <= 0 or len(logit) == 0:
        return 0.0
    lo, hi = -10.0, 10.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if (1 / (1 + np.exp(-np.clip(logit + mid, -30, 30)))).sum() > target:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def poisson_upper(k, lam) -> np.ndarray:
    """P(X >= k) for X ~ Poisson(lam), elementwise; 1.0 where k <= 0."""
    from math import exp, lgamma, log
    out = []
    for kk, ll in zip(np.atleast_1d(k), np.atleast_1d(lam)):
        kk = int(kk)
        if kk <= 0 or not np.isfinite(ll):
            out.append(1.0)
            continue
        if ll <= 0:
            out.append(0.0)
            continue
        cdf = sum(exp(-ll + i * log(ll) - lgamma(i + 1)) for i in range(kk))
        out.append(max(0.0, 1.0 - cdf))
    return np.array(out)


FEATURES_V2 = FEATURES + ["l_a90"]


def pooled_model(days: pd.DataFrame, train_year: int = 2024):
    """P(spill starts on a water day | not already spilling), per company.

    Three variants, all reported in fct_rain_model_score so the choice is visible:
      A_train2024   original Day 3 model: 2024 only, overflow rate from 2024
      B_loyo        leave-one-year-out: each year is predicted by a model (and overflow rates)
                    fitted on the OTHER years; adds 90-day rain (groundwater storage)
      C_loyo_recal  B with one intercept shift per company-year so total expected = observed
                    (calibration-in-the-large). Ranking (AUC) is unchanged; it removes the
                    year-level drift so per-overflow observed/expected compares like with like.
    Per-overflow expectations (and dry-day expectations) come from C."""
    days = days.copy()
    if "l_a90" not in days:
        days["l_a90"] = np.log1p(days["a90"]) if "a90" in days else np.nan
    risk = days[~days["ongoing_at_start"]].dropna(subset=FEATURES_V2).copy()
    coefs, scores, preds = [], [], []
    for comp, g in risk.groupby("company_code"):
        y_all = g["spill_start"].to_numpy(float)
        # ---- A: original
        tr = g[g["year"] == train_year]
        if len(tr) and tr["spill_start"].sum():
            ga = g[g["overflow_id"].isin(tr["overflow_id"])].copy()
            ga["base_logit"] = ga["overflow_id"].map(_base_logit(tr))
            cols = FEATURES + ["base_logit"]
            X = np.column_stack([np.ones(len(ga)), ga[cols].to_numpy(float)])
            y = ga["spill_start"].to_numpy(float)
            trm = (ga["year"] == train_year).to_numpy()
            w = fit_logistic(X[trm], y[trm])
            pa = predict(X, w)
            for yr in sorted(ga["year"].unique()):
                m = (ga["year"] == yr).to_numpy()
                scores.append({"variant": "A_train2024", "company_code": comp, "year": int(yr),
                               "in_sample": yr == train_year, "days": int(m.sum()), "starts": int(y[m].sum()),
                               "auc": auc(pa[m], y[m]), "expected_starts": float(pa[m].sum())})
            coefs.append({"variant": "A_train2024", "company_code": comp, "held_out_year": None,
                          **{f"coef_{c}": float(v) for c, v in zip(["intercept"] + cols, w)}})
        # ---- B and C: leave one year out
        cols = FEATURES_V2 + ["base_logit"]
        for yr in sorted(g["year"].unique()):
            tr, te = g[g["year"] != yr].copy(), g[g["year"] == yr].copy()
            if tr.empty or te.empty or tr["spill_start"].sum() == 0:
                continue
            tr["base_logit"] = tr["overflow_id"].map(_base_logit(tr))
            base = _base_logit(tr)
            fallback = float(np.log((tr["spill_start"].sum() + 0.5) / (len(tr) - tr["spill_start"].sum() + 0.5)))
            te["rate_from_other_years"] = te["overflow_id"].isin(base.index)
            te["base_logit"] = te["overflow_id"].map(base).fillna(fallback)
            Xtr = np.column_stack([np.ones(len(tr)), tr[cols].to_numpy(float)])
            w = fit_logistic(Xtr, tr["spill_start"].to_numpy(float))
            Xte = np.column_stack([np.ones(len(te)), te[cols].to_numpy(float)])
            lg = Xte @ w
            y = te["spill_start"].to_numpy(float)
            pb = 1 / (1 + np.exp(-np.clip(lg, -30, 30)))
            d = _shift_to_total(lg, y.sum())
            pc = 1 / (1 + np.exp(-np.clip(lg + d, -30, 30)))
            for name, pp in [("B_loyo", pb), ("C_loyo_recal", pc)]:
                scores.append({"variant": name, "company_code": comp, "year": int(yr), "in_sample": False,
                               "days": int(len(te)), "starts": int(y.sum()), "auc": auc(pp, y),
                               "expected_starts": float(pp.sum()),
                               "intercept_shift": d if name == "C_loyo_recal" else 0.0})
            coefs.append({"variant": "B_loyo", "company_code": comp, "held_out_year": int(yr),
                          "recal_intercept_shift": d,
                          **{f"coef_{c}": float(v) for c, v in zip(["intercept"] + cols, w)}})
            te["p"] = pc
            preds.append(te[["overflow_id", "year", "spill_start", "dry_day", "p", "rate_from_other_years"]])
    oe = pd.DataFrame()
    if preds:
        p = pd.concat(preds)
        p["dry"] = p["dry_day"].fillna(False).astype(bool)
        p["dry_start"] = p["spill_start"] & p["dry"]
        p["p_dry"] = p["p"] * p["dry"]
        oe = p.groupby(["overflow_id", "year"]).agg(
            observed_starts=("spill_start", "sum"), expected_starts=("p", "sum"),
            observed_dry_starts=("dry_start", "sum"), expected_dry_starts=("p_dry", "sum"),
            rate_from_other_years=("rate_from_other_years", "max")).reset_index()
        oe["obs_over_exp"] = oe["observed_starts"] / oe["expected_starts"].replace(0, np.nan)
        oe["p_excess_starts"] = poisson_upper(oe["observed_starts"], oe["expected_starts"])
        oe["p_excess_dry_starts"] = poisson_upper(oe["observed_dry_starts"], oe["expected_dry_starts"])
    sc = pd.DataFrame(scores)
    if not sc.empty:
        sc["expected_over_observed"] = sc["expected_starts"] / sc["starts"].replace(0, np.nan)
    return pd.DataFrame(coefs), sc, oe


# ------------------------------------------------------------------ long records
GW = re.compile(r"groundwater|ground water|infiltrat|high water table|\bGW\b", re.I)


def long_records(ev: pd.DataFrame, days: pd.DataFrame, ar_text: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    thr = cfg.get("dry_threshold_mm", 0.25)
    min_s = cfg.get("long_record_days", 7) * DAY
    h0 = cfg.get("day_start_hour_utc", 9) * 3600.0
    by = {k: g.set_index("wday") for k, g in days.groupby("overflow_id")} if not days.empty else {}
    cites = {}
    for r in ar_text.itertuples(index=False):
        if GW.search(" ".join(str(v) for v in r[2:] if v is not None)):
            cites.setdefault(r.overflow_id, set()).add(int(r.report_year))
    rows = []
    for r in ev.itertuples(index=False):
        s, e = merge_touching(np.asarray(r.s, float), np.asarray(r.e, float))
        for a, b in zip(s, e):
            if b - a < min_s:
                continue
            d0 = pd.Timestamp((a - h0) // DAY * DAY, unit="s")
            d1 = pd.Timestamp((b - h0) // DAY * DAY, unit="s")
            g = by.get(r.overflow_id)
            row = {"overflow_id": r.overflow_id, "company_code": r.company_code,
                   "start_utc": pd.Timestamp(a, unit="s", tz="UTC"), "stop_utc": pd.Timestamp(b, unit="s", tz="UTC"),
                   "days": round((b - a) / DAY, 1), "start_month": pd.Timestamp(a, unit="s").month,
                   "company_cites_groundwater": r.overflow_id in cites}
            win = g.loc[d0:d1] if g is not None else pd.DataFrame()
            cover = float(win["r0"].notna().mean()) if len(win) else 0.0
            row["rain_coverage"] = cover
            if g is not None and d0 in g.index and cover >= 0.8:
                st = g.loc[d0]
                dry_run = (win["r0"] <= thr).astype(int)
                runs = dry_run.groupby((dry_run != dry_run.shift()).cumsum()).transform("sum") * dry_run
                row.update({
                    "rain_start_day_mm": st["r0"], "rain_prev_day_mm": st["r1"],
                    "dry_start": bool(st["r0"] <= thr and st["r1"] <= thr),
                    "rain_30d_before_mm": st["a30"], "rain_30d_pct": st["a30_pct"],
                    "rain_90d_before_mm": st["a90"], "rain_90d_pct": st["a90_pct"],
                    "rain_during_mm_per_day": float(win["r0"].mean()),
                    "dry_day_share_during": float((win["r0"] <= thr).mean()),
                    "longest_dry_run_days": int(runs.max()) if len(runs) else 0,
                })
            rows.append(row)
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    for c in ["dry_start", "rain_30d_pct", "rain_90d_pct", "longest_dry_run_days"]:
        if c not in out:
            out[c] = np.nan
    winter = out["start_month"].isin([10, 11, 12, 1, 2, 3])
    pct = out["rain_30d_pct"]
    p90 = out["rain_90d_pct"]
    # wet antecedent = wetter than 3 in 4 days at this gauge over 30 or 90 days. Both False when
    # antecedent rain is unknown.
    wet = (pct >= 0.75) | (p90 >= 0.75)
    not_wet = (pct < 0.75) & (p90 < 0.75)
    has_start = out["dry_start"].notna()
    dry_start = out["dry_start"] == True  # noqa: E712
    # EA files cut events at 00:00 on 1 January; for the first data year the real start (in the
    # previous year) is not in the data, so the start-day evidence is not about the real start.
    st = pd.to_datetime(out["start_utc"], utc=True)
    out["starts_at_year_cut"] = (st.dt.month == 1) & (st.dt.day == 1) & (st.dt.hour == 0) & (st.dt.minute == 0)
    out["rain_reading"] = np.select(
        [out["starts_at_year_cut"],
         (out["rain_coverage"] < 0.8) | ~has_start,
         winter & wet,
         dry_start & not_wet,
         out["longest_dry_run_days"] >= 14,
         ~dry_start & pct.notna()],
        ["started_before_data_begins", "no_rain_data", "plausible_groundwater_or_wet_season",
         "suspect_started_in_dry_weather", "suspect_continues_through_dry_spell", "plausible_storm_start"],
        "unclear")
    return out.sort_values("days", ascending=False)


# ------------------------------------------------------------------ entry point
def run(con, cfg: dict) -> dict[str, int]:
    rain = overflow_daily_rain(con, cfg)
    ev = merged_discharges(con)
    days = build_overflow_days(ev, rain, coverage_end(con), cfg)
    if days.empty:
        log.warning("no overflow has both discharges and linked rainfall")
    resp = rain_response(days, cfg) if not days.empty else pd.DataFrame()
    coefs, scores, oe = pooled_model(days) if not days.empty else (pd.DataFrame(),) * 3
    if not resp.empty and not oe.empty:
        resp = resp.merge(oe.drop(columns=["observed_starts"]), on=["overflow_id", "year"], how="left")
    ar_text = con.execute("""SELECT overflow_id, report_year, high_spill_reason_year, high_spill_reason_lta,
                                    investigation_activity, improvement_activity, edm_reason_lt90
                             FROM ea_annual_return""").df()
    lr = long_records(ev, days, ar_text, cfg)
    out = {}
    for name, df in [("fct_overflow_day", days), ("fct_rain_response", resp), ("fct_rain_model_coef", coefs),
                     ("fct_rain_model_score", scores), ("fct_long_record_rain", lr)]:
        con.execute(f"DROP TABLE IF EXISTS {name}")
        if df is None or df.empty:
            continue
        con.register("_df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM _df")
        con.unregister("_df")
        out[name] = len(df)
        log.info("%-24s %8d rows", name, len(df))
    return out


# ------------------------------------------------------------------ raincheck
HYPOTHESES = {  # (daily window start relative to the daily reading's dateTime, clock)
    "start_at_stamp_utc": (0, "utc"), "end_at_stamp_utc": (-24, "utc"),
    "start_at_stamp_local": (0, "local"), "end_at_stamp_local": (-24, "local"),
}


def raincheck(con, s, n_stations: int = 6, periods=(("2025-01-06", "2025-02-16"), ("2025-06-02", "2025-07-13"))):
    """Settle the two undocumented Hydrology conventions empirically.

    For a few linked gauges, fetch the 15-minute series and sum it over 24h windows under each
    hypothesis about the daily total's window (starts or ends at its dateTime; dateTime in UTC or
    UK local time). The hypothesis whose sums match the published daily totals wins. Summer
    periods separate UTC from local; winter periods (GMT = UTC) are the control.
    Also counts 15-minute readings on the two 2025 clock-change days (a local-time series would
    show 92 and 100 readings instead of 96)."""
    from .http import get_json
    base = s.section("rainfall")["base_url"]
    st = con.execute("""
        SELECT s.station_id, s.measure_daily, s.measure_15min FROM rain_station s
        WHERE s.measure_daily IS NOT NULL AND s.measure_15min IS NOT NULL
          AND s.station_id IN (SELECT station_id FROM overflow_rain_station WHERE rank = 1)
          AND s.measure_daily IN (SELECT DISTINCT measure_id FROM rain_reading)
        ORDER BY hash(s.station_id) LIMIT ?""", [n_stations]).df()
    rows, dst = [], []
    for r in st.itertuples(index=False):
        for a, b in list(periods) + [("2025-03-29", "2025-03-31"), ("2025-10-25", "2025-10-27")]:
            items = get_json(f"{base}/id/measures/{r.measure_15min}/readings",
                             {"mineq-date": a, "max-date": b, "_limit": 20000}).get("items", [])
            q = pd.DataFrame(items)
            if q.empty or "value" not in q:
                continue
            q["t"] = pd.to_datetime(q["dateTime"], errors="coerce", utc=True).dt.tz_localize(None)
            q["v"] = pd.to_numeric(q["value"], errors="coerce")
            if (a, b) in periods:
                d = con.execute("""SELECT datetime_utc, value_mm FROM rain_reading
                                   WHERE measure_id = ? AND datetime_utc >= ?::TIMESTAMPTZ AND datetime_utc < ?::TIMESTAMPTZ""",
                                [r.measure_daily, a, b]).df()
                if d.empty:
                    continue
                d["t"] = pd.to_datetime(d["datetime_utc"], utc=True).dt.tz_localize(None)
                for stamp in ("interval_end", "interval_start"):
                    tq = q["t"] - (pd.Timedelta(minutes=15) if stamp == "interval_end" else pd.Timedelta(0))
                    for name, (off, clock) in HYPOTHESES.items():
                        w0 = d["t"] + pd.Timedelta(hours=off)
                        if clock == "local":   # 09:00 local = 08:00 UTC during BST
                            loc = w0.dt.tz_localize("UTC").dt.tz_convert("Europe/London").dt.tz_localize(None)
                            w0 = w0 - (loc - w0)
                        sums = [q.loc[(tq >= x) & (tq < x + pd.Timedelta(days=1)), "v"].sum() for x in w0]
                        diff = np.abs(np.array(sums) - d["value_mm"].to_numpy())
                        rows.append({"station_id": r.station_id, "period": a, "fifteen_min_stamp": stamp,
                                     "hypothesis": name, "days": len(d),
                                     "share_within_0_2mm": float((diff <= 0.2 + 1e-9).mean()) if len(d) else np.nan,
                                     "mean_abs_diff_mm": float(diff.mean()) if len(d) else np.nan})
            else:
                day = "2025-03-30" if a.startswith("2025-03") else "2025-10-26"
                n = int((q["t"].dt.strftime("%Y-%m-%d") == day).sum())
                dst.append({"station_id": r.station_id, "clock_change_day": day, "readings": n})
    return pd.DataFrame(rows), pd.DataFrame(dst)
