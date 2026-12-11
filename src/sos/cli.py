"""Single entry point:  uv run sos ingest  [--steps ...] [--companies TWL,SWS|all] [--refresh]"""
from __future__ import annotations

import argparse
import logging
import sys
import uuid
from datetime import datetime, timezone

from . import db, ea_annual, ea_startstop, nrt, nrt_store, rainfall
from .config import load_settings

log = logging.getLogger("sos")
ALL_STEPS = ["startstop", "annual", "nrt", "rainfall"]
TABLES = ["ea_startstop_events", "ea_annual_return", "nrt_snapshot", "rain_station",
          "overflow_rain_station", "rain_reading"]
STEP_TABLES = {
    "startstop": ["ea_startstop_events"],
    "annual": ["ea_annual_return"],
    "nrt": ["nrt_snapshot"],
    "rainfall": ["rain_station", "overflow_rain_station", "rain_reading"],
}


def run_ingest(args) -> int:
    s = load_settings(args.companies, args.data_dir)
    steps = ALL_STEPS if args.steps == "all" else [x.strip() for x in args.steps.split(",")]
    run_id = uuid.uuid4().hex[:12]
    started = datetime.now(timezone.utc)
    log.info("run %s: steps=%s companies=%s db=%s", run_id, steps, s.companies, s.db_path)
    con = db.connect(s.db_path)
    failures = []

    def step(name, fn):
        if name not in steps:
            return
        try:
            fn()
        except Exception as e:  # keep going; report at the end
            log.exception("step %s failed: %s", name, e)
            failures.append(name)

    def do_startstop():
        paths = ea_startstop.fetch(s, refresh=args.refresh)
        df = ea_startstop.build(s, paths)
        n = db.replace_where(con, "ea_startstop_events", df, "source_zip", [p.name for p in paths])
        log.info("ea_startstop_events: %d rows", n)

    def do_annual():
        paths = ea_annual.fetch(s, refresh=args.refresh)
        df = ea_annual.build(s, paths)
        years = [int(y) for y in s.section("ea_annual")["files"]]
        n = db.replace_where(con, "ea_annual_return", df, "report_year", years)
        log.info("ea_annual_return: %d rows", n)

    def do_nrt():
        df = nrt.snapshot(s)
        n = db.insert(con, "nrt_snapshot", df)
        log.info("nrt_snapshot: +%d rows", n)

    def do_rain():
        cfg = s.section("rainfall")
        st = rainfall.stations(s)
        db.replace_all(con, "rain_station", st)
        ov = con.execute("""
            SELECT DISTINCT overflow_id, outlet_easting AS easting, outlet_northing AS northing
            FROM ea_annual_return WHERE company_code IN (SELECT unnest(?))""", [s.companies]).df()
        if ov.empty:
            log.warning("no overflow coordinates yet; run the 'annual' step first")
            return
        links = rainfall.nearest_station_links(ov, st, cfg["max_station_distance_m"])
        db.replace_all(con, "overflow_rain_station", links)
        used = st[st["station_id"].isin(links["station_id"])]
        measures = used["measure_daily"].dropna().tolist()
        if cfg.get("include_15min"):
            measures += used["measure_15min"].dropna().tolist()
        log.info("rainfall: %d stations within %dm, %d measures", len(used),
                 cfg["max_station_distance_m"], len(measures))
        rd = rainfall.readings(s, measures, refresh=args.refresh)
        n = db.insert(con, "rain_reading", rd, or_replace=True)
        log.info("rain_reading: %d rows upserted", n)

    step("startstop", do_startstop)
    step("annual", do_annual)
    step("nrt", do_nrt)
    step("rainfall", do_rain)

    db.create_views(con)
    # Only re-export what this run could have changed (keeps 15-minute NRT polls cheap).
    touched = [t for st, ts in STEP_TABLES.items() if st in steps for t in ts]
    db.export_parquet(con, s.parquet_dir, touched)
    con.execute("INSERT INTO ingest_run VALUES (?, ?, ?, ?, ?, ?)",
                [run_id, started, datetime.now(timezone.utc), ",".join(steps), ",".join(s.companies),
                 f"failed: {','.join(failures)}" if failures else "ok"])
    for t in TABLES:
        log.info("%-24s %10d rows", t, con.execute(f"SELECT count(*) FROM {t}").fetchone()[0])
    con.close()
    if failures:
        log.error("finished with failed steps: %s", failures)
        return 1
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="sos", description="Storm overflow scorecard")
    sub = p.add_subparsers(dest="cmd", required=True)
    ing = sub.add_parser("ingest", help="download, normalise and load sources into DuckDB")
    ing.add_argument("--steps", default="all", help=f"comma list of {ALL_STEPS} or 'all'")
    ing.add_argument("--companies", default=None, help="e.g. TWL,SWS or 'all' (default: config)")
    ing.add_argument("--refresh", action="store_true", help="re-download files even if cached")
    ing.add_argument("--data-dir", default=None)
    ing.add_argument("-v", "--verbose", action="store_true")
    an = sub.add_parser("analyse", help="12/24 recount, reconciliation, monitor flags")
    an.add_argument("--data-dir", default=None)
    an.add_argument("--csv", action="store_true", help="also write report CSVs to data/reports/")
    an.add_argument("-v", "--verbose", action="store_true")
    for name, hlp in [("model", "Day 3: spill vs rainfall model and long-record rain evidence"),
                      ("validate", "Day 4: checks on flagged cases (needs analyse and model first)"),
                      ("raincheck", "check the Hydrology daily-total window and timezone against 15-min data")]:
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument("--data-dir", default=None)
        sp.add_argument("--csv", action="store_true", help="also write report CSVs to data/reports/")
        sp.add_argument("-v", "--verbose", action="store_true")
    sc = sub.add_parser("score", help="data-quality scorecard per overflow and company (needs analyse, model, validate)")
    sc.add_argument("--year", type=int, default=None, help="annual-return year to score (default: config, 2025)")
    sc.add_argument("--data-dir", default=None)
    sc.add_argument("--csv", action="store_true", help="also write report CSVs to data/reports/")
    sc.add_argument("-v", "--verbose", action="store_true")
    npl = sub.add_parser("nrt-poll", help="poll the live feeds once into a compact CSV store (the cloud poller)")
    npl.add_argument("--store", required=True, help="store directory, e.g. a checkout of the nrt-data branch")
    npl.add_argument("--companies", default=None, help="e.g. TWL,SWS or 'all' (default: config)")
    npl.add_argument("-v", "--verbose", action="store_true")
    nld = sub.add_parser("nrt-load", help="load polls from a CSV store into nrt_snapshot (skips polls already held)")
    nld.add_argument("--store", required=True)
    nld.add_argument("--data-dir", default=None)
    nld.add_argument("-v", "--verbose", action="store_true")
    se = sub.add_parser("sensitivity", help="how grades shift under other scorecard weights (needs score)")
    se.add_argument("--draws", type=int, default=2000, help="random Dirichlet weightings to try")
    se.add_argument("--seed", type=int, default=0)
    se.add_argument("--alpha", type=float, default=1.0,
                    help="Dirichlet concentration: 1 = any weighting equally likely, larger = closer to equal")
    se.add_argument("--data-dir", default=None)
    se.add_argument("--csv", action="store_true", help="also write report CSVs to data/reports/")
    se.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    if args.cmd == "ingest":
        return run_ingest(args)
    if args.cmd == "analyse":
        return run_analyse(args)
    if args.cmd == "nrt-poll":
        res = nrt_store.poll(load_settings(args.companies), args.store)
        return 0 if res and any(r["status"] == "ok" for r in res) else 1
    if args.cmd == "nrt-load":
        s = load_settings(None, args.data_dir)
        con = db.connect(s.db_path)
        n = nrt_store.load(con, args.store)
        db.export_parquet(con, s.parquet_dir, ["nrt_snapshot"])
        log.info("nrt_snapshot: +%d rows from %s", n, args.store)
        con.close()
        return 0
    if args.cmd == "score":
        return run_score(args)
    if args.cmd == "sensitivity":
        return run_sensitivity(args)
    if args.cmd in ("model", "validate", "raincheck"):
        return run_day34(args)
    return 2


