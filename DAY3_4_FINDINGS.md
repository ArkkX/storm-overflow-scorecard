# Days 3–4 findings: spills vs rainfall, and checks on the flagged monitors

Run on 8 Dec 2026 on the Mac. 60 tests pass. Commands: `make model`, `make validate`, `make raincheck`. CSVs are in `data/reports/`.

Sources:
- EA start/stop data, 2024 to Sept 2026.
- EA annual returns, 2024 and 2025.
- EA Hydrology daily rain gauges, Sept 2023 to Dec 2026, from 252 gauges within 10 km of an outfall. The median distance to the nearest gauge is 3.7 km.
- Live feed: 79 polls from 3 to 8 Dec.

## Settled this time
- **Hydrology daily totals.** A total stamped D 09:00 covers D 09:00 to D+1 09:00 UTC (GMT, not BST). I checked this against the 15-minute series at 6 gauges. Matches within 0.2 mm were 98% in January and 99.5% in June. The alternatives scored 44–92%. The 15-minute series has 96 readings on both 2025 clock-change days, so it is also UTC. The code's assumption was right, and this gotcha is now closed.

## Day 3: spills vs rainfall

**Model.** For each company, a logistic regression predicts whether a discharge starts on a water day. It uses five inputs:
- rain that day
- rain the day before
- rain over the previous 7 days
- rain over the previous 30 days
- winter
- the overflow's own 2024 spill rate

The model is trained on 2024 and tested on 2025 and 2026.

| | AUC rain model | AUC overflow rate only |
|---|---|---|
| SWS 2025 / 2026 (out of sample) | 0.95 / 0.94 | 0.72 / 0.68 |
| TWL 2025 / 2026 (out of sample) | 0.91 / 0.91 | 0.69 / 0.67 |

Rainfall explains *when* overflows spill very well. Same-day rain dominates the coefficients.

The model does not get the *level* right in later years. In 2025 it predicts 68% more Thames spill starts than happened, and 22% more for Southern. 2024 was an exceptionally wet year, so a model trained on it carries that over. Overflow-level comparisons therefore use each overflow's observed/expected ratio relative to its company's median, not relative to 1.

**Dry-day starts** use the EA definition: no more than 0.25 mm on the day and the day before, at the nearest gauge.

| | 2024 | 2025 | 2026 (to Sept) |
|---|---|---|---|
| SWS: share of spill starts on dry days | 4.7% | 3.6% | 3.2% |
| TWL: share of spill starts on dry days | 7.8% | 9.3% | 6.4% |

These are not the EA's dry-day spill figures. The EA also uses radar and doesn't publish its day window. Here the dry-day test uses one gauge up to 10 km away and daily resolution, so some of these are rain the gauge missed.

**Overflows whose spills barely follow rain** (AUC < 0.65 for both short-term and 30-day rain, with 20 or more spill days). These are the strongest candidates for faulty monitors or for dry-weather discharge:
- **TWL00360, 2026:** 61 spill days, 30 of them dry. Spills are *less* likely on rainy days (AUC 0.35). It spilled 57 times more than its company's median observed/expected ratio would suggest.
- **SWS00163, 2026:** 25 spill days, 18 dry, 140 times the company median.
- **SWS00166, 2026:** 99 spill days, 44 dry.
- **TWL00378 South Moreton** (storm tank): rain-decoupled in both 2024 and 2025, and has two long records that started in dry weather.
- **TWL00034 Benson STW:** rain-decoupled in 2024, and has two dry-start long records.
- Others: TWL00451 Willingale, SWS00389 Ham Lane Lewes, SWS00170 Chestnut Walk WWPS, SWS00401 Hartfield Road CSO.

## Day 4: the flagged cases

### Long records (7 days or more; 647 in total)
Each record gets a rain reading, which is a screening rule, not a verdict:

| | SWS | TWL |
|---|---|---|
| Plausible groundwater / wet season (winter start, wet 30- or 90-day antecedent) | 141 | 174 |
| Plausible storm start | 50 | 129 |
| Started before the data begins (cut at 00:00 on 1 Jan 2024) | 20 | 49 |
| No usable rain data | 12 | 37 |
| Suspect: started in dry weather without a wet antecedent | 7 | 10 |
| Unclear | 5 | 13 |

