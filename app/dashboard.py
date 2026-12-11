"""Storm overflow data-quality scorecard: Streamlit dashboard.

Run:  make dashboard      (or: uv run --extra dashboard streamlit run app/dashboard.py)

Reads the Parquet snapshot that `sos score` writes to data/dashboard/, never the live DuckDB
file, so it can stay open while the near-real-time poller writes.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
SNAP = Path(os.environ.get("SOS_DASHBOARD_DIR", ROOT / "data" / "dashboard"))
DOC = ROOT / "docs" / "SCORECARD.md"

COMPANY = {"SWS": "Southern Water", "TWL": "Thames Water"}
# Fixed categorical order (company identity never changes colour with filters).
COMPANY_COLOUR = alt.Scale(domain=["Southern Water", "Thames Water"], range=["#257de0", "#f47230"])
COMPONENTS = {"count_agreement": "Count agreement", "completeness": "Completeness", "live_feed": "Live feed",
              "location": "Location", "rain_independence": "Rain independence"}
GRADES = ["A", "B", "C", "D", "E", "not graded"]
RAIN = "#84b9f3"          # sequential blue, light step: magnitude of a single measure
DAY_KIND = alt.Scale(domain=["spilling (continued)", "spill started", "spill started on a dry day"],
                     range=["#b4b4b4", "#f47230", "#6a4ce2"])

CAVEAT = ("**Every flag says *suspect*, not *faulty*.** A flag means the published data needs checking. "
          "Groundwater, tide-locking and high river levels can make a working monitor look rain-independent; "
          "where the company's own stated reason for high spills cites groundwater, the flag says so. "
          "The score measures how far the published data can be trusted, not how much an overflow spills.")

st.set_page_config(page_title="Storm overflow data scorecard", page_icon="🌧️", layout="wide")


# ------------------------------------------------------------------ data
@st.cache_resource
def _con():
    con = duckdb.connect()
    for p in SNAP.glob("*.parquet"):
        con.execute(f"CREATE VIEW {p.stem} AS SELECT * FROM read_parquet('{p.as_posix()}')")
    return con


@st.cache_data
def q(sql: str, params: tuple = ()) -> pd.DataFrame:
    return _con().execute(sql, list(params)).df()


def have(name: str) -> bool:
    return (SNAP / f"{name}.parquet").exists()


if not have("score_overflow"):
    st.error(f"No dashboard snapshot in `{SNAP}`. Run `make analyse model validate score` first.")
    st.stop()

meta = json.loads((SNAP / "meta.json").read_text()) if (SNAP / "meta.json").exists() else {}
YEAR = meta.get("score_year", 2025)

ov = q("SELECT * FROM score_overflow")
ov["company"] = ov["company_code"].map(COMPANY).fillna(ov["company_code"])
fl = q("SELECT * FROM score_flags")
fl["company"] = fl["company_code"].map(COMPANY).fillna(fl["company_code"])
comp = q("SELECT * FROM score_company")
comp["company"] = comp["company_code"].map(COMPANY).fillna(comp["company_code"])


SHORT_FLAG = {
    "count_disagrees": "count", "duration_disagrees": "duration", "low_monitor_uptime": "low uptime",
    "malformed_records": "malformed", "duplicate_records": "duplicates",
    "missing_from_live_feed": "not in feed", "feed_uses_different_id": "feed ID",
    "feed_offline": "offline", "feed_offline_while_discharging": "offline + spilling",
    "feed_event_not_in_ea": "feed event", "location_mismatch": "location",
    "excess_spill_starts": "excess starts", "dry_day_spill_starts": "dry starts",
    "rain_decoupled": "rain decoupled", "long_discharge_in_dry_weather": "long dry discharge",
}


def short_flag(flag: str) -> str:
    k = flag.removeprefix("suspect_")
    return SHORT_FLAG.get(k, k.replace("_", " "))


def show_flags(f: pd.DataFrame):
    for r in f.itertuples(index=False):
        st.markdown(f"- **{r.flag.removeprefix('suspect_').replace('_', ' ')}** "
                    f"({COMPONENTS.get(r.component, r.component).lower()}): {r.evidence}")


def label(row) -> str:
    name = row.site_name_ea if isinstance(row.site_name_ea, str) and row.site_name_ea.strip() not in ("", "N/A") else "(no site name)"
    return f"{row.overflow_id} · {name} · grade {row.grade}"


# ------------------------------------------------------------------ pages
def page_overview():
    st.title("Storm overflow data scorecard")
    st.caption(f"{YEAR} annual returns checked against EA start/stop data, company live feeds and rainfall. "
               f"Rain evidence runs through the latest start/stop data. Snapshot built {meta.get('built_utc', '?')} UTC.")
    st.info(CAVEAT)

    cols = st.columns(len(comp))
    for c, r in zip(cols, comp.itertuples(index=False)):
        with c:
            st.subheader(r.company)
            a, b, d = st.columns(3)
            a.metric("Score", f"{r.score:.1f}", help="Mean of the company's overflow scores (each overflow counts once)")
            b.metric("Grade", r.grade)
            d.metric("Flagged", f"{r.overflows_with_flags}/{r.overflows}",
                     help="Overflows with at least one suspect flag / overflows in the annual return")
            st.caption(f"Live-feed IDs in no annual return: {r.feed_ids_not_in_any_return}")

    st.markdown("#### Component scores")
    st.caption("Mean score per check (0–100). The count of overflows each check could be applied to is in the tooltip.")
    rows = []
    for r in comp.itertuples(index=False):
        for k, v in COMPONENTS.items():
            rows.append({"company": r.company, "component": v, "mean": getattr(r, f"{k}_mean"),
                         "scored": getattr(r, f"{k}_scored")})
    cm = pd.DataFrame(rows)
    bar = alt.Chart(cm).mark_bar(cornerRadiusEnd=4).encode(
        y=alt.Y("component:N", title=None, sort=list(COMPONENTS.values()), axis=alt.Axis(labelLimit=200)),
        yOffset=alt.YOffset("company:N", sort=list(COMPANY.values())),
        x=alt.X("mean:Q", title="Mean score", scale=alt.Scale(domain=[0, 100])),
        color=alt.Color("company:N", scale=COMPANY_COLOUR, legend=alt.Legend(title=None, orient="top")),
        tooltip=[alt.Tooltip("company:N", title="Company"), alt.Tooltip("component:N", title="Check"),
                 alt.Tooltip("mean:Q", title="Mean score", format=".1f"),
                 alt.Tooltip("scored:Q", title="Overflows scored")])
    txt = bar.mark_text(align="left", dx=4, color="gray").encode(text=alt.Text("mean:Q", format=".1f"), color=alt.value("gray"))
    st.altair_chart((bar + txt).properties(height=320), width="stretch")

    st.markdown("#### Grades")
    g = ov.groupby(["company", "grade"]).size().rename("overflows").reset_index()
    ch = alt.Chart(g).mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("grade:N", sort=GRADES, title="Grade", axis=alt.Axis(labelAngle=0)),
        xOffset=alt.XOffset("company:N"),
        y=alt.Y("overflows:Q", title="Overflows"),
        color=alt.Color("company:N", scale=COMPANY_COLOUR, legend=alt.Legend(title=None, orient="top")),
        tooltip=["company", "grade", "overflows"])
    lab = ch.mark_text(dy=-6, color="gray", fontSize=11).encode(text="overflows:Q", color=alt.value("gray"))
    st.altair_chart((ch + lab).properties(height=260), width="stretch")
    st.caption("A ≥ 90 · B ≥ 75 · C ≥ 60 · D ≥ 40 · E < 40. Fewer than 3 checks possible: not graded.")
    st.markdown("#### Suspect flags raised")
    if have("score_flag_summary"):
        fs = q("SELECT * FROM score_flag_summary")
        fs["company"] = fs["company_code"].map(COMPANY)
        fs["check"] = fs["component"].map(COMPONENTS)
        fs["flag"] = fs["flag"].str.removeprefix("suspect_").str.replace("_", " ")
        pv = fs.pivot_table(index=["check", "flag"], columns="company", values="overflows", fill_value=0)
        st.dataframe(pv, width="stretch")


def page_suspects():
    st.title("Suspect monitors")
    st.info(CAVEAT)
    c1, c2, c3 = st.columns([2, 3, 1])
    companies = c1.pills("Company", list(COMPANY.values()), selection_mode="multi", default=list(COMPANY.values())) or []
    comps = c2.multiselect("Check", list(COMPONENTS.values()), default=["Rain independence", "Completeness"],
                           help="Rain independence and completeness are the checks that point at the monitor itself.")
    min_n = c3.number_input("At least this many flags", 1, 10, 1)
    keys = [k for k, v in COMPONENTS.items() if v in comps]
    f = fl[fl["company"].isin(companies) & fl["component"].isin(keys)]
    agg = f.groupby(["company", "overflow_id"]).agg(
        flags=("flag", "count"), which=("flag", lambda s: ", ".join(sorted(set(short_flag(x) for x in s)))),
        groundwater=("evidence", lambda s: s.str.contains("groundwater").any())).reset_index()
    agg = agg[agg["flags"] >= min_n].merge(
        ov[["overflow_id", "site_name_ea", "overall", "grade", "rain_independence", "completeness"]], on="overflow_id")
    agg = agg.sort_values(["flags", "overall"], ascending=[False, True])
    st.caption(f"{len(agg)} overflows. Click a row to see its evidence and its spills against rainfall.")
    ev = st.dataframe(
        agg[["overflow_id", "site_name_ea", "grade", "overall", "flags", "which", "groundwater"]],
        hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        column_config={
            "overflow_id": "Overflow", "grade": "Grade",
            "overall": st.column_config.NumberColumn("Score", format="%.1f"),
            "flags": "Flags", "which": st.column_config.TextColumn(
                "Suspect flags", width="large",
                help="Short names. Click the row for the full flag names and the evidence."),
            "site_name_ea": st.column_config.TextColumn("Site", width="medium"),
            "groundwater": st.column_config.CheckboxColumn("Company cites groundwater",
                                                           help="The company's stated reason for high spills mentions groundwater or infiltration"),
        })
    sel = ev.selection.rows if ev and ev.selection else []
    if sel:
        oid = agg.iloc[sel[0]]["overflow_id"]
        st.session_state["drill"] = oid
        site = agg.iloc[sel[0]]["site_name_ea"]
        st.markdown(f"##### Evidence for {oid}" + (f" ({site})" if isinstance(site, str) and site.strip() else ""))
        show_flags(fl[fl["overflow_id"] == oid])
        st.page_link(PAGES["drill"], label=f"Open {oid} in the drill-down", icon="🔎")


def page_drill():
    st.title("Overflow drill-down")
    opts = ov.sort_values(["overall", "overflow_id"])
    labels = {r.overflow_id: label(r) for r in opts.itertuples(index=False)}
    ids = list(labels)
    pre = st.session_state.get("drill") or st.query_params.get("overflow")
    oid = st.selectbox("Overflow (lowest scores first)", ids, index=ids.index(pre) if pre in ids else 0,
                       format_func=lambda i: labels[i])
    st.query_params["overflow"] = oid
    r = ov[ov["overflow_id"] == oid].iloc[0]

    cols = st.columns(7)
    cols[0].metric("Score", "—" if pd.isna(r.overall) else f"{r.overall:.1f}")
    cols[1].metric("Grade", r.grade)
    for c, (k, v) in zip(cols[2:], COMPONENTS.items()):
        c.metric(v, "n/a" if pd.isna(r[k]) else f"{r[k]:.0f}")
    feed = "feed not polled" if pd.isna(r.in_live_feed) else ("yes" if bool(r.in_live_feed) else "no")
    st.caption(f"{r.company} · checks scored: {int(r.components_scored)} of 5 · in live feed: {feed}")

    f = fl[fl["overflow_id"] == oid]
    st.markdown("#### Suspect flags")
    if f.empty:
        st.success("No suspect flags.")
    else:
        st.caption("Each is *suspect*: the data needs checking, the monitor is not shown to be faulty.")
        show_flags(f)

    if have("fct_overflow_day"):
        d = q("SELECT * FROM fct_overflow_day WHERE overflow_id = ? ORDER BY wday", (oid,))
        if d.empty:
            st.warning("No linked rain gauge or no start/stop records for this overflow, so no rainfall chart.")
        else:
            years = sorted(d["year"].unique().tolist())
            yr = st.segmented_control("Year", years, default=years[-1]) if len(years) > 1 else years[0]
            d = d[d["year"] == (yr or years[-1])].copy()
            # A "spill start" here is what the model counts: a start on a day the overflow was NOT
            # already spilling at 09:00. Starts within an ongoing spill show as continued spilling.
            new = d["spill_start"].astype(bool) & ~d["ongoing_at_start"].astype(bool)
            dry = d["dry_day"].fillna(False).astype(bool)
            d["kind"] = None
            d.loc[d["spilling"].astype(bool) | d["spill_start"].astype(bool), "kind"] = "spilling (continued)"
            d.loc[new, "kind"] = "spill started"
            d.loc[new & dry, "kind"] = "spill started on a dry day"
            st.markdown("#### Spills against rainfall")
            st.caption("Water days (09:00–09:00 UTC) at the nearest ranked rain gauge. A dry day is the EA's "
                       "definition: no more than 0.25 mm on the day and the day before. Days with no rain reading are blank.")
            yr0 = int(yr or years[-1])
            dom = [f"{yr0}-01-01", f"{yr0}-12-31"]
            x = alt.X("wday:T", title=None, axis=alt.Axis(format="%b"), scale=alt.Scale(domain=dom))
            yaxis = dict(minExtent=190, maxExtent=190, labelLimit=190)   # same left gutter on both charts
            rain = alt.Chart(d).mark_bar(color=RAIN).encode(
                x=x, y=alt.Y("rain_mm:Q", title="Rain (mm/day)", axis=alt.Axis(**yaxis)),
                tooltip=[alt.Tooltip("wday:T", title="Water day", format="%d %b %Y"),
                         alt.Tooltip("rain_mm:Q", title="Rain (mm)", format=".1f")]
            ).properties(height=170)
            sp = d.dropna(subset=["kind"])
            spill = alt.Chart(sp).mark_tick(thickness=2, size=26).encode(
                x=x,
                y=alt.Y("kind:N", title=None, sort=DAY_KIND.domain, axis=alt.Axis(**yaxis)),
                color=alt.Color("kind:N", scale=DAY_KIND, legend=None),
                tooltip=[alt.Tooltip("wday:T", title="Water day", format="%d %b %Y"), alt.Tooltip("kind:N", title="")]
            ).properties(height=110)
            st.altair_chart(alt.vconcat(rain, spill).resolve_scale(x="shared"), width="stretch")
            n_start, n_dry = int(new.sum()), int((new & dry).sum())
            cover = float(d["rain_mm"].notna().mean())
            st.caption(f"{yr0}: {n_start} spill-start days (not already spilling at 09:00), {n_dry} of them on dry days. "
                       f"Rain readings on {cover:.0%} of days. The model only uses days with a complete 97-day rain "
                       "history, so where the gauge has gaps the flags' dry-day (and sometimes total) counts are lower than these.")

    with st.expander("Model expectation by year"):
        if have("fct_rain_response"):
            rr = q("SELECT * FROM fct_rain_response WHERE overflow_id = ? ORDER BY year", (oid,))
            keep = ["year", "spill_start_days", "expected_starts", "obs_over_exp", "p_excess_starts",
                    "observed_dry_starts", "expected_dry_starts", "response_type", "auc_storm_2d", "auc_antecedent_30d"]
            st.dataframe(rr[[c for c in keep if c in rr]], hide_index=True, width="stretch")
            st.caption("Expected starts come from the leave-one-year-out rain model, recalibrated so each "
                       "company-year's expected total equals its observed total. 2024 dry-day expectations run low "
                       "(very wet winter), so 2024 dry-day comparisons are not used for flags.")
    with st.expander("Annual return vs recount"):
        if have("fct_reconciliation"):
            st.dataframe(q("SELECT * FROM fct_reconciliation WHERE overflow_id = ? ORDER BY year", (oid,)),
                         hide_index=True, width="stretch")
    with st.expander("Discharges of 7 days or more"):
        if have("fct_long_record_rain"):
            lr = q("""SELECT start_utc, stop_utc, days, rain_reading, rain_30d_pct, rain_90d_pct,
                             longest_dry_run_days, company_cites_groundwater
                      FROM fct_long_record_rain WHERE overflow_id = ? ORDER BY start_utc""", (oid,))
            st.dataframe(lr, hide_index=True, width="stretch") if not lr.empty else st.write("None.")


def page_method():
    st.title("Method and caveats")
    st.info(CAVEAT)
    if have("fct_rain_model_score"):
        st.markdown("#### Rain model fit")
        ms = q("""SELECT variant, company_code, year, auc, starts, round(expected_starts) AS expected_starts,
                         round(expected_over_observed, 2) AS expected_over_observed
                  FROM fct_rain_model_score ORDER BY variant, company_code, year""")
        st.dataframe(ms, hide_index=True, width="stretch")
        st.caption("C_loyo_recal is the variant the flags use. AUC is how well rain ranks spill-start days (0.5 = chance).")
    if DOC.exists():
        st.markdown(DOC.read_text())


PAGES = {
    "overview": st.Page(page_overview, title="Company comparison", icon="📊", default=True),
    "suspects": st.Page(page_suspects, title="Suspect monitors", icon="⚠️", url_path="suspects"),
    "drill": st.Page(page_drill, title="Overflow drill-down", icon="🔎", url_path="overflow"),
    "method": st.Page(page_method, title="Method and caveats", icon="📄", url_path="method"),
}
st.navigation(list(PAGES.values())).run()
