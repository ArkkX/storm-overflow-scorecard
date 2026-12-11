# Data model

The warehouse is a single DuckDB file, `data/warehouse.duckdb`, with a Parquet copy of each table in `data/parquet/`. All times are UTC (`TIMESTAMPTZ`). The DDL is in `sql/schema.sql`, and the views are in `sql/views.sql`.

```
                       overflow_id  (EA "Unique ID", e.g. TWL00002)
                                 │
   ┌─────────────────────────────┼──────────────────────────────┐
   │                             │                              │
ea_annual_return           ea_startstop_events             nrt_snapshot
(1 row / overflow / year)  (1 row / start-stop record)     (1 row / overflow / poll)
reported 12/24 count,      raw + parsed timestamps,        Status 1/0/-1, latest event,
duration, EDM %, NGR       issue flags, source row         lat/lon, fetched_at
   │                                                                │
   └──── outlet easting/northing ──► overflow_rain_station ◄── (lat/lon for maps)
                                       (k nearest gauges ≤10 km)
                                                │
                                   rain_station ── rain_reading
                                   (measure ids)   (measure_id, datetime_utc)
```

## Tables

| Table | Grain / key | Load behaviour |
|---|---|---|
| `ea_startstop_events` | `(source_zip, source_file, sheet, row_num)` | Each ZIP's rows are deleted and reinserted on every run |
| `ea_annual_return` | `(report_year, source_file, sheet, row_num)` | Each year's rows are deleted and reinserted on every run |
| `nrt_snapshot` | `(company_code, overflow_id, fetched_at_utc)` | Append-only, one batch per poll |
| `rain_station` | `station_id` | Fully replaced on every run |
| `overflow_rain_station` | `(overflow_id, station_id)` | Fully replaced on every run |
| `rain_reading` | `(measure_id, datetime_utc)` | Upserted |
| `ingest_run` | `run_id` | One row per run |

Raw files are never modified. Each table row keeps its source file, sheet and row number, so any flag can be traced back to the exact cell a reviewer would open.

## Views (rebuilt on every run)

- `dim_overflow` is the overflow register: the latest annual-return attributes, the latest live-feed coordinates, and which sources each overflow appears in.
- `v_startstop_issues` counts the row-level flags per company and year.
- `v_startstop_formats` shows which timestamp formats each file used.
- `v_startstop_duplicates` lists exact duplicate start/stop pairs.
- `v_source_coverage` shows per company how many overflows appear in each source.

## Planned for Day 2 and Day 3

- `fct_spill_count_1224`: the recomputed 12/24 count per overflow and year, with variants for year-boundary carry and block anchoring.
- `fct_reconciliation`: the reported count against the recomputed count, and the reported duration against the summed duration, per overflow.
- `nrt_events`: events reconstructed from consecutive snapshots.
- `fct_monitor_flags`: flatline, stuck-on, zero or negative durations, gaps and duplicates.
- `fct_overflow_rain_daily`: daily rainfall joined to spill presence, for the expected-spill model.
