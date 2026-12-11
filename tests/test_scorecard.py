"""Scorecard components on hand-built rows, and end to end on the fixture warehouse."""
import numpy as np
import pandas as pd
import pytest

from sos import scorecard as sc
from sos.cli import main
from tests.test_analyse import q

CFG = {**sc.DEFAULTS, "year": 2025}


def rec_row(oid, status, dur="match", reported=10, recount=10, pct=99.0, reason=None):
    return {"overflow_id": oid, "company_code": oid[:3], "site_name_ea": oid, "year": 2025,
            "count_status": status, "duration_status": dur, "reported_spills": reported,
            "count_literal": recount, "reported_hours": 5.0, "sum_hours": 5.0, "union_hours": 5.0,
            "edm_operation_pct": pct, "edm_reason_lt90": reason}


def test_grade_and_location_bands():
    assert sc.grade(95, 5, CFG) == "A" and sc.grade(74.9, 5, CFG) == "C" and sc.grade(10, 5, CFG) == "E"
    assert sc.grade(95, 2, CFG) == "not graded"
    bands = CFG["location_bands"]
    assert [sc.location_score(d, bands) for d in [10, 120, 500, 5000]] == [100, 75, 40, 0]
    assert np.isnan(sc.location_score(np.nan, bands))


def test_count_component_credits_known_rule_variants():
    rec = pd.DataFrame([rec_row("TWL1", "exact"), rec_row("TWL2", "mismatch", recount=34, reported=30),
                        rec_row("TWL3", "mismatch", dur="mismatch", recount=12, reported=11),
                        rec_row("TWL4", "no_data_either_side", dur=None)])
    sens = pd.DataFrame({"overflow_id": ["TWL3"], "year": [2025], "variants_matching": ["touch_counts"]})
    df, flags = sc.count_component(rec, sens, CFG)
    s = df.set_index("overflow_id")["count_agreement"]
    assert s["TWL1"] == 100
    assert s["TWL2"] == pytest.approx(0.7 * 0 + 0.3 * 100)
    assert s["TWL3"] == pytest.approx(0.7 * 90 + 0.3 * 0)
    assert np.isnan(s["TWL4"])
    ev = {(o, f): e for o, _, f, e in flags}
    assert "no tested rule variant" in ev[("TWL2", "suspect_count_disagrees")]
    assert "touch_counts" in ev[("TWL3", "suspect_count_disagrees")]
    assert ("TWL3", "suspect_duration_disagrees") in ev


def test_completeness_penalises_bad_records_and_flags_low_uptime():
    rec = pd.DataFrame([rec_row("SWS1", "exact", pct=85.0, reason="Telemetry fault"), rec_row("SWS2", "exact")])
    mon = pd.DataFrame({"overflow_id": ["SWS1"], "flag_bad_duration": [True], "flag_dup_or_overlap": [False],
                        "n_zero": [2], "n_negative": [0], "n_duplicate_extra": [0], "n_overlapping": [0]})
    df, flags = sc.completeness_component(rec, mon, CFG)
    s = df.set_index("overflow_id")["completeness"]
    assert s["SWS1"] == 75 and s["SWS2"] == 99
    names = {f for _, _, f, _ in flags}
    assert names == {"suspect_malformed_records", "suspect_low_monitor_uptime"}
    assert any("Telemetry fault" in e for *_, e in flags)


def test_rain_component_flags_say_suspect_and_show_groundwater_context():
    ids = pd.DataFrame({"overflow_id": ["TWL1", "TWL2", "TWL3"], "company_code": "TWL"})
    resp = pd.DataFrame({
        "overflow_id": ["TWL1", "TWL2", "TWL3"], "year": 2025, "spill_start_days": [60, 40, 4],
        "rate_from_other_years": [True, True, True], "expected_starts": [12.0, 38.0, 3.0],
        "obs_over_exp": [5.0, 40 / 38, 4 / 3], "p_excess_starts": [1e-12, 0.4, 0.3],
        "observed_dry_starts": [9, 1, 0], "expected_dry_starts": [0.5, 1.0, 0.1],
        "p_excess_dry_starts": [1e-8, 0.6, 1.0], "response_type": ["rain_decoupled", "storm_responsive", "too_few_spills"],
        "auc_storm_2d": [0.55, 0.9, np.nan], "auc_antecedent_30d": [0.5, 0.8, np.nan]})
    df, flags = sc.rain_component(ids, resp, pd.DataFrame(), {"TWL1"}, CFG)
    s = df.set_index("overflow_id")["rain_independence"]
    assert s["TWL1"] == 0 and s["TWL2"] == 100 and np.isnan(s["TWL3"])
    assert {f for o, _, f, _ in flags if o == "TWL1"} == {
        "suspect_excess_spill_starts", "suspect_dry_day_spill_starts", "suspect_rain_decoupled"}
    assert all(f.startswith("suspect_") and "groundwater" in e for _, _, f, e in flags)


