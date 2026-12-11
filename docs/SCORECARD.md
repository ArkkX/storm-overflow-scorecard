# Data-quality scorecard

`make score` (or `uv run sos score --csv [--year 2025]`) needs `analyse`, `model` and `validate` to have run first.

## What the score measures

The score measures **how far the published data can be trusted**. It does not measure how much an overflow spills. A site that spills 200 times a year and reports all 200 correctly scores well.

The scored year is 2025. That is the latest year with both an EA annual return and EA start/stop data. The rain-independence component also uses every later year of start/stop and rain data (2026 to September). Otherwise a monitor that goes wrong in 2026 would keep an A on a 2025 score; that happened to TWL00360 and SWS00163 on the first real run. The live-feed components use the feed as polled now (December 2026), so they describe today's feed rather than the feed in 2025.

## Components (each 0–100, or NA when there is nothing to test)

| Component | Source | Scoring |
|---|---|---|
| **Count agreement** | Annual return vs our 12/24 recount of the EA start/stop records (`fct_reconciliation`, `val_count_sensitivity`) | Count part: exact match = 100; reproduced by a tested reading of the rule (touch counts, new starts only, merge gaps, etc.) = 90; close (within 1 or 5%) = 75; anything else = 0. Duration part: hours match = 100, otherwise 0. Combined as 70% count + 30% duration. |
| **Completeness** | EDM operation % in the return; malformed records (`fct_monitor_flags`) | EDM operation %, minus 10 for zero or negative-length records and minus 10 for duplicate or overlapping records. |
| **Live feed** | Company live feed polled every 15 min (`nrt_monitor_summary`, `val_nrt_offline`, `nrt_latest_event_check`) | Average of three parts. Present in the feed = 100 (absent = 0, and the other parts are skipped). If the overflow is absent under its own ID but a feed ID that is in no return sits within 50 m of its outlet, the component scores 50 instead, because the feed probably carries it under another ID. Status: online = 100; offline in every poll = 50; offline but the EA data has discharges after the offline date = 0. Feed events: % of the feed's events (within EA coverage) that match an EA record within 30 min. |
| **Location** | Feed lat/lon converted to British National Grid vs the outlet grid reference in the return (`val_nrt_location_check`) | Under 50 m = 100; 50–200 m = 75; 200–1000 m = 40; over 1 km = 0. |
| **Rain independence** | Rainfall model (`fct_rain_response`, `fct_long_record_rain`), score year and later | 100 with no flags, 50 with one, 0 with two or more (flags from all those years count). NA if no year had 10 or more spill starts and there are no flags. |

**Overall** is the weighted mean of the components that could be scored. The weights are 20% each and are set in `config/sources.yaml` under `scorecard.weights`. An overflow with fewer than 3 scored components is shown as "not graded".

**Grades:** A ≥ 90, B ≥ 75, C ≥ 60, D ≥ 40, E < 40.

**Company score** is the mean of its overflows' overall scores, so each overflow counts equally. The company table also shows two things the per-overflow view cannot:
- feed IDs that are in no annual return (the SWS9xxxx set);
- overflows with EA records but no row in the return.

### Why a missing feed scores 0