The three named in Day 2, reviewed by hand against the evidence:
- **SWS00478 Kings Somborne WWTW (170 days).** The record begins at the 1 Jan 2024 file cut, so its real start is in 2023 and outside the data. It ended on 18 June 2024, after the very wet winter of 2023/24. Its later long records (Nov 2024 to Mar 2025, and Feb 2026) all start after wet 90-day spells, and Southern's 2025 return gives "GW inundation". **Reading: plausible groundwater-driven discharge, not a stuck sensor. Not proven.**
- **TWL00009 Amersham Balancing Tanks (154 days, Jan to Jun 2024).** The nearest gauge has data for only 32% of the period, so rain can't judge it. It's in the chalk Chess valley in the same wet winter. **Reading: unresolved. It needs a second gauge or the Chess groundwater level.**
- **TWL00292 Markyate WWTW (153 days, Dec 2024 to May 2025).** It started on a dry day, but 90-day rain was in the gauge's top 3%. Thames cites groundwater. **Reading: plausible groundwater.**

**Most of the 17 "suspect" records are storm tanks at chalk-catchment works in Feb and March, where the company cites groundwater.** For those, the dry-start rule is weak. The ones with no groundwater explanation are TWL00378 South Moreton (twice) and TWL00034 Benson (twice). Both are also rain-decoupled, so they are the best leads.

### Crossness WWTW (TWL00123), 2024: reported 30, recount 34
- No reading of the rule gives 30. Ten variants were tried: zero-length removed, short records dropped, gaps merged, boundary rule, clipping, and counting only blocks with a new start. All give 34 or 29.
- The 37 published records add up to 229.3 h against the 232.6 h reported. **So the return was most likely computed from a slightly different set of records**, for example amended ones, than the EA file holds. The block-by-block breakdown is in `val_blocks_TWL00123_2024.csv`, and this is a question for Thames or the EA.
- Across all 35 non-exact overflow-years, the "a stop exactly on a block boundary also counts in the next block" reading reproduces 19, and "new starts only" reproduces 2. The other **14 are all Thames, and 11 are off by exactly 1**, usually with the recount one lower. That looks like a systematic Thames difference that I haven't identified yet.

### SWS9xxxx live-feed IDs (72, from SWS90003 to SWS90148)
- None appear in any EA start/stop file or annual return.
- They almost never show as spilling across the polls (mean share 0.0), but most report a "latest event" in 2026.
- 32 sit within 50 m of a returned overflow, often at a works such as Worthing, Horsham or Hoo. Another 21 are more than 1 km from any returned outlet.
- **Most likely these are extra monitors that the storm-overflow return doesn't cover**, such as second outlets or emergency overflows. Southern's public pages don't explain them, so **this is unconfirmed**.
- SWS90022's latest event is from 2021.

### Live-feed monitors offline in every poll (TWL 25, SWS 1)
- **6 Thames monitors have EA-recorded discharges after the feed says they went offline.** TWL00636 has 71 since 18 June. For these the live status is wrong or stale, not the monitor.
- 8 are consistent: no EA discharges since they went offline. One is TWL00786 Chigwell Road, offline since 15 Feb, with 72% EDM uptime in its 2025 return ("installation set-up/design issue").
- 11 went offline after the EA data ends (Sept 2026), so they can't be checked yet.

### New: the live feed and the annual return put the same overflow in different places
- 1,500 overflows were matched. 1,310 agree within 50 m, and **43 are more than 1 km apart**.
- The extremes are clear data errors:
  - SWS00347 Gillingham Road CSO: the feed puts it in Gillingham, Kent, but the return's grid ref is on the Hampshire coast, 119 km away.
  - SWS00920 West Common Road, Fawley: the return is right, but the feed puts it in Sussex, 93 km away.
  - SWS00617 Northchapel WWTW is 100 km apart.
  - TWL00743's site name in the return is literally "SWS".

## Caveats
- The rain readings and "suspect" labels are screening rules for review, not findings of fault. Groundwater is the main confounder, and these rules approximate it only from rainfall.
- The poller has 12 gaps over 1 hour, mostly overnight while the Mac sleeps, with a 22.6 h maximum. So "offline in every poll" means in the polls that actually ran.
- `company_cites_groundwater` is true if any of the overflow's returns (2024 or 2025) mention groundwater, infiltration or "GW".
