# Data-quality gotchas to watch on Day 2

Numbers marked (measured) come from the real Thames and Southern files, checked on 3 December 2026. Anything else is an observation from inspecting file headers and samples.

## File and format traps (handled in the ingestion code)

1. **A file whose extension is wrong.** `Thames 2024 Detailed EDM Data.csv` is actually an XLSX workbook. The code sniffs the file's magic bytes instead of trusting the extension.
2. **Headers vary by company and by year:**
   - "Discharge **Strat** (GMT)" (Thames 2024)
   - "**New UnqiueID**", "Start", "Stop" (Anglian 2024)
   - "Discharge End", "Discharge Finish"
   - "Site Name (EA Consents Database)"
   - a header cell with embedded line breaks (Yorkshire 2024 CSV)

   The code maps columns by pattern, never by position.
3. **Columns move.** The Dwr Cymru 2026 August and September sheets add `PermitNo` in column A, which shifts every other column one place to the right. Its January to April sheet has a stray "Unnamed: 4" column.
4. **Five timestamp encodings appear across the files:**
   - ISO with `Z`
   - ISO with `.000Z`
   - `YYYY/MM/DDT...` (Southern 2024, Anglian 2026)
   - Excel serial floats (Southern, Yorkshire and Wessex 2025, Welsh 2024)
   - true Excel dates

   Each row records which parser rule fired (`start_kind`), so you can see where formats drift.
5. **Padding rows.** The Southern 2025 sheet has 1,048,043 rows, but only **52,683 are real** (measured). The rest are blank. Naive row counts are about 20 times too high.
6. **Trailing empty columns** appear in the United Utilities 2025 CSV.
7. **2026 data is split across monthly sheets**, and the sheet order is not chronological (the UU file starts with "April").
8. **Thames 2025 has a "Data Correction" column** marking 49 rows "Amended" (measured on a raw scan), with no explanation of what changed. This could be a reconciliation story in itself.
9. **The annual-return header row moves.** It is row 2 in 2024 and row 6 in 2025. The 2025 workbook also adds an "All WaSC" sheet, where durations are stored as text ("00:00:00"). In the company sheets they are Excel day fractions, for example `28.4583` days, which is 683 hours. A naive read can understate duration by 24 times.

## Semantic traps (decide these on Day 2)

10. **Events are cut at year boundaries.** Both companies' files start at exactly `YYYY-01-01T00:00:00` and end at `YYYY+1-01-01T00:00:00` (Southern 2025 ends at `23:59`). A spill running over New Year is split into two records. Your 12/24 recount must decide whether a sequence carries across 31 December. The published method does not say. Test both choices and report the sensitivity.
11. **The 12/24 rule leaves ambiguities:**
    - Are blocks anchored to the first discharge start, or to clock time?
    - Does the "24-hour block with no discharge" start at the end of the last block, or at the last stop?
    - Do 30-second blips count? (Southern has many very short events.)

    Implement the literal reading (blocks anchored to the first start, rolling), then measure how far you sit from the reported counts.
12. **Long continuous events.** Thames 2024 has **247** start/stop records longer than 7 days, and Southern 2024 has **128** (measured). Some are genuine. Others are likely stuck-on monitors, and they dominate both the duration totals and the 12/24 counts.
13. **Zero durations.** Southern has 15 zero-length records in 2025 and 10 in 2026 (measured). Thames has none.
14. **Duplicates and overlaps.** Southern 2026 has **3 exact duplicate rows and 6 overlapping intervals** for the same overflow (measured). 2024 and 2025 have none for either company.
15. **Time resolution differs between companies and between sites.** Many Thames times sit on quarter-hours (`:00`, `:15`, `:30`, `:45`), but some sites log to the minute (for example `12:28`). Southern logs to the second. In the samples I saw, Northumbrian's times all end in `:59`, which hints at a systematic offset. Measure the share of 15-minute-aligned records per site on Day 2. Coarse logging inflates durations and shifts 12/24 block edges.
16. **Placeholder and unknown IDs:**
    - `TBC` (Severn Trent 2026)
    - `YWS UNKNOWN SITES DEFAULT`, `Permit applied for` (Yorkshire)
    - `Unpermitted-72664` with site name "Unknown" (Dwr Cymru)
    - `TWL00000` in the Thames live feed
    - blank site names (Thames 2026)

    These rows are flagged `nonstandard_id` or `missing_site_name`.
17. **Coverage gaps between sources (measured, 2025):**
    - Thames: 581 overflows in the annual return, but only 444 appear in start/stop. The rest have zero spills or a dead monitor; cross-check against the reported `counted_spills = 0` and `edm_operation_pct`.
    - Southern: 977 versus 800, on the same basis.
    - The Southern live feed has **72 IDs that are not in the annual return**, mostly a `SWS9xxxx` series. I don't know what these are (possibly emergency or unpermitted overflows). Check before you treat them as errors.
18. **Reported values can be blank.** Some Southern 2024 annual-return rows have empty `counted_spills` and duration, with EDM operation at 0%. That means "no data", not zero spills. Keep it as NULL.
19. **The live feeds hold current state only.** They cannot be compared with 2024 or 2025 history. Live-versus-EA reconciliation is only possible from the day you start polling, and the EA start/stop release for that period runs to the end of September and is published later. Start `make nrt` on a schedule now if you want any overlap.
20. **`LastUpdated` means different things by company.** On 3 December, 654 of Southern's 1,005 rows had `LastUpdated` older than 7 days, against 0 of Thames's. Southern probably sets it on each status change, while Thames stamps every refresh. Don't use it as a heartbeat for Southern without checking.
21. **Offline counts in the live feeds.** On 3 December, Thames had 29 overflows with Status -1 (Offline) and Southern had 3. Offline time should count against monitor reliability, but only once you are polling.
22. **The annual-return duration is measured "prior to processing through 12-24".** Compare it with the summed raw start/stop durations, not with any 12/24-derived duration.
23. **Revisions after publication.** The August 2026 revision note covers Anglian and one Northumbrian site. The Thames "Amended" rows are another example. Record file SHA-256 hashes (done in `data/raw/*/_manifest.jsonl`) so you can show which release you used.
24. **Rainfall time base.** Hydrology daily totals run from 09:00 to 09:00. A spill at 07:00 belongs to the previous rain day. Use the 15-minute series (set `include_15min: true`) for event-level modelling.