Since 1 January 2025, English sewerage companies must publish every storm overflow discharge within an hour ([Water Industry Act 1991, s.141DA](https://www.legislation.gov.uk/ukpga/1991/56/section/141DA)). The Act doesn't name the National Storm Overflow Hub feed and allows exceptions by regulation, so an overflow in the annual return that never appears in the feed is strong evidence of a gap in the published data, not proof of a breach. Aasrit decided to keep it at 0 on 8 Dec 2026.

**Only where the overflow is still operating.** The feed has only been polled since 3 December 2026, nearly a year after the end of the 2025 score year, so absence from today's feed says nothing about 2025 for an overflow that has since closed or changed ID. A missing overflow therefore scores 0 only when the EA start/stop data shows it discharging after the score year (in 2026). Otherwise the live-feed check is not scored, and the overflow gets a `suspect_missing_from_live_feed_not_scored` flag that keeps it visible. Set `scorecard.missing_feed_needs_later_discharges: false` to go back to scoring every missing overflow 0.

### Why equal weights

No source tells us that one failure mode matters more than another. Equal weights are the simplest choice we can defend. The component scores are all published, so anyone can re-weight them.

## Flags (`score_flags`)

Each problem becomes one row: overflow, component, flag name and an evidence sentence with the numbers. Every flag is named `suspect_*`. A flag means the data needs checking. It does **not** mean the monitor is faulty.

| Flag | Trigger |
|---|---|
| suspect_count_disagrees | Return count is not an exact match to the recount (names the rule variant that reproduces it, if any) |
| suspect_duration_disagrees | Return hours don't match the summed or unioned record hours (within 2% or 0.25 h) |
| suspect_low_monitor_uptime | EDM operation below 90%, with the company's stated reason |
| suspect_malformed_records / suspect_duplicate_records | Zero or negative-length records / duplicate or overlapping records |
| suspect_missing_from_live_feed | In the return but never seen in the company's feed |
| suspect_feed_uses_different_id | Not in the feed under its own ID, but an unreturned feed ID sits within 50 m of its outlet |
| suspect_feed_offline / suspect_feed_offline_while_discharging | Offline in every poll, or offline while the EA data shows discharges |
| suspect_feed_event_not_in_ea | A feed event within EA coverage has no matching EA record |
| suspect_location_mismatch | Feed location is 200 m or more from the return's outlet |
| suspect_excess_spill_starts | ≥ 10 starts, at least 2× the starts expected from rainfall and this overflow's other years, Poisson p < 0.001 |
| suspect_dry_day_spill_starts | ≥ 3 starts on EA-defined dry days (≤ 0.25 mm on the day and the day before), Poisson p < 0.001 against the model's expectation |
| suspect_rain_decoupled | Spill starts barely track rain (AUC < 0.65 for both 2-day and 30-day rain) |
| suspect_long_discharge_in_dry_weather | A discharge of 7+ days that started in dry weather without wet antecedent conditions, or ran through a 14+ day dry spell |

**Confounders.** Groundwater infiltration, tide locking and high river levels can make a working monitor show any of the rain flags. Where the company's stated reason for high spills (in any year's return) mentions groundwater or infiltration, the evidence says so. Investigation and improvement text is not used, because it mentions infiltration work routinely. The flag is kept, because the claim is the company's, not ours.

## The rainfall model behind the rain flags

- **Unit.** A water day (09:00–09:00 UTC) on which the overflow was not already spilling. The outcome is whether a spill started.
- **Model.** A logistic model per company. The features are:
  - rain on the day and the day before;
  - rain over days 2–7, 8–37 and 8–97;
  - winter;
  - the overflow's own spill-start rate.
- **Fitting.** Leave one year out: each year is predicted by a model fitted on the other years, using the overflow's spill-start rate from those other years.
- **Recalibration.** One intercept shift per company-year makes total expected starts equal total observed starts. This removes year-level drift, which was the original train-on-2024 model's 2025 over-prediction. It does not change the ranking (AUC). Expected counts per overflow are therefore relative to the company's year.

All three variants are reported in `fct_rain_model_score` so the change is visible:
- A: the original;
- B: leave one year out;
- C: B plus recalibration.

**Limits.**
- An overflow with only one year of data has no "other years". Its expectation uses the company average, and the excess-starts flag is not raised for it.
- Expected dry-day starts fit 2025 and 2026 well. In 2024 they fall well short of what was observed (SWS 776 observed vs 278 expected; TWL 775 vs 511), probably because of the very wet winter of 2023/24 and high groundwater. A dry-day flag based on 2024 would be weak, and the scorecard uses 2025 onward.
- The model only uses days with a complete rain history (97 days back). Where a gauge has gaps, spill starts on those days are left out of the observed and the expected counts alike. The flags stay fair, but they understate the problem. TWL00360 in 2026 is an example: the gauge has readings for 175 of 273 days, and the flag counts 8 of its 30 dry-day starts.
- The nearest rain gauge can be several km away. Convective summer storms can miss it, which makes starts look dry.

## How much the grades depend on the weights

`make sensitivity` (or `uv run sos sensitivity --csv [--alpha 10]`) re-weights the published component scores and reports what moves. It reads the `score_overflow` snapshot that `make score` writes, re-runs no analysis, and uses the scorecard's own rules: NA components are skipped and the weights renormalised, and fewer than 3 scored components means "not graded". It tries:

- **Named schemes:** drop one component (the other four get 25% each) or double one (it gets 1/3, the others 1/6 each). Ten schemes besides equal.
- **Random weights:** 2,000 draws from a Dirichlet distribution (seed 0). With `--alpha 1` (the default) every weighting that sums to 1 is equally likely, including extreme ones: in 5% of draws one component gets more than 69%. With `--alpha 10` each weight usually stays between 11% and 30%, a "reasonable people could differ" range.

Outputs in `data/reports/`: `sens_schemes.csv` (per scheme and company: score, grade counts, grade moves, D/E overflows gained and lost, Spearman rank correlation with equal weights), `sens_random_company.csv`, `sens_random_summary.csv` and `sens_overflow_stability.csv` (per overflow: score range, best and worst grade, share of draws with the same grade, share graded D or E).

**Results on the 8 Dec 2026 scores (2025, 1,505 graded overflows, missing feed scored only where the overflow still discharges):**

- **Both companies are A under every weighting tried.** Across the ten named schemes SWS ranges from 94.9 to 96.9 and TWL from 93.9 to 96.3. Under fully random weights the lowest company score is 90.4 (TWL).
- **SWS scores higher than TWL under every named scheme,** by 0.9 points with equal weights, and in 80% of fully random draws (98% at alpha 10). Treat this with care: most of the lead comes from which overflows are graded at all. 43 SWS overflows (and 10 TWL) are not graded because they are missing from the feed with no discharges since 2025, and 9 of those SWS overflows had low uptime. Under the earlier rule, which scored all of them 0, SWS led by only 0.2 points and TWL came out ahead under three of the ten schemes.
- **Only 2 overflows are D, and both are robust.** TWL00636 (in the feed but offline while discharging, and failing the location and rain checks) is D or E in 95% of alpha-10 draws. TWL00811 (missing from the feed while still discharging in 2026) is D or E in 70%. Neither is D or E in every fully random draw, because putting almost all the weight on the count check gives both a C. The named schemes give 1 to 7 D or E grades, except doubling the location weight, which gives 25.
- **Most overflow grades are stable.** 1,036 of 1,505 (69%) keep their equal-weights grade in at least 90% of fully random draws, and 1,179 (78%) at alpha 10. The moves are mostly overflows sitting at a grade boundary: many A grades are exactly 90.0 (four components at 100, rain independence at 50), and any extra weight on rain drops them to B.
- **Overflow rankings mostly hold.** The Spearman correlation with the equal-weights scores is 0.83 to 1.00 for every scheme except dropping completeness (0.73), probably because many overflows tie on the other components and completeness is what separates them.

Under the earlier rule (every overflow missing from the feed scored 0, `missing_feed_needs_later_discharges: false`) there were 11 D grades. 10 of them were overflows missing from the feed that also had EDM uptime below 90%. Dropping the live-feed check removed 10 of the 11, and doubling it gave 52 D or E grades, so that D list rested on the live-feed weight.

In short: the A grades for both companies hold under any weighting, and so do the two D grades. The gap between the companies is mostly about which overflows can be graded, so it shouldn't be read as a ranking.
