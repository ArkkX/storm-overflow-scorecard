# Data sources (confirmed 3 December 2026)

Each source below was opened and its files or schema inspected before code was written.
"Verified" means I saw it myself. "Unverified" means I could not confirm it and you should check.

## 1. EA Start/Stop Detailed Data

- **Catalogue:** https://www.data.gov.uk/dataset/event-duration-monitoring-storm-overflow-start-stop-detailed-data
- **Machine metadata:** https://ckan.publishing.service.gov.uk/api/action/package_show?id=39ba1e24-69ca-4031-badf-e02649b74a7b
- **Access:** plain HTTPS download with no key. The file name must be URL-encoded because it contains spaces:
  `https://environment.data.gov.uk/api/file/download?fileDataSetId=c95ecc47-fa70-4a24-b8cc-098232987526&fileName=<name>`

| File | Contents (verified) |
|---|---|
| `2024 Detailed EDM Start-Stop Data.zip` | 10 company files, a mix of CSV and XLSX |
| `2025 Detailed EDM Start-Stop Data.zip` (28 MB) | 10 company files, a mix of CSV and XLSX |
| `2026 Year to Sept Start-Stop Data.zip` | 10 XLSX files, with one sheet per month or month range |
| `Technical Detail DSP October 2026 .docx` | Not read yet. **Read this on Day 2.** |

- **Coverage:** 2024 onwards only. There is no published start/stop data before 2024, so the recompute-and-compare work covers 2024 and 2025 (plus 2026 to the end of September).
- **Status:** the catalogue says the data "has not been subject to any formal verification by the Environment Agency".
- **Licence:** Open Government Licence v3.0. Attribution: "© Environment Agency copyright and/or database right 2026. All rights reserved."

## 2. EA EDM Annual Returns

- **Catalogue:** https://www.data.gov.uk/dataset/19f6064d-7356-466f-844e-d20ea10ae9fd/event-duration-monitoring-storm-overflows-annual-returns
- **Access:** same download API as above, with `fileDataSetId=c55e170e-3c75-49a5-8026-a961ff94c8e0`. The files are `EDM_<year>_Storm_Overflow_Annual_Return.zip` for 2020 to 2025, plus a long-term trends ZIP.
- **Inside the 2024 and 2025 ZIPs (verified):**
  - an "all water and sewerage companies" XLSX with one sheet per company (2025 adds an "All WaSC" sheet)
  - a summary XLSX
  - a dataset guide README PDF
- **Key columns:**
  - P: Total Duration (hh:mm:ss) before 12/24 processing
  - Q: Counted spills using the 12-24h method
  - R: Long-term average
  - T: EDM operation %
  - U to Z: reason codes
  - 2024 only: "Old format Unique ID - pre-2024"
- **Revisions:** the August 2026 revision note says Anglian's data was revised and one Northumbrian site was corrected, so the LTA and operability figures for that site "may not fully align".
- **Licence:** OGL v3.0. Attribution: "© Environment Agency copyright and/or database right 2025. All rights reserved."
- **Not yet loaded:** 2020 to 2023. These use pre-2024 IDs (for example `ThW0428`) and a layout I have not inspected. The 2024 return's "Old format Unique ID" column is the bridge between the two ID schemes.

## 3. Near real-time feeds (National Storm Overflow Hub)

The Hub at streamwaterdata.co.uk is a catalogue. The data sits in each company's own ArcGIS Feature Service.

| Company | Layer (query with `/query?where=1=1&outFields=*&f=json`) | Max page size | Refresh (from item metadata) |
|---|---|---|---|
| Thames | `https://services2.arcgis.com/g6o32ZDQ33GpCIu3/arcgis/rest/services/Thames_Water_Storm_Overflow_Activity_(Production)_view/FeatureServer/0` | 2000 | every 5 min |
| Southern | `https://services-eu1.arcgis.com/6qJmARkS2dt2IjVA/arcgis/rest/services/SouthernWater_StormOverflowActivity_PROD_view/FeatureServer/0` | 1000 | every 2 min |

- **Fields (verified on both):**
  - `Id` (the EA Unique ID)
  - `Company`
  - `Status`, a coded domain: 1 = Start, 0 = Stop, -1 = Offline
  - `StatusStart`, `LatestEventStart`, `LatestEventEnd`, `LastUpdated` (epoch milliseconds, UTC)
  - `Latitude`, `Longitude`, `ReceivingWaterCourse`
