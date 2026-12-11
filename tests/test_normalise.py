from datetime import datetime, timedelta, timezone

import pytest

from sos import normalise as N

UTC = timezone.utc


@pytest.mark.parametrize("raw,expected,kind", [
    ("2024-01-01T00:00:00.000Z", datetime(2024, 1, 1, tzinfo=UTC), "iso"),
    ("2025-07-20T13:51:59Z", datetime(2025, 7, 20, 13, 51, 59, tzinfo=UTC), "iso"),
    ("2024/01/01T20:14:32.000Z", datetime(2024, 1, 1, 20, 14, 32, tzinfo=UTC), "iso_slash"),
    (45662.22216435185, datetime(2025, 1, 5, 5, 19, 55, tzinfo=UTC), "excel_serial"),  # 45658 = 1 Jan 2025
    ("45386.1875", datetime(2024, 4, 4, 4, 30, tzinfo=UTC), "excel_serial"),
    ("05/04/2024 04:30", datetime(2024, 4, 5, 4, 30, tzinfo=UTC), "uk_dayfirst"),
    (datetime(2025, 1, 1, 8, 30), datetime(2025, 1, 1, 8, 30, tzinfo=UTC), "native_datetime"),
])
def test_parse_timestamp(raw, expected, kind):
    ts, k = N.parse_timestamp(raw)
    assert k == kind
    assert ts == expected


@pytest.mark.parametrize("raw,kind", [(None, "blank"), ("", "blank"), ("not a date", "unparseable"), (3.5, "unparseable")])
def test_parse_timestamp_bad(raw, kind):
    assert N.parse_timestamp(raw) == (None, kind)


@pytest.mark.parametrize("raw,hours", [
    (0.07690972222222223, 1.845833),     # Excel fraction of a day
    (28.458333333333332, 683.0),         # >24h stored as days
    ("683:00:00", 683.0),                # All WaSC sheet text
    ("00:00:00", 0.0),
    (timedelta(hours=30), 30.0),
])
def test_duration(raw, hours):
    h, _ = N.parse_duration_hours(raw)
    assert h == pytest.approx(hours, abs=1e-4)


def test_sniff_xlsx_in_csv_clothing():
    from tests.conftest import xlsx
    assert N.sniff_format(xlsx({"s": [["a"]]})) == "xlsx"
    assert N.sniff_format(b"Unique ID,Site Name\r\n") == "csv"


@pytest.mark.parametrize("ngr,e,n", [
    ("TQ1390095400", 513900, 195400),
    ("SP9037074740", 490370, 274740),
    ("NZ0901752447", 409017, 552447),
    ("TR0152043270", 601520, 143270),
    ("SX 87375 71545", 287375, 71545),
    ("bad", None, None),
])
def test_ngr(ngr, e, n):
    assert N.ngr_to_en(ngr) == ((float(e), float(n)) if e is not None else (None, None))


def test_header_detection_handles_shifted_columns():
    from sos.ea_startstop import REQUIRED
    rows = [["PermitNo", "Unique ID", "Site Name", "Discharge Start (GMT)", "Discharge Stop (GMT)"]]
    hi, m = N.find_header_row(rows, REQUIRED)
    assert (hi, m) == (0, {"overflow_id": 1, "start": 3, "stop": 4})


@pytest.mark.parametrize("hdr", [
    ["New UnqiueID", "SiteName", "Start", "Stop"],
    ["Unique ID", "Site name", "Discharge start (GMT)", "Discharge end (GMT)"],
    ["Unique ID", "Site Name", "Discharge Strat (GMT)", "Discharge Stop (GMT)"],
    ["Unique ID", "Site Name", "Discharge Start (GMT)", "Discharge Finish (GMT)"],
])
def test_header_variants(hdr):
    from sos.ea_startstop import REQUIRED
    assert N.find_header_row([hdr], REQUIRED) == (0, {"overflow_id": 0, "start": 2, "stop": 3})