REPORT_VIEWS = ["v_reconciliation_totals", "v_reconciliation_summary", "v_rule_variant_fit",
                "v_monitor_flag_summary", "v_nrt_summary", "v_nrt_latest_event_check",
                "fct_reconciliation", "fct_monitor_flags", "nrt_monitor_summary",
                "nrt_latest_event_check"]


def run_analyse(args) -> int:
    from . import analyse
    s = load_settings(None, args.data_dir)
    con = db.connect(s.db_path)
    db.create_views(con)
    analyse.run(con)
    if args.csv:
        out = s.data_dir / "reports"
        out.mkdir(parents=True, exist_ok=True)
        for v in REPORT_VIEWS:
            con.execute(f"COPY (SELECT * FROM {v}) TO '{(out / (v + '.csv')).as_posix()}' (HEADER)")
        log.info("reports written to %s", out)
    for v in REPORT_VIEWS[:6]:
        df = con.execute(f"SELECT * FROM {v}").df()
        print(f"\n== {v}\n{df.to_string(index=False)}")
    con.close()
    return 0


def _write(con, s, names, csv: bool, show: int = 25):
    out = s.data_dir / "reports"
    out.mkdir(parents=True, exist_ok=True)
    have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    for v in names:
        if v not in have:
            print(f"\n== {v}: (empty)")
            continue
        df = con.execute(f"SELECT * FROM {v}").df()
        if csv:
            df.to_csv(out / f"{v}.csv", index=False)
        print(f"\n== {v} ({len(df)} rows)" + (f"\n{df.head(show).to_string(index=False)}" if show else ""))


