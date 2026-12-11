"""Re-weighting the published component scores."""
import numpy as np
import pandas as pd
import pytest

from sos import scorecard as sc
from sos import sensitivity as se
from sos.cli import main


def ov():
    nan = np.nan
    rows = [  # count, completeness, live_feed, location, rain
        ("TWL1", [100, 100, 100, 100, 100]),
        ("TWL2", [100, 99, 0, nan, 100]),      # missing from feed: D only because live_feed weighs in
        ("TWL3", [100, 100, nan, nan, nan]),   # 2 components: never graded
        ("SWS1", [30, 100, 100, 100, 0]),
        ("SWS2", [100, 100, 100, 100, 50]),
    ]
    df = pd.DataFrame([dict(zip(sc.COMPONENTS, v)) | {"overflow_id": o, "company_code": o[:3]} for o, v in rows])
    return df


def test_named_schemes_sum_to_one_and_equal_matches_scorecard():
    for name, w in se.named_schemes().items():
        assert w.sum() == pytest.approx(1), name
    s = se.overall_scores(ov(), np.full((1, 5), 0.2))[:, 0]
    assert s[1] == pytest.approx((100 + 99 + 0 + 100) / 4)   # NA location skipped, weights renormalised
    assert s[0] == 100


def test_grades_vectorised_match_scalar_grade():
    d = ov()
    S = se.overall_scores(d, np.vstack(list(se.named_schemes().values())))
    n = d[sc.COMPONENTS].notna().sum(axis=1).to_numpy()
    G = se.grades_for(S, n, sc.DEFAULTS)
    for i in range(S.shape[0]):
        for j in range(S.shape[1]):
            assert G[i, j] == sc.grade(S[i, j], n[i], sc.DEFAULTS)


def test_run_reports_grade_moves_and_stability():
    out = se.run(ov(), draws=500, seed=1)
    sch = out["sens_schemes"].set_index(["scheme", "company_code"])
    assert sch.loc[("equal", "ALL"), "overflows_changing_grade"] == 0
    assert sch.loc[("equal", "ALL"), "spearman_vs_equal"] == pytest.approx(1)
    # dropping the live-feed check lifts TWL2 to an A
    assert sch.loc[("drop_live_feed", "TWL"), "grade_A"] == 2
    assert sch.loc[("drop_live_feed", "TWL"), "moved_up"] == 1
    st = out["sens_overflow_stability"].set_index("overflow_id")
    assert st.loc["TWL3", "grade_equal"] == "not graded" and st.loc["TWL3", "share_same_grade"] == 1
    assert st.loc["TWL1", "share_same_grade"] == 1 and st.loc["TWL1", "share_d_or_e"] == 0
    assert 0 < st.loc["TWL2", "share_d_or_e"] < 1
    assert st.loc["TWL2", "best_grade"] == "A"
    rc = out["sens_random_company"].set_index("company_code")
    assert rc["share_draws_ranked_first"].sum() == pytest.approx(1)


def test_sensitivity_cli_end_to_end(data_dir, fake_http):
    for c in ["ingest", "analyse", "model", "validate", "score"]:
        assert main([c, "--data-dir", str(data_dir)]) == 0
    assert main(["sensitivity", "--data-dir", str(data_dir), "--csv", "--draws", "50"]) == 0
    assert (data_dir / "reports" / "sens_schemes.csv").exists()


def test_baseline_follows_configured_weights():
    w = {c: 1.0 for c in sc.COMPONENTS} | {"live_feed": 3.0}
    out = se.run(ov(), {"weights": w}, draws=10)
    row = out["sens_schemes"].query("scheme == 'equal' and company_code == 'ALL'").iloc[0]
    assert row["w_live_feed"] == pytest.approx(3 / 7, abs=1e-4) and row["overflows_changing_grade"] == 0
