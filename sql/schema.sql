-- Storm overflow scorecard warehouse. All timestamps are UTC (TIMESTAMPTZ).
-- Keys: overflow_id is the EA "Unique ID" (e.g. TWL00002). It is the join key across the
-- EA start/stop data, EA annual returns and the National Storm Overflow Hub feeds ("Id").

CREATE TABLE IF NOT EXISTS ingest_run (
    run_id        VARCHAR PRIMARY KEY,
    started_at    TIMESTAMPTZ,
    finished_at   TIMESTAMPTZ,
    steps         VARCHAR,
    companies     VARCHAR,
    notes         VARCHAR
);

-- One row per start/stop record exactly as published, with parsed values beside the raw text.
CREATE TABLE IF NOT EXISTS ea_startstop_events (
    source_zip         VARCHAR NOT NULL,
    source_file        VARCHAR NOT NULL,
    sheet              VARCHAR NOT NULL,
    row_num            INTEGER NOT NULL,     -- 1-based row in the source sheet/CSV
    data_year          INTEGER,
    company_code       VARCHAR,
    file_company_code  VARCHAR,
    overflow_id        VARCHAR,
    site_name          VARCHAR,
    permit_no          VARCHAR,
    data_correction    VARCHAR,              -- Thames 2025 flags some rows 'Amended'
    start_raw          VARCHAR,
    stop_raw           VARCHAR,
    start_utc          TIMESTAMPTZ,
    stop_utc           TIMESTAMPTZ,
    start_kind         VARCHAR,              -- which parser rule fired (iso, iso_slash, excel_serial, ...)
    stop_kind          VARCHAR,
    duration_s         DOUBLE,
    issues             VARCHAR,              -- comma-separated row-level flags
    PRIMARY KEY (source_zip, source_file, sheet, row_num)
);

-- One row per overflow per annual return (company sheets only).
CREATE TABLE IF NOT EXISTS ea_annual_return (
    report_year            INTEGER NOT NULL,
    source_file            VARCHAR NOT NULL,
    sheet                  VARCHAR NOT NULL,
    row_num                INTEGER NOT NULL,
    company_code           VARCHAR,
    overflow_id            VARCHAR,
    counted_spills         DOUBLE,           -- reported 12/24 count
    counted_spills_raw     VARCHAR,
    total_duration_hrs     DOUBLE,           -- reported duration before 12/24 processing
    total_duration_raw     VARCHAR,
    total_duration_kind    VARCHAR,
    lta_spill_count        DOUBLE,
    data_start_year        DOUBLE,
    edm_operation_pct      DOUBLE,
    outlet_easting         DOUBLE,
    outlet_northing        DOUBLE,
    company_name           VARCHAR,
    site_name_ea           VARCHAR,
    site_name_wasc         VARCHAR,
    permit_ref_ea          VARCHAR,
    permit_ref_wasc        VARCHAR,
    activity_ref           VARCHAR,
    asset_type             VARCHAR,
    outlet_ngr             VARCHAR,
    wfd_waterbody_id       VARCHAR,
    wfd_waterbody_name     VARCHAR,
    receiving_water        VARCHAR,
    shellfish_water        VARCHAR,
    bathing_water          VARCHAR,
    treatment_method       VARCHAR,
    edm_reason_lt90        VARCHAR,
    edm_action             VARCHAR,
    high_spill_reason_year VARCHAR,
    high_spill_reason_lta  VARCHAR,
    investigation_activity VARCHAR,
    improvement_activity   VARCHAR,
    soaf_status            VARCHAR,
    old_unique_id          VARCHAR,          -- pre-2024 ID, only in the 2024 return
    PRIMARY KEY (report_year, source_file, sheet, row_num)
);

-- Append-only log of near real-time feed snapshots. One row per overflow per poll.
CREATE TABLE IF NOT EXISTS nrt_snapshot (
    fetched_at_utc          TIMESTAMPTZ NOT NULL,
    company_code            VARCHAR NOT NULL,
    overflow_id             VARCHAR,
    company_name            VARCHAR,
    status                  INTEGER,         -- 1 Start, 0 Stop, -1 Offline (coded domain on the layer)
    status_start_utc        TIMESTAMPTZ,
    latest_event_start_utc  TIMESTAMPTZ,
    latest_event_end_utc    TIMESTAMPTZ,
    last_updated_utc        TIMESTAMPTZ,
    latitude                DOUBLE,
    longitude               DOUBLE,
    receiving_water         VARCHAR
);

CREATE TABLE IF NOT EXISTS rain_station (
    station_id         VARCHAR PRIMARY KEY,
    station_reference  VARCHAR,
    wiski_id           VARCHAR,
    label              VARCHAR,
    easting            DOUBLE,
    northing           DOUBLE,
    latitude           DOUBLE,
    longitude          DOUBLE,
    date_opened        VARCHAR,
    date_closed        VARCHAR,
    status             VARCHAR,
    measure_daily      VARCHAR,
    measure_15min      VARCHAR
);

CREATE TABLE IF NOT EXISTS overflow_rain_station (
    overflow_id  VARCHAR NOT NULL,
    station_id   VARCHAR NOT NULL,
    distance_m   DOUBLE,
    rank         INTEGER,
    PRIMARY KEY (overflow_id, station_id)
);

CREATE TABLE IF NOT EXISTS rain_reading (
    measure_id    VARCHAR NOT NULL,
    date          DATE,
    datetime_utc  TIMESTAMPTZ NOT NULL,
    value_mm      DOUBLE,
    quality       VARCHAR,
    completeness  VARCHAR,
    PRIMARY KEY (measure_id, datetime_utc)
);
