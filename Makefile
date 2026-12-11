.PHONY: setup ingest ingest-all nrt analyse model validate raincheck score sensitivity dashboard test clean nrt-sync

setup:
	uv sync --extra dev --extra dashboard

# One command for Day 1: download (cached) + normalise + load into DuckDB.
ingest:
	uv run sos ingest

# Same, but every company rather than the scoped two.
ingest-all:
	uv run sos ingest --companies all

# Take one near real-time snapshot (schedule this, e.g. every 15 min via cron).
nrt:
	uv run sos ingest --steps nrt

# Day 2: 12/24 recount, reconciliation, monitor flags (+ CSVs in data/reports/).
analyse:
	uv run sos analyse --csv

# Day 3: spill vs rainfall (needs ingest). raincheck downloads a little 15-min data.
model:
	uv run sos model --csv

raincheck:
	uv run sos raincheck --csv

# Day 4: checks on the flagged cases (needs analyse and model).
validate:
	uv run sos validate --csv

test:
	uv run pytest -q

clean:
	rm -rf data/parquet data/*.duckdb data/*.duckdb.wal

# Day 5: data-quality scorecard (needs analyse, model and validate).
score:
	uv run sos score --csv

# How grades shift under other weights (reads the snapshot `make score` writes).
sensitivity:
	uv run sos sensitivity --csv

# Dashboard (reads the snapshot `make score` writes to data/dashboard/). Opens on localhost:8501.
dashboard:
	uv run --extra dashboard streamlit run app/dashboard.py

# Live-feed history from the cloud poller (.github/workflows/nrt-poll.yml): download the
# nrt-data branch and add its polls to nrt_snapshot. Polls already in the warehouse are skipped.
NRT_REPO ?= ArkkX/storm-overflow-scorecard
nrt-sync:
	rm -rf data/nrt-store && mkdir -p data/nrt-store
	curl -fsSL https://codeload.github.com/$(NRT_REPO)/tar.gz/refs/heads/nrt-data | tar xz -C data/nrt-store --strip-components=1
	uv run sos nrt-load --store data/nrt-store/nrt
