"""Day 3 and Day 4 logic on small hand-built cases."""
import numpy as np
import pandas as pd
import pytest

from sos import rainmodel as rm
from sos.geo import osgb36_to_bng, wgs84_to_bng
from sos.validate import count_variant

CFG = {"dry_threshold_mm": 0.25, "day_start_hour_utc": 9, "long_record_days": 7, "min_spill_starts_for_auc": 3}


def ts(x):
    return pd.Timestamp(x, tz="UTC").timestamp()


def test_auc_and_logistic():
    assert rm.auc(np.array([1, 2, 3, 4.]), np.array([0, 0, 1, 1])) == 1.0
    assert rm.auc(np.array([1, 1, 1, 1.]), np.array([0, 1, 0, 1])) == 0.5
    assert np.isnan(rm.auc(np.array([1, 2.]), np.array([0, 0])))
    rng = np.random.default_rng(0)
    x = rng.normal(size=4000)
    y = (rng.random(4000) < 1 / (1 + np.exp(-(-1 + 2 * x)))).astype(float)
    w = rm.fit_logistic(np.column_stack([np.ones_like(x), x]), y)
    assert w == pytest.approx([-1, 2], abs=0.2)


def test_bng_matches_ordnance_survey_reference():
    # OS 'Guide to coordinate systems' projection example: OSGB36 52 39 27.2531 N, 1 43 4.5177 E
    phi, lam = np.radians(52 + 39 / 60 + 27.2531 / 3600), np.radians(1 + 43 / 60 + 4.5177 / 3600)
    e, n = osgb36_to_bng(phi, lam)
    assert e == pytest.approx(651409.903, abs=0.01) and n == pytest.approx(313177.270, abs=0.01)
    # the WGS84 -> OSGB36 datum shift in East Anglia is roughly 100-150 m
    e2, n2 = wgs84_to_bng(52 + 39 / 60 + 27.2531 / 3600, 1 + 43 / 60 + 4.5177 / 3600)
    assert 50 < np.hypot(e2 - e, n2 - n) < 200


def _panel():
    days = pd.date_range("2024-01-01", "2024-06-30", freq="D")
    rdays = pd.date_range("2023-10-01", "2024-06-30", freq="D")   # rain starts before the EDM data
    rain = np.zeros(len(rdays))
    wet = [10, 11, 30, 50, 80]                     # water days (of 2024) with heavy rain
    rain[[i + 92 for i in wet]] = 15.0
    rain[[5, 20, 40, 60]] = 5.0                    # some autumn rain so the 90-day sums vary
    r = pd.DataFrame({"overflow_id": "X1", "wday": rdays, "rain_mm": rain, "gauge_rank": 1})
    # discharges start on each wet day at 15:00 (inside that water day), plus one dry-day start
    s = [ts(days[i] + pd.Timedelta(hours=15)) for i in wet] + [ts("2024-02-05 12:00")]
    e = [x + 3 * 3600 for x in s]
    # and one 9-day record starting on a dry day after a dry spring
    s.append(ts("2024-06-05 12:00")); e.append(ts("2024-06-14 12:00"))
    ev = pd.DataFrame({"overflow_id": ["X1"], "company_code": ["TWL"], "s": [s], "e": [e], "years": [[2024]]})
    return ev, r


def test_overflow_days_and_response():
    ev, r = _panel()
    days = rm.build_overflow_days(ev, r, {"TWL": ts("2024-06-30 23:00")}, CFG)
    assert days["spill_start"].sum() == 7
    d = days.set_index("wday")
    assert bool(d.loc["2024-02-05", "dry_day"]) and d.loc["2024-02-05", "spill_start"]
    assert d.loc["2024-01-11", "spill_start"] and not d.loc["2024-01-11", "dry_day"]
    # during the 9-day record the days after the start are 'ongoing', not at risk
    assert d.loc["2024-06-07", "ongoing_at_start"]
    resp = rm.rain_response(days, CFG)
    row = resp.iloc[0]
    assert row.spill_start_days == 7 and row.dry_day_starts == 2
    assert row.auc_storm_2d > 0.8


def test_long_record_reading():
    ev, r = _panel()
    days = rm.build_overflow_days(ev, r, {"TWL": ts("2024-06-30 23:00")}, CFG)
    ar = pd.DataFrame(columns=["overflow_id", "report_year", "a", "b"])
    lr = rm.long_records(ev, days, ar, CFG)
    assert len(lr) == 1
    row = lr.iloc[0]
    assert row.days == 9.0 and bool(row.dry_start)
    assert row.rain_reading == "suspect_started_in_dry_weather"


