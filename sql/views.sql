-- Derived views. Rebuilt on every run; safe to edit.

-- Overflow register: latest annual-return row per overflow, plus latest NRT coordinates.
CREATE OR REPLACE VIEW dim_overflow AS
WITH ar AS (
    SELECT *, row_number() OVER (PARTITION BY overflow_id ORDER BY report_year DESC, row_num) AS rn
    FROM ea_annual_return
), nrt AS (
    SELECT overflow_id, latitude, longitude, receiving_water,
           row_number() OVER (PARTITION BY overflow_id ORDER BY fetched_at_utc DESC) AS rn
    FROM nrt_snapshot
), ids AS (
    SELECT overflow_id, company_code FROM ea_annual_return
    UNION SELECT overflow_id, company_code FROM ea_startstop_events WHERE overflow_id IS NOT NULL
    UNION SELECT overflow_id, company_code FROM nrt_snapshot WHERE overflow_id IS NOT NULL
)
SELECT ids.overflow_id,
       ids.company_code,
       ar.site_name_ea, ar.site_name_wasc, ar.permit_ref_ea, ar.activity_ref, ar.asset_type,
       ar.receiving_water, ar.wfd_waterbody_id, ar.outlet_ngr,
       ar.outlet_easting AS easting, ar.outlet_northing AS northing,
       nrt.latitude, nrt.longitude,
       ar.report_year AS latest_return_year,
       ar.overflow_id IS NOT NULL AS in_annual_return,
       EXISTS (SELECT 1 FROM ea_startstop_events e WHERE e.overflow_id = ids.overflow_id) AS in_startstop,
       nrt.overflow_id IS NOT NULL AS in_nrt
FROM ids
LEFT JOIN ar  ON ar.overflow_id  = ids.overflow_id AND ar.rn = 1
LEFT JOIN nrt ON nrt.overflow_id = ids.overflow_id AND nrt.rn = 1;

-- Row-level problems found while loading start/stop data.
CREATE OR REPLACE VIEW v_startstop_issues AS
SELECT company_code, data_year, trim(issue) AS issue, count(*) AS n_rows
FROM ea_startstop_events, unnest(string_split(coalesce(issues, ''), ',')) AS t(issue)
WHERE issues IS NOT NULL
GROUP BY ALL ORDER BY company_code, data_year, n_rows DESC;

-- Which timestamp formats each company/year used (format drift is itself a quality signal).
CREATE OR REPLACE VIEW v_startstop_formats AS
SELECT company_code, data_year, source_file, start_kind, count(*) AS n_rows
FROM ea_startstop_events GROUP BY ALL ORDER BY ALL;

-- Exact duplicate start/stop pairs within a company-year.
CREATE OR REPLACE VIEW v_startstop_duplicates AS
SELECT company_code, data_year, overflow_id, start_utc, stop_utc, count(*) AS copies
FROM ea_startstop_events
WHERE start_utc IS NOT NULL AND stop_utc IS NOT NULL
GROUP BY ALL HAVING count(*) > 1;

-- Coverage: which overflows appear in which source, per year.
CREATE OR REPLACE VIEW v_source_coverage AS
SELECT company_code,
       count(*)                                   AS overflows,
       count(*) FILTER (WHERE in_annual_return)   AS in_annual_return,
       count(*) FILTER (WHERE in_startstop)       AS in_startstop,
       count(*) FILTER (WHERE in_nrt)             AS in_nrt,
       count(*) FILTER (WHERE in_nrt AND NOT in_annual_return) AS nrt_only
FROM dim_overflow GROUP BY ALL ORDER BY ALL;
