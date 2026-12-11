"""Compact, append-only archive of live-feed polls (used by the scheduled cloud poller).

Storing every poll in full would be ~150k rows a day, almost all repeats. Instead each poll is
compared with the last known state of every overflow and only rows that changed are written.
Every poll is still logged, so the full per-poll table (`nrt_snapshot`) can be rebuilt exactly,
with one documented exception for `last_updated_utc` (below).

Layout of the store directory (plain CSV so git can diff and compress it):

    polls.csv                  one line per company per poll: when, ok/failed, row count, changes,
                               and the feed-wide refresh stamp (see below)
    changes/YYYY/YYYY-MM-DD.csv rows that are new, changed or removed at a poll (UTC date of poll)
    state.csv                  the latest row of every overflow, used for the next comparison

Row key: (company_code, overflow_id, dup). `dup` numbers rows that share an overflow ID within one
poll (the Southern feed repeats some SWS9xxxx IDs), after sorting on every column.

`last_updated_utc`: on the Thames feed it is a feed-wide refresh stamp that moves on every row
every ~15 min (checked on the Mac's 156 polls, 3-11 Dec 2026: one value per poll, spread at most
1 s). Treating that as a change would rewrite all 573 rows each poll. So each poll records the
modal value as `feed_last_updated_utc`, and a row whose value is within LU_TOLERANCE_S of it is
stored as "~" (follows the feed stamp). On rebuild such rows get the poll's modal value, so they
can differ from the original by up to LU_TOLERANCE_S seconds. Rows outside the tolerance (all of
Southern's, whose stamps are per-overflow) keep their exact value.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .nrt import DATE_COLS, FIELDS

log = logging.getLogger(__name__)

LU_TOLERANCE_S = 5
FOLLOWS = "~"
KEY = ["company_code", "overflow_id", "dup"]
VALUE_COLS = [c for c in FIELDS.values() if c != "overflow_id"]  # includes last_updated_utc
CHANGE_COLS = ["fetched_at_utc", "change", *KEY, *VALUE_COLS]
POLL_COLS = ["fetched_at_utc", "company_code", "status", "rows", "new", "changed", "removed",
             "feed_last_updated_utc", "error"]
STATE_COLS = [*KEY, *VALUE_COLS]


def _iso(ts) -> str:
    return pd.Timestamp(ts).tz_convert("UTC").isoformat()


def _canon_value(col: str, v) -> str:
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return ""
    if col in DATE_COLS:
        return _iso(v)
    if col in ("latitude", "longitude"):
        return repr(float(v))
    if col == "status":
        return str(int(v))
    return str(v)


def canonical(df: pd.DataFrame, company: str) -> tuple[pd.DataFrame, str]:
    """Feed rows (as nrt.snapshot returns them, any subset of columns) -> strings + feed stamp."""
    out = pd.DataFrame({c: [_canon_value(c, v) for v in df[c]] if c in df else [""] * len(df)
                        for c in ["overflow_id", *VALUE_COLS]})
    out["company_code"] = company
    lu = pd.to_datetime(df["last_updated_utc"], utc=True) if "last_updated_utc" in df else pd.Series(dtype="datetime64[ns, UTC]")
    feed_lu = ""
    if lu.notna().any():
        mode = lu.mode().min()
        feed_lu = _iso(mode)
        near = (lu - mode).abs().dt.total_seconds() <= LU_TOLERANCE_S
        out.loc[near.fillna(False).to_numpy(), "last_updated_utc"] = FOLLOWS
    out = out.sort_values(["overflow_id", *VALUE_COLS], kind="mergesort").reset_index(drop=True)
    out["dup"] = out.groupby("overflow_id").cumcount().astype(str)
    return out[STATE_COLS], feed_lu


def _read(path: Path, cols: list[str]) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=cols)
    return pd.read_csv(path, dtype=str, keep_default_na=False)[cols]


def _append(path: Path, df: pd.DataFrame) -> None:
    if df.empty:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, mode="a", header=not path.exists(), index=False, lineterminator="\n")


def diff(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """Rows of `new` that are new or changed versus `old`, plus keys only in `old` (removed)."""
    m = old.merge(new, on=KEY, how="outer", suffixes=("_old", ""), indicator=True)
    differs = pd.concat([m[c] != m[f"{c}_old"] for c in VALUE_COLS], axis=1).any(axis=1)
    m["change"] = m["_merge"].map({"right_only": "new", "left_only": "removed", "both": "changed"})
    m = m[(m["_merge"] != "both") | differs]
    out = m[["change", *KEY, *VALUE_COLS]].astype(object).fillna("")
    out.loc[out["change"] == "removed", VALUE_COLS] = ""
    return out.sort_values(KEY).reset_index(drop=True)


def record(store: Path, fetched: datetime, company: str, rows: pd.DataFrame | None,
           error: str = "") -> dict:
    """Add one company's poll to the store. rows=None means the fetch failed (state untouched)."""
    store = Path(store)
    t = _iso(fetched)
    poll = dict.fromkeys(POLL_COLS, "")
    poll.update(fetched_at_utc=t, company_code=company)
    if rows is None:
        poll.update(status="failed", error=error.replace("\n", " ")[:300])
        _append(store / "polls.csv", pd.DataFrame([poll], columns=POLL_COLS))
        return poll
    new, feed_lu = canonical(rows, company)
    state = _read(store / "state.csv", STATE_COLS)
    mine = state["company_code"] == company
    ch = diff(state[mine], new)
    ch.insert(0, "fetched_at_utc", t)
    _append(store / "changes" / t[:4] / f"{t[:10]}.csv", ch[CHANGE_COLS])
    pd.concat([state[~mine], new]).sort_values(KEY).to_csv(
        store / "state.csv", index=False, lineterminator="\n")
    counts = ch["change"].value_counts()
    poll.update(status="ok", rows=str(len(new)), feed_last_updated_utc=feed_lu,
                **{k: str(int(counts.get(k, 0))) for k in ("new", "changed", "removed")})
    _append(store / "polls.csv", pd.DataFrame([poll], columns=POLL_COLS))
    return poll