def test_count_variants():
    s = [ts("2024-01-01 00:00"), ts("2024-01-01 12:00")]
    e = [ts("2024-01-01 12:00"), ts("2024-01-01 12:00")]   # zero-length on the boundary
    assert count_variant(s, e, 2024) == 2
    assert count_variant(s, e, 2024, min_s=1) == 1
    s2 = [ts("2024-01-01 00:00")]; e2 = [ts("2024-01-01 12:00")]
    s3 = s2 + [ts("2024-01-02 23:00")]; e3 = e2 + [ts("2024-01-02 23:30")]
    assert count_variant(s2, e2, 2024) == 1
    assert count_variant(s2, e2, 2024, touch_counts=True) == 2
    assert count_variant(s3, e3, 2024) == 2


def test_new_starts_only_variant():
    # one 30-hour discharge: literal = 2 (12h block + the next 24h block it runs into);
    # counting only blocks where a discharge starts gives 1
    s, e = [ts("2024-01-01 00:00")], [ts("2024-01-02 06:00")]
    assert count_variant(s, e, 2024) == 2
    assert count_variant(s, e, 2024, count_continuations=False) == 1
    # a new start in the second block counts under both readings
    s2, e2 = s + [ts("2024-01-01 20:00")], e + [ts("2024-01-01 21:00")]
    assert count_variant(s2, e2, 2024, count_continuations=False) == 2


def test_poisson_upper():
    # P(X >= 0) = 1; P(X >= 1 | lam=1) = 1 - e^-1; P(X >= 3 | lam=1) = 1 - 2.5 e^-1
    got = rm.poisson_upper([0, 1, 3, 2], [1.0, 1.0, 1.0, 0.0])
    assert got[0] == 1.0
    assert got[1] == pytest.approx(1 - np.exp(-1))
    assert got[2] == pytest.approx(1 - 2.5 * np.exp(-1))
    assert got[3] == 0.0


def _synthetic_days(seed=0):
    """Two years, 6 overflows; 2025 is wetter-responding (higher base rate) than 2024."""
    rng = np.random.default_rng(seed)
    rows = []
    for yr, shift in [(2024, -3.0), (2025, -2.2)]:
        for o in range(6):
            r0 = rng.gamma(0.6, 3.0, 365)
            a90 = rng.gamma(5, 40, 365)
            lg = shift + 0.25 * o + 0.35 * r0
            y = rng.random(365) < 1 / (1 + np.exp(-lg))
            rows.append(pd.DataFrame({
                "overflow_id": f"TWL{o:05d}", "company_code": "TWL", "year": yr, "ongoing_at_start": False,
                "spill_start": y, "dry_day": pd.array(r0 <= 0.25, dtype="boolean"),
                "l_r0": np.log1p(r0), "l_r1": np.log1p(rng.gamma(0.6, 3.0, 365)),
                "l_a7": np.log1p(rng.gamma(3, 5, 365)), "l_a30": np.log1p(rng.gamma(4, 20, 365)),
                "winter": rng.integers(0, 2, 365).astype(float), "a90": a90}))
    return pd.concat(rows, ignore_index=True)


def test_pooled_model_recalibration_matches_observed_totals():
    days = _synthetic_days()
    coefs, sc, oe = rm.pooled_model(days)
    assert set(sc["variant"]) == {"A_train2024", "B_loyo", "C_loyo_recal"}
    c = sc[sc["variant"] == "C_loyo_recal"]
    # calibration-in-the-large: expected == observed for every held-out company-year
    assert np.allclose(c["expected_starts"], c["starts"], rtol=1e-6)
    # the shift does not change ranking
    b = sc[sc["variant"] == "B_loyo"].set_index("year")["auc"]
    assert np.allclose(c.set_index("year")["auc"], b)
    # uncorrected train-on-2024 model under-predicts the higher-rate 2025
    a25 = sc[(sc["variant"] == "A_train2024") & (sc["year"] == 2025)].iloc[0]
    assert a25["expected_starts"] < a25["starts"]
    # per-overflow O/E sums back to the company-year totals
    assert oe.groupby("year")["expected_starts"].sum().to_numpy() == pytest.approx(
        oe.groupby("year")["observed_starts"].sum().to_numpy(), rel=1e-6)
    assert oe["p_excess_starts"].between(0, 1).all()
