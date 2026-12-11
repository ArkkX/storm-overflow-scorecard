-- Day 2 analysis. Rebuilt by `sos analyse`. Thresholds are named constants at the top of
-- each query so they are easy to find and argue about.

-- ---------------------------------------------------------------------------------------
-- Reconciliation: reported (annual return) vs recomputed (start/stop) per overflow-year.
-- Only years that have BOTH an annual return and start/stop data (2024, 2025).
-- ---------------------------------------------------------------------------------------
CREATE OR REPLACE TABLE fct_reconciliation AS
WITH ar AS (
    SELECT report_year AS year, overflow_id, company_code, counted_spills AS reported_spills,
           total_duration_hrs AS reported_hours, edm_operation_pct, asset_type, site_name_ea,
           edm_reason_lt90
    FROM ea_annual_return
), rc AS (
    SELECT * FROM fct_spill_count_1224
    WHERE year IN (SELECT DISTINCT report_year FROM ea_annual_return)
), j AS (
    SELECT coalesce(ar.year, rc.year) AS year,
           coalesce(ar.overflow_id, rc.overflow_id) AS overflow_id,
           coalesce(ar.company_code, rc.company_code) AS company_code,
           ar.site_name_ea, ar.asset_type, ar.edm_operation_pct, ar.edm_reason_lt90,
           ar.overflow_id IS NOT NULL AS in_annual_return,
           ar.reported_spills, ar.reported_hours,
           coalesce(rc.n_records, 0) AS n_records,
           coalesce(rc.count_literal, 0) AS count_literal,
           coalesce(rc.count_stitched, 0) AS count_stitched,
           coalesce(rc.count_no_zero, 0) AS count_no_zero,
           coalesce(rc.sum_hours, 0) AS sum_hours,
           coalesce(rc.union_hours, 0) AS union_hours
    FROM ar FULL OUTER JOIN rc USING (year, overflow_id)
), d AS (
    SELECT *,
           count_literal - reported_spills AS diff_spills,
           -- best of the three readings: how close can ANY reasonable interpretation get?
           least(abs(count_literal - reported_spills), abs(count_stitched - reported_spills),
                 abs(count_no_zero - reported_spills)) AS best_abs_diff_spills,
           sum_hours - reported_hours AS diff_hours
    FROM j
)
SELECT *,
    CASE
        WHEN NOT in_annual_return                                   THEN 'events_not_in_return'
        WHEN reported_spills IS NULL AND n_records = 0              THEN 'no_data_either_side'
        WHEN reported_spills IS NULL                                THEN 'events_but_blank_return'
        WHEN reported_spills > 0 AND n_records = 0                  THEN 'reported_but_no_events'
        WHEN reported_spills = 0 AND n_records > 0                  THEN 'events_but_reported_zero'
        WHEN best_abs_diff_spills = 0                               THEN 'exact'
        WHEN best_abs_diff_spills <= greatest(1, 0.05 * reported_spills) THEN 'close'
        ELSE 'mismatch'
    END AS count_status,
    CASE
        WHEN reported_hours IS NULL                                  THEN NULL
        WHEN abs(diff_hours) <= greatest(0.25, 0.02 * reported_hours) THEN 'match'
        WHEN abs(union_hours - reported_hours) <= greatest(0.25, 0.02 * reported_hours) THEN 'match_union'
        ELSE 'mismatch'
    END AS duration_status
FROM d;

CREATE OR REPLACE VIEW v_reconciliation_summary AS
SELECT company_code, year, count_status, count(*) AS overflows,
       sum(reported_spills) AS reported_spills, sum(count_literal) AS recount_literal,
       sum(count_stitched) AS recount_stitched
FROM fct_reconciliation GROUP BY ALL ORDER BY company_code, year, overflows DESC;

CREATE OR REPLACE VIEW v_reconciliation_totals AS
SELECT company_code, year,
       count(*) FILTER (WHERE in_annual_return) AS overflows_in_return,
       sum(reported_spills) AS reported_spills,
       sum(count_literal) FILTER (WHERE in_annual_return) AS recount_literal,
       sum(count_stitched) FILTER (WHERE in_annual_return) AS recount_stitched,
       sum(count_no_zero) FILTER (WHERE in_annual_return) AS recount_no_zero,
       round(sum(reported_hours), 1) AS reported_hours,
       round(sum(sum_hours) FILTER (WHERE in_annual_return), 1) AS recomputed_hours,
       count(*) FILTER (WHERE count_status IN ('exact')) AS n_exact,
       count(*) FILTER (WHERE count_status IN ('close')) AS n_close,
       count(*) FILTER (WHERE count_status = 'mismatch') AS n_mismatch,
       count(*) FILTER (WHERE duration_status IN ('match', 'match_union')) AS n_duration_match
FROM fct_reconciliation GROUP BY ALL ORDER BY ALL;

