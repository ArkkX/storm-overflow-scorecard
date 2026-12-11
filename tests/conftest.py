"""Synthetic fixtures that reproduce the quirks seen in the real EA files (3 Dec 2026).

Each fixture mirrors a specific real file: header text, sheet names, value types and layout
were copied from inspection of the published ZIPs. Only the data values are made up.
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest

H4 = ["Unique ID", "Site Name", "Discharge Start (GMT)", "Discharge Stop (GMT)"]


def xlsx(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_zip(path: Path, files: dict[str, bytes | str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data.encode("utf-8") if isinstance(data, str) else data)
    return path


def startstop_2024() -> dict:
    return {
        # Real file: '.csv' extension but the bytes are an XLSX; header typo 'Strat'.
        "Thames 2024 Detailed EDM Data.csv": xlsx({"Reg 61 (EDM 2024)": [
            ["Unique ID", "Site Name", "Discharge Strat (GMT)", "Discharge Stop (GMT)"],
            ["TWL00002", "ABBESS RODING WWTW", "2024-01-01T00:00:00.000Z", "2024-01-12T18:45:00.000Z"],
            ["TWL00002", "ABBESS RODING WWTW", "2024-01-12T19:30:00.000Z", "2024-01-12T20:45:00.000Z"],
            ["TWL00213", "HANGER LANE CSO", "2024-02-13T12:28:00.000Z", "2024-02-13T12:28:00.000Z"],
        ]}),
        # Real file: CSV, CRLF, 'YYYY/MM/DD' dates.
        "Southern 2024 Detailed EDM Data.csv": "\r\n".join([
            ",".join(H4),
            "SWS00005,ABBEY ROAD STEYNING CSO,2024/01/01T20:14:32.000Z,2024/01/02T02:43:31.000Z",
            "SWS00005,ABBEY ROAD STEYNING CSO,2024/01/01T20:14:32.000Z,2024/01/02T02:43:31.000Z",
            "SWS00006,ABBEYFIELDS FAVERSHAM CSO,2024/03/05T10:00:00.000Z,2024/03/05T09:00:00.000Z",
        ]) + "\r\n",
        # Real file: header cell with embedded newlines inside quotes.
        "Yorkshire 2024 Detailed EDM Data.csv":
            'Unique ID,"Site Name\r\n(WaSC operational)\r\n[optional]",Discharge Start (GMT),Discharge Stop (GMT)\r\n'
            "YWS00231,ABBEY ROAD NO 2 CSO,2024-01-22T15:15:00Z,2024-01-22T20:15:00Z\r\n",
        # Real file: 'New UnqiueID', 'Start', 'Stop'.
        "Anglian 2024 Detailed EDM Data.xlsx": xlsx({"Reg61 EDM2024 Start Stops v2": [
            ["New UnqiueID", "SiteName", "Start", "Stop"],
            ["AWS00009", "ABTHORPE TPS", "2024-09-23T20:00:00.000Z", "2024-09-23T20:30:00.000Z"],
        ]}),
    }


def startstop_2025() -> dict:
    sw_rows = [H4,
               ["SWS00005", "ABBEY ROAD STEYNING CSO", 45662.22216435185, 45662.297847222224],
               ["SWS00005", "ABBEY ROAD STEYNING CSO", 45662.36630787037, 45662.570601851854]]
    sw_rows += [[None, None, None, None]] * 50  # real file pads to ~1M blank rows
    sw_rows += [["", "", "", ""]] * 5
    return {
        "Southern Water 2025 EDM Detailed Data.xlsx": xlsx({"Sheet1": sw_rows}),
        "Thames Water 2025 EDM Detailed Data.xlsx": xlsx({"in": [
            ["Unique ID", "Site Name (EA Consents Database)", "Discharge Start (GMT)", "Discharge Stop (GMT)", None, "Data Correction"],
            ["TWL00045", "BLOXHAM WASTEWATER TREATMENT WORKS", "2025-01-05T12:45:00.000Z", "2025-01-08T01:45:00.000Z", None, "Amended"],
            ["TWL00002", "ABBESS RODING WWTW", "2025-01-01T08:30:00.000Z", "2025-01-01T10:30:00.000Z"],
        ]}),
        "United Utilities 2025 Detailed EDM Data.csv":
            "Unique ID,Site Name,Discharge Start (GMT),Discharge Stop (GMT),,,,\r\n"
            "UUP00002,10 WARWICK AVENUE CSO (42058),2025-01-01T00:00:00.000Z,2025-01-01T03:30:00.000Z,,,,\r\n",
    }


def startstop_2026() -> dict:
    return {
        "Dwr Cymru Detailed Data 2026.xlsx": xlsx({
            "January - April": [
                ["Unique ID", "Site Name (EA consent database)", "Discharge Start (GMT)", "Discharge Stop (GMT)", "Unnamed: 4"],
                ["DCW00047", "EIGN WASTEWATER TREATMENT WORKS", "2026-01-08T19:00:00Z", "2026-01-08T23:15:00Z"],
            ],
            "August": [  # PermitNo inserted in column A: everything shifts right
                ["PermitNo", "Unique ID", "Site Name (EA consent database)", "Discharge Start (GMT)", "Discharge Stop (GMT)"],
                ["AH1001101", "DCW00047", "EIGN WASTEWATER TREATMENT WORKS", "2026-08-27T07:30:00Z", "2026-08-27T09:15:00Z"],
            ],
        }),
        "Thames Water Detailed Data 2026 (1).xlsx": xlsx({
            "January - April": [
                ["Unique ID", "Site Name (EA Consent Database)", "Discharge Start (GMT)", "Discharge Stop (GMT)"],
                ["TWL00002", "ABBESS RODING WWTW", "2026-01-08T18:30:00Z", "2026-01-09T04:45:00Z"],
            ],
            "May": [
                ["Unique ID", "Site Name (EA Consent Database)", "Discharge Start (GMT)", "Discharge Stop (GMT)"],
                ["TWL00521", "", "2026-05-14T03:42:00Z", "2026-05-14T04:06:00Z"],
            ],
        }),
        "Severn Trent Water Detailed Data 2026 (2).xlsx": xlsx({"June": [
            ["Unique ID", "Site Name (EA Consent Database)", "Discharge Start (GMT)", "Discharge Stop (GMT)"],
            ["TBC", "SHUTTINGTON - NEW ROAD PS (CSO)", "2026-06-01T20:41:33Z", "2026-06-01T20:47:00Z"],
        ]}),
        "Anglian Water Detailed Data 2026 (1).xlsx": xlsx({"January - April": [
            ["Unique ID", "Site Name", "Discharge Start (GMT)", "Discharge Stop (GMT)"],
            ["AWS00007", "ABBOTSLEY-HARBINS LANE SP", "2026/01/15T19:15:00.000Z", "2026/01/16T00:00:00.000Z"],
        ]}),
    }


AR_HEADER = [
    "Unique ID", "Water Company Name", "Site Name\r\n(EA Consents Database)",
    "Site Name\r\n(WaSC operational)\r\n[optional]", "EA Permit Reference\r\n(EA Consents Database)",
    "WaSC Supplementary Permit Ref.\r\n[optional]", "Activity Reference on Permit", "Storm Discharge Asset Type",
    "Outlet Discharge NGR\r\n(EA Consents Database)", "WFD Waterbody ID (Cycle 3)\r\n(discharge outlet)",
    "WFD Waterbody Catchment Name (Cycle 3)\r\n(discharge outlet)",
    "Receiving Water / Environment (common name)\r\n(EA Consents Database)",
    "Shellfish Water(s) (only populate for storm overflow with a Shellfish Water EDM requirement)",
    "Bathing Water(s) (only populate for storm overflow with a Bathing Water EDM requirement)",
    "Treatment Method on Permit\r\n(over & above Storm Tank settlement / screening)",
    "Total Duration (hh:mm:ss) all spills prior to processing through 12-24h count method",
    "Counted spills using 12-24h count method", "Long-term average spill count", "Data start - calendar year",
    "EDM Operation -\r\n% of reporting period EDM operational", "EDM Operation -\r\nReporting % -\r\nPrimary Reason <90%",
    "EDM Operation -\r\nAction taken / planned -\r\nStatus & timeframe",
    "High Spill Frequency -\r\nOperational Review -\r\nSingle year reason",
    "High Spill Frequency -\r\nOperational Review -\r\nLong-term average reason",
    "Investigation activity for the reporting period ", "Improvement activity for the reporting period",
    "UWWTR (SOAF) investigation status",
]


def ar_row(uid, company, ngr, dur_days, spills, pct=100):
    return [uid, company, "SITE " + uid, None, "PERMIT", None, "A1", "SO on sewer network", ngr,
            "GB106039029840", "Colne", "Colne Brook", "Not Applicable", "Not Applicable", "Not Applicable",
            dur_days, spills, 2.5, 2018, pct, None, None, "High spill threshold not met",
            "High spill threshold not met", "No investigation activity in reporting period",
            "No improvement action in reporting period", "No SOAF investigation required"]


def annual_2024() -> dict:
    title = ["EDM STORM OVERFLOW REGULATORY ANNUAL RETURN"] + [None] * 19 + ["Complete columns U & V when data in column T is <90%"]
    wb = xlsx({
        "Thames Water 2024": [title, AR_HEADER + ["Old format Unique ID - pre-2024 Annual Return "],
                              ar_row("TWL00001", "Thames Water", "TQ1390095400", 0, 0) + ["ThW0428"],
                              ar_row("TWL00002", "Thames Water", "TL5800010000", 28.458333333333332, 64) + ["ThW0001"]],
        "Southern Water 2024": [title, AR_HEADER + ["Old format Unique ID - pre-2024 Annual Return "],
                                ar_row("SWS00001", "Southern Water", "TR0152043270", None, None, 0) + ["SRN0685"]],
    })
    return {"EDM_2024_Storm_Overflow_Annual_Return/EDM 2024 Storm Overflow Annual Return - all water and sewerage companies.xlsx": wb,
            "EDM_2024_Storm_Overflow_Annual_Return/EDM 2024 Storm Overflow Annual Return - summary data.xlsx": xlsx({"2024 Summary Data": [["x"]]}),
            "EDM_2024_Storm_Overflow_Annual_Return/README.pdf": b"%PDF-1.4"}


def annual_2025() -> dict:
    pre = [["EDM STORM OVERFLOW REGULATORY ANNUAL RETURN"], ["Thames Water"], [None] * 20 + ["Complete columns U & V"], [], []]
    wb = xlsx({
        "All WaSC": [["EDM STORM OVERFLOW REGULATORY ANNUAL RETURN"], ["NB"], ["All WaSC"], [], [], [], AR_HEADER,
                     ar_row("TWL00002", "Thames Water", "TL5800010000", "683:00:00", 60)],
        "Thames Water": pre + [AR_HEADER, ar_row("TWL00002", "Thames Water", "TL5800010000", 4.665277777777778, 13)],
        "Southern Water": pre + [AR_HEADER, ar_row("SWS00001", "Southern Water", "TR0152043270", 0.07690972222222223, 3, 94.24)],
    })
    return {"EDM_2025_Storm_Overflow_Annual_Return/EDM 2025 Storm Overflow Annual Return - all water and sewerage companies.xlsx": wb}


@pytest.fixture
def data_dir(tmp_path) -> Path:
    raw = tmp_path / "raw"
    make_zip(raw / "ea_startstop" / "2024 Detailed EDM Start-Stop Data.zip", startstop_2024())
    make_zip(raw / "ea_startstop" / "2025 Detailed EDM Start-Stop Data.zip", startstop_2025())
    make_zip(raw / "ea_startstop" / "2026 Year to Sept Start-Stop Data.zip", startstop_2026())
    make_zip(raw / "ea_annual" / "EDM_2024_Storm_Overflow_Annual_Return.zip", annual_2024())
    make_zip(raw / "ea_annual" / "EDM_2025_Storm_Overflow_Annual_Return.zip", annual_2025())
    return tmp_path


NRT_META = {"maxRecordCount": 2, "objectIdField": "OBJECTID", "fields": [
    {"name": n} for n in ["OBJECTID", "Id", "Company", "Status", "StatusStart", "LatestEventStart",
                          "LatestEventEnd", "Longitude", "Latitude", "ReceivingWaterCourse", "LastUpdated"]]}


def nrt_feature(oid, uid, status):
    return {"attributes": {"OBJECTID": oid, "Id": uid, "Company": "Thames Water", "Status": status,
                           "StatusStart": 1769165100000, "LatestEventStart": 1769163300000,
                           "LatestEventEnd": 1769165100000, "Longitude": -1.58, "Latitude": 51.44,
                           "ReceivingWaterCourse": "River Kennet", "LastUpdated": 1796302128838}}


@pytest.fixture
def fake_http(monkeypatch):
    """Route network calls to canned responses shaped like the real APIs."""
    from sos import http, nrt, rainfall

    def fake_get_json(url, params=None, **kw):
        if url.endswith("/FeatureServer/0"):
            return NRT_META
        if url.endswith("/FeatureServer/0/query"):
            feats = [nrt_feature(1, "TWL00002", 1), nrt_feature(2, "TWL00001", 0), nrt_feature(3, "TWL00999", -1)]
            off = params["resultOffset"]
            page = feats[off:off + params["resultRecordCount"]]
            return {"features": page, "exceededTransferLimit": off + len(page) < len(feats)}
        if url.endswith("/id/stations"):
            return {"items": [
                {"notation": "st-near", "stationReference": "1", "label": "Near", "easting": 558000, "northing": 210500,
                 "lat": 51.7, "long": 0.2, "status": [{"label": "Active"}],
                 "measures": [{"@id": "http://x/id/measures/st-near-rainfall-t-86400-mm-qualified", "period": 86400}]},
                {"notation": "st-far", "stationReference": "2", "label": "Far", "easting": 100000, "northing": 100000,
                 "measures": [{"@id": "http://x/id/measures/st-far-rainfall-t-86400-mm-qualified", "period": 86400}]},
            ]}
        if "/readings" in url:
            return {"items": [{"date": "2025-01-05", "dateTime": "2025-01-05T09:00:00", "value": 19.6,
                               "completeness": "Complete", "quality": "Good"}]}
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(http, "get_json", fake_get_json)
    monkeypatch.setattr(nrt, "get_json", fake_get_json)
    monkeypatch.setattr(rainfall, "get_json", fake_get_json)

    def no_download(url, dest, refresh=False, retries=4):
        assert dest.exists(), f"test fixture missing: {dest}"
        return {"url": url, "path": str(dest)}

    from sos import ea_annual, ea_startstop
    monkeypatch.setattr(ea_startstop, "download", no_download)
    monkeypatch.setattr(ea_annual, "download", no_download)
