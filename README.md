# Can England's storm overflow data be trusted?

An independent data-quality scorecard for storm overflow (sewage spill) monitoring data, covering Thames Water and Southern Water. It rebuilds the official spill counts from the Environment Agency's raw records, checks them against the annual returns and the companies' live feeds, models spills against rainfall, and scores how far each overflow's published data can be trusted.

[![tests](https://github.com/ArkkX/storm-overflow-scorecard/actions/workflows/tests.yml/badge.svg)](https://github.com/ArkkX/storm-overflow-scorecard/actions/workflows/tests.yml)

**Python · DuckDB · Parquet · statsmodels · scikit-learn · Streamlit** · 70 tests

![Dashboard: company comparison](docs/img/company.png)
![Dashboard: drill-down for TWL00360, daily rain against spill days](docs/img/drilldown.png)

## What the data shows

**Both companies look fine on average, and the average hides a handful of monitors and records that don't add up.** Thames and Southern both average an A for how far their 2025 data can be trusted (95.2 and 96.1 out of 100), and 97–100% of their reported spill counts can be rebuilt exactly from the EA's raw records. These are the cases that can't:

- **SWS00166 looks like a faulty sensor.** It logged 99 spill starts in 2026 against 3.8 expected from rainfall, a year after its monitor was working only 48% of the time.
- **TWL00360, Savoy Street CSO, spills when it doesn't rain.** 30 of its 61 spill days in 2026 were dry, and it is *less* likely to spill on a rainy day (AUC 0.35).
- **Crossness WWTW (TWL00123) doesn't reconcile.** Thames reported 30 spills for 2024. The EA's own records recount to 34, no reading of the counting rule gives 30, and the records add up to 229.3 hours against 232.6 reported.
- **6 Thames monitors show as offline in the live feed while the EA records them discharging.** TWL00636 has 71 recorded discharges after the date the feed gives for it going offline (18 June).
- **43 overflows are in two places at once.** The live feed and the annual return put them more than 1 km apart. SWS00347 is 119 km out: Kent in one, the Hampshire coast in the other.

Behind these sit wider gaps: 55 overflows in the 2025 returns never appear in the live feeds, and Southern's feed carries 72 IDs that appear in no EA data. The company grades are supporting evidence, not a ranking: Southern scores higher mostly because 43 of its overflows that are missing from the feed can't be graded, and only two overflows grade D (TWL00636 and TWL00811).

Every flag is a lead for checking, not a finding of fault.

## The problem

Storm overflow monitoring reaches the public in three versions that are rarely checked against each other:

1. **EA annual returns:** one row per overflow per year, with the 12/24 spill count, total hours and monitor uptime.
2. **EA start/stop records:** every logged discharge, from 2024 onwards. The EA says this data "has not been subject to any formal verification".
3. **Company live feeds:** near real-time status through the National Storm Overflow Hub, which warns that it "is different to existing regulatory EDM reporting data".

Spill maps show what the data says. This project checks whether the counts can be rebuilt from the records, whether the sources agree on which overflows exist and where they are, and whether each monitor behaves like a working sensor.

## Data and its limits

| Source | Coverage used | Main limit |
|---|---|---|
| [EA start/stop data](https://www.data.gov.uk/dataset/event-duration-monitoring-storm-overflow-start-stop-detailed-data) | 2024, 2025, 2026 to Sept | Starts in 2024; records are cut at midnight on 1 January |
| [EA annual returns](https://www.data.gov.uk/dataset/19f6064d-7356-466f-844e-d20ea10ae9fd/event-duration-monitoring-storm-overflows-annual-returns) | 2024, 2025 | Layout and duration encoding change between years; revised after publication |
| [Company live feeds](https://portal-streamwaterdata.hub.arcgis.com/pages/storm-overflows-data) | Polled every 15 min from 3 Dec 2026 | Current state only, no history; gaps when the polling laptop slept (max 22.6 h) |
| [EA Hydrology](https://environment.data.gov.uk/hydrology) daily rain | Sept 2023 – Dec 2026, 252 gauges ≤ 10 km from an outfall | Median nearest gauge 3.7 km away; some long gaps |
| [Ofwat PR24 definition](https://www.ofwat.gov.uk/wp-content/uploads/2023/05/Storm-overflows-PC-definition.pdf) §1.2 | 12/24 counting rule | Doesn't say how blocks are anchored or how 1 January is handled |

The files were messy: a Thames "CSV" that is really an Excel workbook, five timestamp encodings, and a Southern sheet with 1,048,043 rows of which 52,683 are real. The ingestion sniffs formats, matches headers by pattern and logs a SHA-256 hash of every file. Details: [docs/SOURCES.md](docs/SOURCES.md), [docs/GOTCHAS.md](docs/GOTCHAS.md).

## Method

1. **Ingest** (`make ingest`): download and cache the EA files, normalise, load into DuckDB; poll the live feeds every 15 minutes; link each outfall to rain gauges within 10 km.
2. **Recount and reconcile** (`make analyse`): rebuild the 12/24 count per overflow-year (blocks anchored on the first discharge, each calendar year on its own) and compare it with the return. Ten alternative readings of the rule were tested on the cases that don't match.
3. **Check the monitors** (`make validate`): stuck-on records of 7+ days, malformed and duplicate records, low uptime, offline feeds, feed events with no EA record, feed locations that disagree with the return.
4. **Model spills against rain** (`make model`): a per-company logistic regression on whether a spill starts on a water day (09:00–09:00 UTC), using short- and long-window rain, season and the overflow's own rate. Each year is predicted from the other years, then recalibrated with one intercept per company-year.
5. **Score** (`make score`): five checks, 20% each, into a 0–100 score and grade per overflow and per company.

The rain-day boundary was tested, not assumed: Hydrology daily totals stamped D 09:00 match the 15-minute series for D 09:00 to D+1 09:00 UTC on 98–99.5% of days, against 44–92% for the alternatives.

## Findings

### The counts can be rebuilt almost exactly

| Company | Year | Overflows | Reported spills | Recounted | Exact | Within 1 or 5% | Mismatch |
|---|---|---|---|---|---|---|---|
| Southern | 2024 | 978 | 29,355 | 29,336 | 952 | 17 | 0 |
| Southern | 2025 | 977 | 15,554 | 15,552 | 974 | 1 | 0 |
| Thames | 2024 | 590 | 23,061 | 23,059 | 574 | 10 | 1 |
| Thames | 2025 | 581 | 9,189 | 9,185 | 573 | 6 | 0 |

- Stitching spills across 1 January fits worse (Thames 2025: 565 exact against 573), so each year appears to be counted on its own.
- **Crossness (TWL00123) 2024:** no rule variant gives the reported 30, and the 37 published records total 229.3 h against 232.6 h reported. The return was most likely computed from a different set of records than the EA file holds.
- Of 35 non-exact overflow-years, 21 are reproduced by a tested rule variant. The other 14 are all Thames, and 11 are off by exactly one spill: a systematic difference not yet identified.

### The live feeds disagree with the returns

- 11 Thames and 44 Southern overflows in the 2025 returns never appear in the feed.
- Southern's 72 SWS9xxxx feed IDs are in no EA file. 32 sit within 50 m of a returned overflow; they look like extra monitors the return doesn't cover, but this is **unconfirmed**.
- Of 1,500 overflows matched by ID, 43 are more than 1 km apart. SWS00347 is in Gillingham, Kent, in the feed and on the Hampshire coast in the return, 119 km away.
- 6 Thames monitors shown offline in every poll have EA-recorded discharges after going offline (TWL00636 has 71).

### Rainfall exposes monitors that don't follow it

| Out-of-sample AUC (first model, trained on 2024) | 2025 | 2026 |
|---|---|---|
| Southern: rain model / spill rate only | 0.95 / 0.72 | 0.94 / 0.68 |
| Thames: rain model / spill rate only | 0.91 / 0.69 | 0.91 / 0.67 |

The first model over-predicted 2025 spill starts (Thames +68%, Southern +22%) because 2024 was exceptionally wet; the recalibrated model removes that drift and keeps an AUC of 0.89–0.95. The strongest leads:

- **TWL00360, 2026:** 61 spill days, 30 of them dry; spills are *less* likely on rainy days (AUC 0.35).
- **SWS00166, 2026:** 99 spill starts against 3.8 expected, after 48% monitor uptime in 2025. Looks most like a sensor fault.
- **SWS00163, 2026:** 25 spill days, 18 dry.
- **TWL00378 South Moreton, TWL00034 Benson:** rain-decoupled, each with two long discharges that began in dry weather and no groundwater explanation.

Of 647 discharges lasting 7+ days, 315 screen as plausible groundwater or wet-season and only 17 as started in dry weather without a wet antecedent period, mostly at chalk-catchment works where the company cites groundwater.

## The scorecard

| Check (20% each) | Compares | Scoring |
|---|---|---|
| Count agreement | Return vs 12/24 recount | Exact 100, rule variant 90, close 75, else 0 (70% count, 30% hours) |
| Completeness | Uptime and record quality | EDM operation %, −10 each for malformed and duplicate records |
| Live feed | Return vs polled feed | Presence, online status, events matched to EA; missing = 0 (50 if a feed ID sits within 50 m) |
| Location | Feed vs return coordinates | < 50 m 100, < 200 m 75, < 1 km 40, else 0 |
| Rain independence | Rain flags, 2025 onwards | No flags 100, one 50, two or more 0 |

Grades: A ≥ 90, B ≥ 75, C ≥ 60, D ≥ 40, E < 40. Each deduction is a named `suspect_*` flag with an evidence sentence. Missing from the live feed scores 0 on that check, but only where the EA data shows the overflow still discharging after 2025, because the feed has only been polled since December 2026. The other 53 missing overflows are flagged but not scored on that check, so most of them can't be graded. Since 1 January 2025 the law has required English sewerage companies to publish every storm overflow discharge within an hour ([Water Industry Act 1991, s.141DA](https://www.legislation.gov.uk/ukpga/1991/56/section/141DA)). The Act doesn't name the Hub feed, and it allows exceptions by regulation, so a missing overflow is strong evidence of a publishing gap, not proof of a breach. Rain evidence includes 2026, which moved TWL00360 and SWS00163 from A to B and C. Full method: [docs/SCORECARD.md](docs/SCORECARD.md).

The equal weights are a judgement call, so `make sensitivity` re-scores everything under other weightings. Both companies stay A under every weighting tried, and the two D grades (TWL00636 and TWL00811) stay D or E in most of them. Southern scores higher than Thames, but mostly because 43 of its overflows can't be graded, so that isn't a ranking. The live feed has only been polled since December 2026, so an overflow missing from it scores 0 for 2025 only if the EA data shows it still discharging in 2026. Details: [docs/SCORECARD.md](docs/SCORECARD.md#how-much-the-grades-depend-on-the-weights).

| Grades, 2025 data (8 Dec 2026 data, 11 Dec 2026 rules) | A | B | C | D | Not graded | Company score |
|---|---|---|---|---|---|---|
| Southern (977 overflows) | 778 | 137 | 19 | 0 | 43 | 96.1 |
| Thames (581 overflows) | 458 | 95 | 16 | 2 | 10 | 95.2 |

Count agreement is near perfect for both companies (100.0 and 99.8 out of 100). Rain independence is the weakest check, especially for Thames (82.3 against Southern's 91.6).

The Streamlit dashboard ([docs/DASHBOARD.md](docs/DASHBOARD.md)) has a company comparison, a filterable list of suspect monitors, and a per-overflow drill-down plotting daily rain against spill days.

## Limitations

- **The 12/24 rule is ambiguous.** A 97–100% exact match supports the reading used, but doesn't prove it.
- **Groundwater is the main confounder.** Infiltration, tide locking and high rivers can make a working monitor look rain-decoupled. The model sees only rainfall; where the company cites groundwater the evidence says so.
- **Gauges are a proxy.** The nearest gauge can miss summer storms, and gauge gaps make flags undercount (TWL00360's flag counts 8 of its 30 dry starts). The dry-day shares here (3.2–9.3%) aren't comparable with the EA's radar-based figures.
- **2024 dry-day expectations are weak** (Southern 776 observed vs 278 expected), so scoring uses 2025 onwards.
- **The live-feed record is short** and was polled from a laptop, and it describes the feed now, not in 2025.
- **Unconfirmed:** what the SWS9xxxx IDs are; why Crossness 2024 differs; what changed in the 49 Thames 2025 rows marked "Amended"; and whether any overflow missing from the feed is covered by an exception or published somewhere else.

## Next steps

1. Ask Thames or the EA about Crossness 2024 and the off-by-one Thames years; ask Southern about the SWS9xxxx IDs.
2. Add groundwater levels or a second gauge for chalk catchments (starting with Amersham, TWL00009).
3. Move the poller to a scheduled cloud job.
4. Re-run on the full 2026 data and extend to the other seven English water and sewerage companies.

---

## Run it yourself

```bash
# needs Python 3.11+ and uv (https://docs.astral.sh/uv/)
make setup
make ingest        # download (cached) → normalise → load into data/warehouse.duckdb
make analyse       # 12/24 recount and reconciliation
make model         # spills vs rainfall
make validate      # checks on flagged monitors
make score         # scorecard + dashboard snapshot
make dashboard     # http://localhost:8501
make test
```

`make ingest` is idempotent, so you can run it as often as you like:

- Downloads are cached in `data/raw/`, and their SHA-256 hashes are logged.
- EA tables are rebuilt from the raw files on every run.
- Rainfall is upserted.

Other options:

```bash
uv run sos ingest --steps startstop,annual     # pick steps: startstop, annual, nrt, rainfall
uv run sos ingest --companies all              # every English company, not just TWL,SWS
uv run sos ingest --refresh                    # force re-download
make nrt                                       # one live-feed snapshot
ops/install_nrt_poller.sh                      # macOS: snapshot every 15 min via launchd
ops/install_nrt_poller.sh --uninstall          # stop polling
make nrt-sync                                  # load the cloud poller's history (nrt-data branch)
```

A GitHub Actions job (`.github/workflows/nrt-poll.yml`) also polls every 15 minutes and commits only the rows that changed to the `nrt-data` branch, so the record no longer depends on a laptop being awake. See [docs/NRT_CLOUD.md](docs/NRT_CLOUD.md).

The live feeds keep no history, so polling is the only way to build a record that can be checked against the EA's later releases. Poll logs go to `data/logs/nrt.log`. API calls are throttled to one every 0.5 s per host, and the code backs off on 429/503 responses, honouring `Retry-After` when the server sends it.

## Repository layout

```
config/sources.yaml     every URL, scope setting and scorecard weight
sql/                    warehouse schema, views and analysis queries
src/sos/
  cli.py                `sos` entry point (ingest, analyse, model, validate, raincheck, score)
  http.py               cached, retrying downloads + manifest
  normalise.py          format sniffing, header matching, timestamp/duration/NGR parsing
  ea_startstop.py       EA start/stop detailed data
  ea_annual.py          EA annual returns (2024+)
  nrt.py                National Storm Overflow Hub feeds (snapshot polling)
  nrt_store.py          compact change-only store for the cloud poller, and its rebuild
  rainfall.py           EA Hydrology API rain gauges + nearest-gauge linking
  spillcount.py         12/24 spill counting
  analyse.py            recount, reconciliation, monitor flags
  rainmodel.py          spill vs rainfall model
  validate.py           checks on flagged monitors
  geo.py                WGS84 → British National Grid conversion
  scorecard.py          scores, grades and flags
app/dashboard.py        Streamlit dashboard
tests/                  fixtures that reproduce every real-file quirk, plus an end-to-end run
docs/                   SOURCES, DATA_MODEL, GOTCHAS, SCORECARD, DASHBOARD
data/                   raw downloads, DuckDB, Parquet (git-ignored)
```

## Credits

Designed and directed by Aasrit: the question, the scope, the choice of sources and the judgement calls in the scorecard (such as fixing the rain model before scoring, and scoring overflows missing from the live feed as 0) were theirs, and every result was run and reviewed on their machine. [Claude](https://claude.ai) (Anthropic) was used as a coding and writing assistant and drafted much of the code and documentation under that direction.

## Licences and attribution

The code is released under the [MIT Licence](LICENSE). The data it downloads keeps its own licence:

Contains Environment Agency information © Environment Agency and/or database right, licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). Contains Thames Water and Southern Water storm overflow activity data, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Spill counting method as defined by Ofwat/Environment Agency. See `docs/SOURCES.md` for details.