def run_score(args) -> int:
    import pandas as pd
    from . import scorecard
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.max_colwidth", 140)
    s = load_settings(None, args.data_dir)
    cfg = dict(s.raw.get("scorecard", {}) or {})
    if args.year:
        cfg["year"] = args.year
    con = db.connect(s.db_path)
    try:
        out = scorecard.run(con, cfg)
        if not out:
            return 1
        scorecard.export_dashboard(con, s.data_dir / "dashboard")
        _write(con, s, ["score_company", "score_flag_summary"], args.csv, show=100)
        _write(con, s, ["score_overflow", "score_flags"], args.csv, show=0)
        print("\n== lowest-scoring overflows")
        print(out["score_overflow"].sort_values("overall").head(15)[
            ["company_code", "overflow_id", "site_name_ea", "overall", "grade", *scorecard.COMPONENTS, "suspect_flags"]
        ].round(1).to_string(index=False))
    finally:
        con.close()
    return 0


def run_sensitivity(args) -> int:
    """Reads the score_overflow snapshot that `sos score` writes, so it never opens the live
    DuckDB file (the poller writes to it)."""
    import pandas as pd
    from . import sensitivity
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    s = load_settings(None, args.data_dir)
    src = s.data_dir / "dashboard" / "score_overflow.parquet"
    if not src.exists():
        log.error("%s not found: run `sos score` first", src)
        return 1
    cfg = dict(s.raw.get("scorecard", {}) or {})
    out = sensitivity.run(pd.read_parquet(src), cfg, draws=args.draws, seed=args.seed, alpha=args.alpha)
    rep = s.data_dir / "reports"
    rep.mkdir(parents=True, exist_ok=True)
    for name, df in out.items():
        if args.csv:
            df.to_csv(rep / f"{name}.csv", index=False)
    sch = out["sens_schemes"]
    print("\n== named weighting schemes, per company")
    print(sch[sch.company_code != "ALL"][["scheme", "company_code", "score", "score_change", "company_grade",
                                          "grade_A", "grade_B", "grade_C", "grade_D", "grade_E",
                                          "overflows_changing_grade", "d_or_e", "d_or_e_also_in_baseline",
                                          "spearman_vs_equal"]].round(3).to_string(index=False))
    print(f"\n== {args.draws} random Dirichlet({args.alpha:g}) weightings, per company")
    print(out["sens_random_company"].round(3).to_string(index=False))
    print(out["sens_random_summary"].to_string(index=False))
    st = out["sens_overflow_stability"]
    print("\n== overflows graded D or E under any random weighting")
    print(st[st.share_d_or_e > 0].drop(columns=[c for c in ["site_name_ea"] if c in st]).round(2).to_string(index=False))
    return 0


def run_day34(args) -> int:
    import pandas as pd
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    s = load_settings(None, args.data_dir)
    cfg = s.raw.get("rain_model", {})
    con = db.connect(s.db_path)
    try:
        if args.cmd == "model":
            from . import rainmodel
            rainmodel.run(con, cfg)
            _write(con, s, ["fct_rain_model_coef", "fct_rain_model_score"], args.csv)
            _write(con, s, ["fct_rain_response", "fct_long_record_rain"], args.csv, show=0)
            con.execute("DROP VIEW IF EXISTS v_rain_response_summary")
            con.execute("""CREATE VIEW v_rain_response_summary AS
                SELECT company_code, year, response_type, count(*) AS overflows,
                       sum(spill_start_days) AS spill_start_days, sum(dry_day_starts) AS dry_day_starts
                FROM fct_rain_response GROUP BY ALL ORDER BY ALL""")
            con.execute("DROP VIEW IF EXISTS v_long_record_summary")
            con.execute("""CREATE VIEW v_long_record_summary AS
                SELECT company_code, rain_reading, count(*) AS records, round(sum(days)) AS total_days,
                       count(*) FILTER (WHERE company_cites_groundwater) AS company_cites_groundwater
                FROM fct_long_record_rain GROUP BY ALL ORDER BY ALL""")
            _write(con, s, ["v_rain_response_summary", "v_long_record_summary"], args.csv, show=100)
            if args.csv:
                con.execute("SELECT * FROM fct_overflow_day").df().to_parquet(s.data_dir / "reports" / "fct_overflow_day.parquet")
        elif args.cmd == "validate":
            from . import validate
            res = validate.run(con)
            _write(con, s, list(res), args.csv, show=40)
        else:
            from . import rainmodel
            fit, dst = rainmodel.raincheck(con, s)
            if args.csv:
                (s.data_dir / "reports").mkdir(parents=True, exist_ok=True)
                fit.to_csv(s.data_dir / "reports" / "raincheck_fit.csv", index=False)
            if not fit.empty:
                print(fit.groupby(["fifteen_min_stamp", "hypothesis", fit["period"].str[5:7].rename("month")])
                      [["share_within_0_2mm", "mean_abs_diff_mm"]].mean().round(3).to_string())
            print(dst.to_string(index=False))
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