def poll(s, store: Path) -> list[dict]:
    """Fetch every in-scope feed once and record it. Returns one summary per company."""
    from .nrt import fetch_layer  # local import keeps tests free to monkeypatch

    store = Path(store)
    store.mkdir(parents=True, exist_ok=True)
    fetched = datetime.now(timezone.utc).replace(microsecond=0)
    out = []
    for code, url in s.section("nrt")["feeds"].items():
        if not s.in_scope(code):
            continue
        try:
            rows = pd.DataFrame.from_records(fetch_layer(url), columns=list(FIELDS.values()))
            for c in DATE_COLS:
                rows[c] = pd.to_datetime(rows[c], unit="ms", utc=True)
        except Exception as e:  # one broken feed must not stop the others
            log.error("NRT feed %s failed: %s", code, e)
            out.append(record(store, fetched, code, None, f"{type(e).__name__}: {e}"))
            continue
        out.append(p := record(store, fetched, code, rows))
        log.info("nrt %s: %s rows, %s new, %s changed, %s removed",
                 code, p["rows"], p["new"], p["changed"], p["removed"])
    return out


REBUILD_SQL = """
WITH polls AS (
    -- one row per poll even if a poll was logged twice in the same second
    SELECT CAST(fetched_at_utc AS TIMESTAMPTZ) AS fetched_at_utc, company_code,
           max(NULLIF(feed_last_updated_utc, '')) AS feed_lu
    FROM read_csv('{polls}', all_varchar = true, header = true) WHERE status = 'ok' GROUP BY ALL),
ch AS (
    SELECT * REPLACE (CAST(fetched_at_utc AS TIMESTAMPTZ) AS fetched_at_utc)
    FROM read_csv('{changes}', all_varchar = true, header = true, union_by_name = true)),
grid AS (
    SELECT p.*, k.overflow_id, k.dup
    FROM polls p JOIN (SELECT DISTINCT company_code, overflow_id, dup FROM ch) k USING (company_code)),
cur AS (
    SELECT g.fetched_at_utc, g.company_code, g.overflow_id, g.feed_lu, c.* EXCLUDE (fetched_at_utc, company_code, overflow_id, dup)
    FROM grid g ASOF JOIN ch c
      ON g.company_code = c.company_code AND g.overflow_id = c.overflow_id AND g.dup = c.dup
     AND g.fetched_at_utc >= c.fetched_at_utc)
SELECT fetched_at_utc, company_code,
       NULLIF(overflow_id, '') AS overflow_id,
       NULLIF(company_name, '') AS company_name,
       CAST(NULLIF(status, '') AS INTEGER) AS status,
       CAST(NULLIF(status_start_utc, '') AS TIMESTAMPTZ) AS status_start_utc,
       CAST(NULLIF(latest_event_start_utc, '') AS TIMESTAMPTZ) AS latest_event_start_utc,
       CAST(NULLIF(latest_event_end_utc, '') AS TIMESTAMPTZ) AS latest_event_end_utc,
       CAST(CASE last_updated_utc WHEN '{follows}' THEN feed_lu ELSE NULLIF(last_updated_utc, '') END
            AS TIMESTAMPTZ) AS last_updated_utc,
       CAST(NULLIF(latitude, '') AS DOUBLE) AS latitude,
       CAST(NULLIF(longitude, '') AS DOUBLE) AS longitude,
       NULLIF(receiving_water, '') AS receiving_water
FROM cur WHERE change <> 'removed'
"""


def rebuild(con, store: Path) -> str:
    """Return SQL that expands the store back into nrt_snapshot rows (one per overflow per poll)."""
    store = Path(store)
    return REBUILD_SQL.format(polls=(store / "polls.csv").as_posix(),
                              changes=(store / "changes" / "*" / "*.csv").as_posix(),
                              follows=FOLLOWS)


def load(con, store: Path) -> int:
    """Insert polls from the store that the warehouse does not already hold. Returns rows added."""
    store = Path(store)
    if not (store / "polls.csv").exists() or not list((store / "changes").glob("*/*.csv")):
        log.warning("no NRT store at %s", store)
        return 0
    before = con.execute("SELECT count(*) FROM nrt_snapshot").fetchone()[0]
    con.execute(f"""
        INSERT INTO nrt_snapshot BY NAME
        SELECT r.* FROM ({rebuild(con, store)}) r
        WHERE NOT EXISTS (SELECT 1 FROM nrt_snapshot s
                          WHERE s.company_code = r.company_code AND s.fetched_at_utc = r.fetched_at_utc)
    """)
    return con.execute("SELECT count(*) FROM nrt_snapshot").fetchone()[0] - before
