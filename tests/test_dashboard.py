"""Dashboard smoke test: every page renders without an exception on the fixture snapshot."""
from pathlib import Path

import pytest

from sos.cli import main

st_testing = pytest.importorskip("streamlit.testing.v1")
APP = Path(__file__).resolve().parents[1] / "app" / "dashboard.py"


def test_dashboard_pages_render(data_dir, fake_http, monkeypatch):
    for c in ["ingest", "analyse", "model", "validate", "score"]:
        assert main([c, "--data-dir", str(data_dir)]) == 0
    snap = data_dir / "dashboard"
    assert (snap / "score_overflow.parquet").exists() and (snap / "meta.json").exists()
    monkeypatch.setenv("SOS_DASHBOARD_DIR", str(snap))
    at = st_testing.AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception, at.exception
    assert len(at.metric) >= 3          # company score tiles on the first page
