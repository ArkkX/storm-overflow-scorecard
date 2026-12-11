"""Compact live-feed store: only changes are written, yet every poll can be rebuilt."""
from datetime import datetime, timedelta, timezone

import duckdb
import pandas as pd

from sos import db, nrt_store
from sos.cli import main

T0 = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)


def rows(*specs, lu=T0):
    """specs: (overflow_id, status[, last_updated])"""
    out = []
    for sp in specs:
        oid, status = sp[0], sp[1]
        out.append({"overflow_id": oid, "company_name": "Thames Water", "status": status,
                    "status_start_utc": pd.Timestamp("2026-12-10T08:00Z"),
                    "latest_event_start_utc": pd.Timestamp("2026-12-10T08:00Z"),
                    "latest_event_end_utc": pd.NaT,
                    "last_updated_utc": pd.Timestamp(sp[2] if len(sp) > 2 else lu),
                    "latitude": 51.44, "longitude": -1.58, "receiving_water": "River Kennet"})
    return pd.DataFrame(out)


def test_only_changes_are_written_and_feed_stamp_is_not_a_change(tmp_path):
    p1 = nrt_store.record(tmp_path, T0, "TWL", rows(("A", 0), ("B", 0)))
    assert (p1["new"], p1["changed"]) == ("2", "0")
    # 15 min later: the feed-wide stamp moved on every row (Thames behaviour), only B changed.
    t1 = T0 + timedelta(minutes=15)
    p2 = nrt_store.record(tmp_path, t1, "TWL", rows(("A", 0), ("B", 1), lu=t1))
    assert (p2["new"], p2["changed"], p2["removed"]) == ("0", "1", "0")
    # A disappears, C appears.
    t2 = T0 + timedelta(minutes=30)
    p3 = nrt_store.record(tmp_path, t2, "TWL", rows(("B", 1), ("C", -1), lu=t2))
    assert (p3["new"], p3["changed"], p3["removed"]) == ("1", "0", "1")
    ch = pd.read_csv(tmp_path / "changes" / "2026" / "2026-12-11.csv", dtype=str, keep_default_na=False)
    assert len(ch) == 5


def test_failed_poll_leaves_state_and_is_logged(tmp_path):
    nrt_store.record(tmp_path, T0, "TWL", rows(("A", 0)))
    p = nrt_store.record(tmp_path, T0 + timedelta(minutes=15), "TWL", None, "HTTPError: 503")
    assert p["status"] == "failed"
    assert len(pd.read_csv(tmp_path / "state.csv")) == 1


def test_rebuild_matches_original_polls(tmp_path):
    t1, t2 = T0 + timedelta(minutes=15), T0 + timedelta(minutes=30)
    polls = {
        T0: rows(("A", 0), ("B", 0), ("D", 0, "2026-11-01T00:00Z")),
        t1: rows(("A", 0), ("B", 1), ("D", 0, "2026-11-01T00:00Z"), lu=t1),
        t2: rows(("B", 1), ("D", 0, "2026-11-02T00:00Z"), lu=t2),
    }
    for t, df in polls.items():
        nrt_store.record(tmp_path, t, "TWL", df)
    nrt_store.record(tmp_path, t2 + timedelta(minutes=15), "TWL", None, "timeout")  # not rebuilt
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    got = con.execute(nrt_store.rebuild(con, tmp_path) + " ORDER BY 1, 3").df()
    assert len(got) == 3 + 3 + 2
    by = {(r.fetched_at_utc, r.overflow_id): r for r in got.itertuples()}
    assert by[(pd.Timestamp(t1), "B")].status == 1
    assert by[(pd.Timestamp(t1), "A")].last_updated_utc == pd.Timestamp(t1)    # follows feed stamp
    assert by[(pd.Timestamp(t2), "D")].last_updated_utc == pd.Timestamp("2026-11-02T00:00Z")  # own stamp
    assert (pd.Timestamp(t2), "A") not in by
    assert pd.isna(by[(pd.Timestamp(T0), "A")].latest_event_end_utc)


def test_duplicate_ids_in_one_poll_are_kept(tmp_path):
    df = rows(("SWS90141", 0), ("SWS90141", 1))
    nrt_store.record(tmp_path, T0, "SWS", df)
    p = nrt_store.record(tmp_path, T0 + timedelta(minutes=15), "SWS", df)
    assert p["changed"] == "0" and p["rows"] == "2"


def test_cli_poll_then_load_skips_polls_already_held(tmp_path, fake_http):
    store, data = tmp_path / "store", tmp_path / "data"
    assert main(["nrt-poll", "--store", str(store)]) == 0
    assert main(["nrt-poll", "--store", str(store)]) == 0
    polls = pd.read_csv(store / "polls.csv")
    assert set(polls["company_code"]) == {"TWL", "SWS"} and (polls["status"] == "ok").all()
    assert main(["nrt-load", "--store", str(store), "--data-dir", str(data)]) == 0
    assert main(["nrt-load", "--store", str(store), "--data-dir", str(data)]) == 0  # idempotent
    con = db.connect(data / "warehouse.duckdb")
    n_polls = polls.drop_duplicates(["fetched_at_utc", "company_code"]).shape[0]
    assert con.execute("SELECT count(*) FROM nrt_snapshot").fetchone()[0] == 3 * n_polls
    con.close()