def test_score_end_to_end(data_dir, fake_http):
    for c in ["ingest", "analyse", "model", "validate"]:
        assert main([c, "--data-dir", str(data_dir)]) == 0
    assert main(["score", "--data-dir", str(data_dir), "--csv"]) == 0
    # TWL00002 2025: return says 13 spills, the fixture has 1 record.
    assert ("suspect_count_disagrees",) in q(data_dir, "SELECT flag FROM score_flags WHERE overflow_id='TWL00002'")
    rows = q(data_dir, "SELECT company_code, overflows, grade FROM score_company ORDER BY 1")
    assert [r[:2] for r in rows] == [("SWS", 1), ("TWL", 1)]
    assert q(data_dir, "SELECT count(*) FROM score_flags WHERE flag NOT LIKE 'suspect_%'") == [(0,)]
    assert (data_dir / "reports" / "score_overflow.csv").exists()


def test_rain_component_uses_later_years():
    """A monitor that goes wrong in 2026 must not keep full marks on a 2025 score (TWL00360 case)."""
    ids = pd.DataFrame({"overflow_id": ["TWL360"], "company_code": "TWL"})
    resp = pd.DataFrame({
        "overflow_id": "TWL360", "year": [2025, 2026], "spill_start_days": [5, 61],
        "rate_from_other_years": True, "expected_starts": [19.0, 1.0], "obs_over_exp": [0.26, 61.0],
        "p_excess_starts": [0.99, 1e-20], "observed_dry_starts": [1, 8], "expected_dry_starts": [2.0, 0.0],
        "p_excess_dry_starts": [0.6, 1e-12], "response_type": ["too_few_spills", "rain_decoupled"],
        "auc_storm_2d": [np.nan, 0.5], "auc_antecedent_30d": [np.nan, 0.4]})
    df, flags = sc.rain_component(ids, resp, pd.DataFrame(), set(), CFG)
    assert df["rain_independence"].iloc[0] == 0
    assert all("2026" in e for *_, e in flags) and len(flags) == 3


def test_live_feed_alias_id_scores_half():
    ids = pd.DataFrame({"overflow_id": ["SWS1", "SWS2"], "company_code": "SWS"})
    nrt = pd.DataFrame({"company_code": ["SWS"], "overflow_id": ["SWS90001"], "flag_offline_throughout": [False],
                        "polls": [10], "latest_status_since": [pd.Timestamp("2026-12-01", tz="UTC")]})
    unm = pd.DataFrame({"company_code": ["SWS"], "overflow_id": ["SWS90001"], "nearest_ar_id": ["SWS1"], "nearest_ar_m": [12.0]})
    df, flags = sc.live_feed_component(ids, nrt, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), CFG, unm=unm)
    s = df.set_index("overflow_id")["live_feed"]
    assert s["SWS1"] == 50 and s["SWS2"] == 0
    f = {o: (n, e) for o, _, n, e in flags}
    assert f["SWS1"][0] == "suspect_feed_uses_different_id" and "SWS90001" in f["SWS1"][1]
    assert f["SWS2"][0] == "suspect_missing_from_live_feed"


def test_missing_from_feed_scores_zero_only_if_still_discharging():
    """The feed is polled from Dec 2026: absence says nothing about 2025 for an overflow that may have closed."""
    ids = pd.DataFrame({"overflow_id": ["TWL1", "TWL2"], "company_code": "TWL"})
    nrt = pd.DataFrame({"company_code": ["TWL"], "overflow_id": ["TWL9"], "flag_offline_throughout": [False],
                        "polls": [10], "first_poll": [pd.Timestamp("2026-12-03", tz="UTC")],
                        "latest_status_since": [pd.Timestamp("2026-12-01", tz="UTC")]})
    active = {("TWL", "TWL1"): pd.Timestamp("2026-08-01", tz="UTC")}
    df, flags = sc.live_feed_component(ids, nrt, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), CFG, active=active)
    s = df.set_index("overflow_id")["live_feed"]
    assert s["TWL1"] == 0 and np.isnan(s["TWL2"])
    f = {o: (n, e) for o, _, n, e in flags}
    assert f["TWL1"][0] == "suspect_missing_from_live_feed" and "2026-08-01" in f["TWL1"][1]
    assert f["TWL2"][0] == "suspect_missing_from_live_feed_not_scored" and "03 Dec 2026" in f["TWL2"][1]
