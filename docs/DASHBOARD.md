# Dashboard

```
make score       # rebuilds the scores and writes the snapshot to data/dashboard/
make dashboard   # opens http://localhost:8501
```

The app is a Streamlit dashboard (`app/dashboard.py`). It reads only the Parquet snapshot in `data/dashboard/`, never `data/warehouse.duckdb`. The NRT poller writes to that file every 15 minutes, and DuckDB allows one writing process. To see new data, rerun `make score` and reload the page.

## Pages

| Page | What it shows |
|---|---|
| Company comparison | Company score and grade, mean score for each of the five checks, grade counts, and suspect flags by type |
| Suspect monitors | Overflows with suspect flags. You can filter by company, check and number of flags. A column says whether the company's stated reason for high spills cites groundwater. Selecting a row shows the evidence. |
| Overflow drill-down | An overflow's scores, each flag with its evidence, and daily rainfall above a strip of the days it spilled. Spill-start days on EA-defined dry days are marked separately. Expanders show the model expectation for each year, the annual return against the recount, and discharges of 7 days or more. The URL carries `?overflow=<ID>`, so a view can be linked. |
| Method and caveats | Rain model fit, and this repo's docs/SCORECARD.md |

The wording "suspect, not faulty" and the groundwater caveat are on every page that shows flags.
