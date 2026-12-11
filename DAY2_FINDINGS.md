# Day 2 findings: 12/24 recount, reconciliation, monitor flags

Run on 5 Dec 2026 on the Mac (53 tests passing). Sources: EA start/stop files (2024, 2025, 2026 to Sept), EA annual returns 2024 and 2025, NRT poller (44 snapshots, 3 Dec 13:03 to 5 Dec 15:05 UTC).

## 1. Recomputed 12/24 counts vs annual returns

| Company | Year | Overflows in return | Reported spills | Recount (literal) | Exact | Within 1 or 5% | Mismatch |
|---|---|---|---|---|---|---|---|
| SWS | 2024 | 978 | 29,355 | 29,336 | 952 | 17 | 0 |
| SWS | 2025 | 977 | 15,554 | 15,552 | 974 | 1 | 0 |
| TWL | 2024 | 590 | 23,061 | 23,059 | 574 | 10 | 1 |
| TWL | 2025 | 581 | 9,189 | 9,185 | 573 | 6 | 0 |

- The literal reading of the rule (blocks anchored on the first discharge, zero-length discharges counted, no stitching across 1 January) reproduces the published counts exactly for 97 to 100% of overflows.
- Stitching split records across 1 January fits slightly *worse* (e.g. TWL 2025: 565 exact vs 573), so the EA/companies appear to count each calendar year independently.
- Dropping zero-length discharges changes nothing at this level.
- The "close" cases are almost all the recount being 1 spill lower than reported (median -1). Plausible cause: companies count a spill block that straddles a file boundary or uses a slightly different block anchor. Not verified.
- Only real mismatch: TWL00123 Crossness WWTW, 2024: reported 30, recount 34 (hours 232.6 vs 229.3).
- Reported spills with no start/stop records: SWS00183 Cinque Ports Way, Hastings (2024, 3 spills, 9.9 h) and SWS00921 West Common Road, Fawley (2024, 1 spill, 0.2 h).
- Durations match (within 0.25 h or 2%) for all but 4 overflow-years.

## 2. Monitor flags from start/stop records

| Company | Year | With records | Stuck-on (record of 7+ days) | Bad duration | Dup/overlap | Spilling >50% of year | EDM operability < 90% |
|---|---|---|---|---|---|---|---|
| SWS | 2024 | 828 | 57 | 0 | 0 | 3 | 105 |
| SWS | 2025 | 800 | 14 | 3 | 0 | 0 | 72 |
| SWS | 2026* | 770 | 57 | 5 | 4 | 0 | n/a |
| TWL | 2024 | 525 | 80 | 0 | 0 | 6 | 33 |
| TWL | 2025 | 444 | 38 | 0 | 0 | 0 | 24 |
| TWL | 2026* | 439 | 70 | 0 | 0 | 0 | n/a |

*2026 runs to September; no annual return yet, so no operability figure.

Longest single records: SWS00478 (169.6 days, 2024), TWL00009 (154 days, 2024), TWL00292 (133 days, 2025). A record that long is either a genuine prolonged discharge (e.g. groundwater-driven) or a stuck sensor. This can't be told apart without rainfall (Day 3) or a manual check (Day 4).

## 3. NRT poller (44 polls over ~2 days)

- Offline in every poll: TWL 26, SWS 1. Offline 30+ days: TWL 18 (the longest, TWL00786, since 15 Feb 2026), SWS 1 (SWS00552, since 17 Jun 2026).
- Reported as spilling for 72+ hours: SWS 4 (SWS00007 since 28 Sep, SWS00803 since 13 Oct), TWL 3.
- NRT IDs absent from every annual return: SWS 72 (the SWS9xxxx series), TWL 1.
- Latest-event check: NRT "latest event" times that fall inside the EA 2026 file's coverage but have no matching EA record (within 30 min): SWS 88 events, TWL 61. Many of these overflows have no 2026 EA records at all.

## Uncertainties
- 12/24 block anchoring and boundary handling are interpretation choices (documented in spillcount.py). The 97 to 100% exact match supports them but doesn't prove them.
- The poller has a 22.6 h gap (the Mac was asleep), so "offline throughout" means across the polls taken, not continuously.
- The NRT latest-event counts are per event, not per overflow. A fix that adds an overflow count is in the repo and will apply on the next sync.
- The SWS9xxxx series: not yet confirmed what these are (new monitors, or a different ID scheme).