- **No history:** the feeds hold one row per overflow showing its current state and latest event. To reconcile the live feeds against the EA data you must **poll and keep snapshots** (run `make nrt` on a schedule). Past events cannot be backfilled from these feeds.
- **Licence:** CC BY 4.0. The item metadata reads "Thames Water Storm Overflow Activity © 2024 by Thames Water is licensed under CC BY 4.0" and "Southern Water Storm Overflow Activity © 2026 by Southern Water is licensed under CC BY 4.0".
- **Stream's own caveat:** the Hub data "is different to existing regulatory EDM reporting data submitted by water companies to the Environment Agency" (https://portal-streamwaterdata.hub.arcgis.com/pages/storm-overflows-data).
- **Other companies:** `config/sources.yaml` lists the endpoints for the other 7 English companies, which I found through the ArcGIS search API. Their schemas are **unverified**.
- **Thames Water's own API (https://data.thameswater.co.uk/):** it may offer historical alerts, but the page is a JavaScript-only portal and I could not read its endpoints, authentication or terms. **Unverified.**

## 4. EA rainfall

- **Hydrology API (used):** https://environment.data.gov.uk/hydrology. It holds quality-flagged rainfall series at about 995 stations, with daily (`-rainfall-t-86400-mm-qualified`) and 15-minute (`-rainfall-t-900-mm-qualified`) measures.
  - Example: `/hydrology/id/measures/{id}/readings?mineq-date=2025-01-05&max-date=2025-01-06`
  - Daily values are 09:00 to 09:00 totals: a reading dated 2025-01-05 has dateTime 2025-01-05T09:00:00.
  - Licence: OGL v3 (`"licenseName":"OGL 3"` in the API metadata).
- **Flood-monitoring API (not used for history):** https://environment.data.gov.uk/flood-monitoring. It has real-time 15-minute tipping-bucket readings, and its daily archive CSVs exist for recent dates. The file `readings-full-2025-01-01.csv` returned 404, so it cannot supply 2024 or 2025 history. It is fine for live monitoring. Licence: OGL v3. The API labels itself "Beta service".
- **Unverified:** whether Hydrology `dateTime` values (which carry no offset) are GMT. The code assumes they are.

## 5. How the IDs link (verified on 2025 data)

`overflow_id` = the EA "Unique ID", which is 3 letters plus 5 digits (`TWL00002`, `SWS00005`). It is the join key across all three EDM sources.

| | Thames | Southern |
|---|---|---|
| Overflows in the 2025 annual return | 581 | 977 |
| Overflows in the 2025 start/stop file | 444 | 800 |
| Start/stop IDs missing from the annual return | **0** | **0** |
| NRT feed rows | 573 | 1,005 |
| NRT IDs missing from the annual return | 3 (incl. `TWL00000`) | **72** (a `SWS9xxxx` series) |
| Annual-return IDs missing from the NRT feed | 11 | 44 |

To join rainfall, the code converts the annual return's outlet NGR to an easting and northing, then links each overflow to its k nearest Hydrology stations within 10 km.

## 6. The 12/24 counting method

Verbatim from Ofwat's PR24 storm overflows performance commitment definition (§1.2), which footnotes it as the EA's September 2018 method:
https://www.ofwat.gov.uk/wp-content/uploads/2023/05/Storm-overflows-PC-definition.pdf

> Start counting when the first discharge occurs. Any discharge (or discharges) in the first 12-hour block are counted as one spill. Any discharge (or discharges) in the next and subsequent 24-hour blocks are each counted as one additional spill per block. Continue counting until there is a 24-hour block with no discharge. For the next discharge after the 24-hour block with no discharge, begin again with the 12-hour and 24-hour block spill counting sequence.

The same wording appears in the EA's permit guidance:
https://www.gov.uk/government/publications/water-companies-environmental-permits-for-storm-overflows-and-emergency-overflows

**The sources do not specify** whether blocks are anchored to the first discharge or to clock time, how 31 December and 1 January are handled, or any minimum-duration or merge rule. See GOTCHAS.md.

## Attribution block for the dashboard and write-up

> Contains Environment Agency information © Environment Agency and/or database right, licensed under the Open Government Licence v3.0. Contains Thames Water and Southern Water storm overflow activity data, licensed under CC BY 4.0. Spill counting method as defined by Ofwat/Environment Agency.
