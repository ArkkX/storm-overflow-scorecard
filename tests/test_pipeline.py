"""End-to-end: fixtures shaped like the real files -> DuckDB, run twice to prove idempotency."""
import duckdb
import pytest

from sos.cli import main


def run(data_dir, *extra):
    return main(["ingest", "--data-dir", str(data_dir), *extra])


def q(data_dir, sql):
    con = duckdb.connect(str(data_dir / "warehouse.duckdb"), read_only=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_scoped_ingest_and_idempotency(data_dir, fake_http):
    assert run(data_dir) == 0
    first = q(data_dir, "SELECT count(*) FROM ea_startstop_events")[0][0]
    assert run(data_dir) == 0
    assert q(data_dir, "SELECT count(*) FROM ea_startstop_events")[0][0] == first
    assert q(data_dir, "SELECT count(*) FROM ea_annual_return")[0][0] == 5  # 3 rows in 2024 + 2 in 2025
    # NRT is an append-only log: 2 runs x 2 feeds (fake returns 3 rows each).
    assert q(data_dir, "SELECT count(*) FROM nrt_snapshot")[0][0] == 12
    # Only Thames and Southern by default.
    assert {r[0] for r in q(data_dir, "SELECT DISTINCT company_code FROM ea_startstop_events")} == {"TWL", "SWS"}


def test_startstop_quirks(data_dir, fake_http):
    run(data_dir)
    rows = dict(q(data_dir, "SELECT source_file || '#' || row_num, issues FROM ea_startstop_events"))
    # Thames 2024 '.csv' that is really xlsx parsed, header typo 'Strat' handled.
    assert q(data_dir, "SELECT count(*) FROM ea_startstop_events WHERE source_file LIKE 'Thames 2024%'")[0][0] == 3
    assert rows["Thames 2024 Detailed EDM Data.csv#4"] == "zero_duration"
    assert rows["Southern 2024 Detailed EDM Data.csv#4"] == "negative_duration"
    # Southern 2025 blank padding rows dropped; Excel serials parsed.
    assert q(data_dir, """SELECT count(*), min(start_kind) FROM ea_startstop_events
                         WHERE source_file LIKE 'Southern Water 2025%'""")[0] == (2, "excel_serial")
    # Thames 2025 'Data Correction' column captured.
    assert q(data_dir, "SELECT data_correction FROM ea_startstop_events WHERE overflow_id='TWL00045'")[0][0] == "Amended"
    # Thames 2026 blank site name flagged; one row per monthly sheet.
    assert q(data_dir, "SELECT issues FROM ea_startstop_events WHERE overflow_id='TWL00521'")[0][0] == "missing_site_name"
    # Duplicate detected by view.
    assert q(data_dir, "SELECT copies FROM v_startstop_duplicates")[0][0] == 2


def test_all_companies(data_dir, fake_http):
    run(data_dir, "--companies", "all", "--steps", "startstop")
    got = dict(q(data_dir, "SELECT overflow_id, count(*) FROM ea_startstop_events GROUP BY 1"))
    assert got["DCW00047"] == 2          # both the normal and the PermitNo-shifted sheet
    assert got["YWS00231"] == 1          # header with embedded newlines
    assert got["AWS00009"] == 1          # 'New UnqiueID' header
    assert got["UUP00002"] == 1          # trailing empty CSV columns
    assert q(data_dir, "SELECT issues FROM ea_startstop_events WHERE overflow_id='TBC'")[0][0] == "nonstandard_id"
    assert q(data_dir, "SELECT permit_no FROM ea_startstop_events WHERE row_num=2 AND sheet='August'")[0][0] == "AH1001101"


def test_annual_return(data_dir, fake_http):
    run(data_dir, "--steps", "annual")
    r = q(data_dir, """SELECT report_year, counted_spills, round(total_duration_hrs, 4), edm_operation_pct,
                              outlet_easting, outlet_northing, old_unique_id, sheet
                       FROM ea_annual_return WHERE overflow_id='TWL00002' ORDER BY report_year""")
    assert r[0] == (2024, 64.0, 683.0, 100.0, 558000.0, 210000.0, "ThW0001", "Thames Water 2024")
    assert r[1][:4] == (2025, 13.0, pytest.approx(111.9667, abs=1e-3), 100.0)
    assert r[1][7] == "Thames Water"          # 'All WaSC' sheet skipped
    sw = q(data_dir, "SELECT counted_spills, total_duration_kind FROM ea_annual_return WHERE overflow_id='SWS00001' AND report_year=2024")
    assert sw == [(None, "blank")]


def test_rainfall_links(data_dir, fake_http):
    run(data_dir, "--steps", "annual,rainfall")
    links = q(data_dir, "SELECT overflow_id, station_id, round(distance_m) FROM overflow_rain_station")
    assert ("TWL00002", "st-near", 500.0) in links
    assert all(s != "st-far" for _, s, _ in links)
    assert q(data_dir, "SELECT count(*) FROM rain_reading")[0][0] == 1
