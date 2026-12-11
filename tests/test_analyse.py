"""sos analyse end-to-end on the fixture warehouse."""
import duckdb

from sos.cli import main


def q(d, sql):
    con = duckdb.connect(str(d / "warehouse.duckdb"), read_only=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_analyse(data_dir, fake_http):
    assert main(["ingest", "--data-dir", str(data_dir)]) == 0
    assert main(["analyse", "--data-dir", str(data_dir), "--csv"]) == 0
    assert (data_dir / "reports" / "fct_reconciliation.csv").exists()
    # TWL00002 2025: fixture has one 2h record but the return reports 13 spills -> mismatch.
    r = q(data_dir, "SELECT count_literal, reported_spills, count_status FROM fct_reconciliation "
                    "WHERE overflow_id='TWL00002' AND year=2025")
    assert r == [(1, 13.0, "mismatch")]
    # TWL00045 has 2025 events but no annual-return row in the fixture.
    assert q(data_dir, "SELECT count_status FROM fct_reconciliation WHERE overflow_id='TWL00045'") == [("events_not_in_return",)]
    # SWS00001 2024: blank return, no events.
    assert q(data_dir, "SELECT count_status FROM fct_reconciliation WHERE overflow_id='SWS00001' AND year=2024") == [("no_data_either_side",)]
    # TWL00002 2024: an 11.8-day record -> stuck-on flag.
    assert q(data_dir, "SELECT flag_stuck_on FROM fct_monitor_flags WHERE overflow_id='TWL00002' AND year=2024") == [(True,)]
    # Southern 2024 duplicate pair -> dup flag; negative duration -> bad duration.
    assert q(data_dir, "SELECT flag_dup_or_overlap FROM fct_monitor_flags WHERE overflow_id='SWS00005' AND year=2024") == [(True,)]
    assert q(data_dir, "SELECT flag_bad_duration FROM fct_monitor_flags WHERE overflow_id='SWS00006'") == [(True,)]
    # NRT: TWL00999 is in the feed but not the annual return, offline throughout.
    assert q(data_dir, "SELECT in_annual_return, flag_offline_throughout FROM nrt_monitor_summary "
                       "WHERE company_code='TWL' AND overflow_id='TWL00999'") == [(False, True)]
    # NRT latest event starts 2026-01-23 10:15; the fixture's only 2026 TWL00002 record is 8-9 Jan.
    assert q(data_dir, "SELECT check_status FROM nrt_latest_event_check WHERE company_code='TWL' AND overflow_id='TWL00002'") \
        == [("missing_from_ea",)]


def test_model_and_validate(data_dir, fake_http):
    assert main(["ingest", "--data-dir", str(data_dir)]) == 0
    assert main(["analyse", "--data-dir", str(data_dir)]) == 0
    assert main(["model", "--data-dir", str(data_dir), "--csv"]) == 0
    assert main(["validate", "--data-dir", str(data_dir), "--csv"]) == 0
    # TWL00002's 11.8-day 2024 record starts at 00:00 on 1 Jan 2024: the file cut, not a real start.
    assert q(data_dir, "SELECT rain_reading FROM val_long_records WHERE overflow_id='TWL00002'") == [("started_before_data_begins",)]
    # TWL00999 is in the live feed only.
    assert q(data_dir, "SELECT overflow_id FROM val_nrt_unmatched_ids WHERE company_code='TWL'") == [("TWL00999",)]
    assert q(data_dir, "SELECT overflow_id FROM val_nrt_offline WHERE company_code='TWL'") == [("TWL00999",)]
    assert (data_dir / "reports" / "val_count_sensitivity.csv").exists()