-- Which reading of the rule best matches each company's reported numbers?
CREATE OR REPLACE VIEW v_rule_variant_fit AS
SELECT company_code, year,
       count(*) FILTER (WHERE count_literal  = reported_spills) AS exact_literal,
       count(*) FILTER (WHERE count_stitched = reported_spills) AS exact_stitched,
       count(*) FILTER (WHERE count_no_zero  = reported_spills) AS exact_no_zero,
       count(*) FILTER (WHERE reported_spills IS NOT NULL AND n_records > 0) AS comparable
FROM fct_reconciliation WHERE in_annual_return GROUP BY ALL ORDER BY ALL;

-- ---------------------------------------------------------------------------------------
-- Monitor flags from start/stop records, per overflow-year.
-- ---------------------------------------------------------------------------------------
CREATE OR REPLACE TABLE fct_monitor_flags AS
WITH params AS (
    SELECT 7 * 24 AS stuck_hours,          -- a single record this long is suspicious
           0.5    AS high_spill_share,     -- spilling more than half the period
           90.0   AS low_operability_pct   -- EA's own <90% reporting threshold
), ev AS (
    SELECT overflow_id, company_code, data_year AS year, start_utc, stop_utc, duration_s,
           max(stop_utc) OVER (PARTITION BY overflow_id, data_year ORDER BY start_utc, stop_utc
                               ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prev_max_stop,
           count(*) OVER (PARTITION BY overflow_id, data_year, start_utc, stop_utc) AS copies
    FROM ea_startstop_events
    WHERE overflow_id IS NOT NULL AND start_utc IS NOT NULL AND stop_utc IS NOT NULL
), agg AS (
    SELECT overflow_id, any_value(company_code) AS company_code, year,
           count(*) AS n_records,
           max(duration_s) / 3600 AS max_record_hours,
           count(*) FILTER (WHERE duration_s >= (SELECT stuck_hours FROM params) * 3600) AS n_long_records,
           count(*) FILTER (WHERE duration_s = 0) AS n_zero,
           count(*) FILTER (WHERE duration_s < 0) AS n_negative,
           count(*) FILTER (WHERE copies > 1) - count(DISTINCT (start_utc, stop_utc)) FILTER (WHERE copies > 1) AS n_duplicate_extra,
           count(*) FILTER (WHERE prev_max_stop > start_utc AND copies = 1) AS n_overlapping,
           avg(CASE WHEN extract(minute FROM start_utc) % 15 = 0 AND extract(second FROM start_utc) = 0
                    THEN 1.0 ELSE 0.0 END) AS share_quarter_hour
    FROM ev GROUP BY overflow_id, year
)
SELECT a.*,
       r.union_hours,
       r.union_hours / (CASE WHEN a.year = 2026
                             THEN date_diff('hour', TIMESTAMPTZ '2026-01-01', (SELECT max(stop_utc) FROM ea_startstop_events WHERE data_year = 2026))
                             ELSE 24 * (365 + CASE WHEN a.year % 4 = 0 THEN 1 ELSE 0 END) END) AS share_of_period_spilling,
       ar.edm_operation_pct,
       a.n_long_records > 0                                                     AS flag_stuck_on,
       a.n_zero + a.n_negative > 0                                              AS flag_bad_duration,
       a.n_duplicate_extra + a.n_overlapping > 0                                AS flag_dup_or_overlap,
       NULL::BOOLEAN AS flag_spilling_most_of_year,  -- filled below from share_of_period_spilling
       coalesce(ar.edm_operation_pct < (SELECT low_operability_pct FROM params), false) AS flag_low_operability
FROM agg a
LEFT JOIN fct_spill_count_1224 r ON r.overflow_id = a.overflow_id AND r.year = a.year
LEFT JOIN ea_annual_return ar ON ar.overflow_id = a.overflow_id AND ar.report_year = a.year;

UPDATE fct_monitor_flags SET flag_spilling_most_of_year = coalesce(share_of_period_spilling > 0.5, false);

CREATE OR REPLACE VIEW v_monitor_flag_summary AS
SELECT company_code, year, count(*) AS overflows_with_records,
       count(*) FILTER (WHERE flag_stuck_on) AS stuck_on,
       count(*) FILTER (WHERE flag_bad_duration) AS bad_duration,
       count(*) FILTER (WHERE flag_dup_or_overlap) AS dup_or_overlap,
       count(*) FILTER (WHERE flag_spilling_most_of_year) AS spilling_most_of_year,
       count(*) FILTER (WHERE flag_low_operability) AS low_operability
FROM fct_monitor_flags GROUP BY ALL ORDER BY ALL;

-- ---------------------------------------------------------------------------------------
-- Live feed (NRT) behaviour from the poller's snapshots.
-- ---------------------------------------------------------------------------------------
CREATE OR REPLACE TABLE nrt_monitor_summary AS
WITH snaps AS (
    SELECT *, lag(status) OVER (PARTITION BY company_code, overflow_id ORDER BY fetched_at_utc) AS prev_status,
           row_number() OVER (PARTITION BY company_code, overflow_id ORDER BY fetched_at_utc DESC) AS rn_desc
    FROM nrt_snapshot WHERE overflow_id IS NOT NULL
), agg AS (
    SELECT company_code, overflow_id,
           count(*) AS polls, min(fetched_at_utc) AS first_poll, max(fetched_at_utc) AS last_poll,
           avg(CASE WHEN status = -1 THEN 1.0 ELSE 0.0 END) AS share_offline,
           avg(CASE WHEN status = 1 THEN 1.0 ELSE 0.0 END) AS share_spilling,
           count(*) FILTER (WHERE prev_status IS NOT NULL AND status <> prev_status) AS status_changes
    FROM snaps GROUP BY ALL
)
SELECT a.*, l.status AS latest_status, l.status_start_utc AS latest_status_since,
       date_diff('hour', l.status_start_utc, l.fetched_at_utc) AS hours_in_latest_status,
       date_diff('hour', l.last_updated_utc, l.fetched_at_utc) AS hours_since_last_updated,
       l.latest_event_start_utc, l.latest_event_end_utc,
       EXISTS (SELECT 1 FROM ea_annual_return r WHERE r.overflow_id = a.overflow_id) AS in_annual_return,
       a.share_offline = 1 AS flag_offline_throughout,
       (l.status = 1 AND date_diff('hour', l.status_start_utc, l.fetched_at_utc) >= 72) AS flag_spilling_72h_plus,
       (l.status = -1 AND date_diff('day', l.status_start_utc, l.fetched_at_utc) >= 30) AS flag_offline_30d_plus
FROM agg a JOIN snaps l ON l.company_code = a.company_code AND l.overflow_id = a.overflow_id AND l.rn_desc = 1;

-- Does the most recent event each live feed reports also appear in the EA start/stop data?
-- Only testable where that event ended before the EA data's coverage end (Sept 2026 now).
CREATE OR REPLACE TABLE nrt_latest_event_check AS
WITH cov AS (
    SELECT company_code, max(stop_utc) AS ea_coverage_end
    FROM ea_startstop_events WHERE data_year = (SELECT max(data_year) FROM ea_startstop_events)
    GROUP BY 1
), latest AS (
    -- One row per distinct NRT event (an overflow can report several new events across polls;
    -- an ongoing event's end fills in later, so take the last end seen for that start).
    SELECT company_code, overflow_id, latest_event_start_utc,
           max(latest_event_end_utc) AS latest_event_end_utc
    FROM nrt_snapshot WHERE latest_event_start_utc IS NOT NULL AND overflow_id IS NOT NULL
    GROUP BY ALL
)
SELECT l.*, c.ea_coverage_end,
       CASE
         WHEN l.latest_event_start_utc > c.ea_coverage_end THEN 'after_ea_coverage'
         WHEN l.latest_event_start_utc < TIMESTAMPTZ '2024-01-01' THEN 'before_ea_coverage'
         WHEN EXISTS (SELECT 1 FROM ea_startstop_events e
                      WHERE e.overflow_id = l.overflow_id
                        AND e.start_utc <= l.latest_event_start_utc + INTERVAL 30 MINUTE
                        AND e.stop_utc  >= l.latest_event_start_utc - INTERVAL 30 MINUTE) THEN 'found_in_ea'
         ELSE 'missing_from_ea'
       END AS check_status,
       (SELECT min(abs(date_diff('minute', e.start_utc, l.latest_event_start_utc)))
          FROM ea_startstop_events e WHERE e.overflow_id = l.overflow_id) AS nearest_ea_start_minutes
FROM latest l LEFT JOIN cov c USING (company_code);

CREATE OR REPLACE VIEW v_nrt_summary AS
SELECT company_code, count(*) AS overflows, max(polls) AS polls,
       min(first_poll) AS first_poll, max(last_poll) AS last_poll,
       count(*) FILTER (WHERE flag_offline_throughout) AS offline_throughout,
       count(*) FILTER (WHERE flag_offline_30d_plus) AS offline_30d_plus,
       count(*) FILTER (WHERE flag_spilling_72h_plus) AS spilling_72h_plus,
       count(*) FILTER (WHERE NOT in_annual_return) AS not_in_annual_return
FROM nrt_monitor_summary GROUP BY ALL ORDER BY ALL;

CREATE OR REPLACE VIEW v_nrt_latest_event_check AS
SELECT company_code, check_status, count(*) AS nrt_events,
       count(DISTINCT overflow_id) AS overflows
FROM nrt_latest_event_check GROUP BY ALL ORDER BY ALL;
