"""How much do the scorecard's grades depend on the equal 20% weights?

The overall score is a weighted mean of five component scores. Equal weights are a judgement
call (docs/SCORECARD.md, "Why equal weights"). This module re-weights the *published* component
scores, without re-running any analysis, and reports what moves:

  named schemes   equal (the baseline); drop one component (the other four share its weight);
                  double one component (it gets 1/3, the other four 1/6 each)
  random weights  draws from a flat Dirichlet(1,1,1,1,1): every weighting that sums to 1 is
                  equally likely, so no component is favoured

For each it reports company scores and grades, how many overflows change grade, which overflows
are graded D or E, and how well the overflow ranking holds (Spearman rank correlation).

Re-weighting uses the same rule as the scorecard: an overflow's NA components are left out and
the remaining weights are renormalised. An overflow with fewer than 3 scored components stays
"not graded" whatever the weights. Company score = mean of its overflows' overall scores.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .scorecard import COMPONENTS, DEFAULTS, grade

LOW_GRADES = ("D", "E")
SHORT = {"count_agreement": "count", "completeness": "completeness", "live_feed": "live_feed",
         "location": "location", "rain_independence": "rain"}


def named_schemes(base: dict | None = None) -> dict[str, np.ndarray]:
    """'equal' is the baseline: the configured scorecard weights (equal unless changed), normalised."""
    k = len(COMPONENTS)
    b = np.array([float((base or {}).get(c, 1 / k)) for c in COMPONENTS])
    out = {"equal": b / b.sum()}
    for i, c in enumerate(COMPONENTS):
        w = np.full(k, 1 / (k - 1))
        w[i] = 0
        out[f"drop_{SHORT[c]}"] = w
    for i, c in enumerate(COMPONENTS):
        w = np.full(k, 1 / (k + 1))      # 1/6 each ...
        w[i] = 2 / (k + 1)               # ... and 1/3 for the doubled one
        out[f"double_{SHORT[c]}"] = w
    return out


def overall_scores(ov: pd.DataFrame, W: np.ndarray) -> np.ndarray:
    """Overall score per overflow (rows) under each weight vector (columns of the result).

    W is (n_schemes, 5). Matches scorecard.build: NA components are skipped, weights renormalised."""
    vals = ov[COMPONENTS].astype(float).to_numpy()
    avail = ~np.isnan(vals)
    num = np.nan_to_num(vals) @ W.T
    den = avail.astype(float) @ W.T
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(den > 0, num / den, np.nan)
    return out


def grades_for(scores: np.ndarray, n_scored: np.ndarray, cfg) -> np.ndarray:
    """Vectorised scorecard.grade over a (n_overflows, n_schemes) array."""
    out = np.full(scores.shape, "not graded", dtype=object)
    gradable = (n_scored >= cfg["min_components_for_grade"])[:, None] & ~np.isnan(scores)
    # thresholds high to low: assign the first band each score clears
    assigned = ~gradable
    for lo, g in cfg["grades"]:
        hit = gradable & ~assigned & (scores >= lo)
        out[hit] = g
        assigned |= hit
    out[gradable & ~assigned] = cfg["grades"][-1][1]
    return out


def _spearman(a: np.ndarray, b: np.ndarray) -> float:
    m = ~np.isnan(a) & ~np.isnan(b)
    if m.sum() < 3:
        return np.nan
    return float(pd.Series(a[m]).rank().corr(pd.Series(b[m]).rank()))


def run(ov: pd.DataFrame, cfg: dict | None = None, draws: int = 2000, seed: int = 0,
        alpha: float = 1.0) -> dict[str, pd.DataFrame]:
    """ov: score_overflow (needs overflow_id, company_code and the five component columns)."""
    cfg = {**DEFAULTS, **(cfg or {})}
    ov = ov.reset_index(drop=True)
    n_scored = ov[COMPONENTS].notna().sum(axis=1).to_numpy()
    comp = ov["company_code"].to_numpy()
    companies = sorted(pd.unique(comp))

    # ---------------------------------------------------------------- named schemes
    schemes = named_schemes(cfg.get("weights"))
    names = list(schemes)
    W = np.vstack([schemes[n] for n in names])
    S = overall_scores(ov, W)
    G = grades_for(S, n_scored, cfg)
    base_s, base_g = S[:, 0], G[:, 0]
    graded = base_g != "not graded"

    rows = []
    for j, name in enumerate(names):
        for co in companies + ["ALL"]:
            m = np.ones(len(ov), bool) if co == "ALL" else comp == co
            g = G[m, j]
            low = set(ov.loc[m & np.isin(G[:, j], LOW_GRADES), "overflow_id"])
            low0 = set(ov.loc[m & np.isin(base_g, LOW_GRADES), "overflow_id"])
            changed = (G[m, j] != base_g[m]) & graded[m]
            row = {"scheme": name, "company_code": co,
                   **{f"w_{SHORT[c]}": round(float(W[j, i]), 4) for i, c in enumerate(COMPONENTS)},
                   "score": float(np.nanmean(S[m, j])),
                   "score_change": float(np.nanmean(S[m, j]) - np.nanmean(base_s[m])),
                   **{f"grade_{x}": int((g == x).sum()) for x in ["A", "B", "C", "D", "E"]},
                   "graded": int((g != "not graded").sum()),
                   "overflows_changing_grade": int(changed.sum()),
                   "moved_down": int((changed & (_rank(G[m, j]) > _rank(base_g[m]))).sum()),
                   "moved_up": int((changed & (_rank(G[m, j]) < _rank(base_g[m]))).sum()),
                   "d_or_e": len(low), "d_or_e_also_in_baseline": len(low & low0),
                   "d_or_e_new": ", ".join(sorted(low - low0)), "d_or_e_dropped": ", ".join(sorted(low0 - low)),
                   "spearman_vs_equal": _spearman(S[m, j], base_s[m])}
            if co != "ALL":
                row["company_grade"] = grade(row["score"], 5, cfg)
            rows.append(row)
    sch = pd.DataFrame(rows)

    # ---------------------------------------------------------------- random weights
    rng = np.random.default_rng(seed)
    R = rng.dirichlet(np.full(len(COMPONENTS), alpha), size=draws)
    SR = overall_scores(ov, R)
    GR = grades_for(SR, n_scored, cfg)

    comp_scores = pd.DataFrame({co: np.nanmean(SR[comp == co], axis=0) for co in companies})
    crow = []
    for co in companies:
        s = comp_scores[co]
        crow.append({"company_code": co, "draws": draws, "score_equal": float(np.nanmean(base_s[comp == co])),
                     "score_p05": s.quantile(0.05), "score_p50": s.median(), "score_p95": s.quantile(0.95),
                     "score_min": s.min(), "score_max": s.max(),
                     "share_draws_grade_A": float((s >= 90).mean()),
                     "share_draws_ranked_first": float((comp_scores.idxmax(axis=1) == co).mean()),
                     "d_or_e_p05": float(np.quantile((np.isin(GR[comp == co], LOW_GRADES)).sum(axis=0), 0.05)),
                     "d_or_e_p95": float(np.quantile((np.isin(GR[comp == co], LOW_GRADES)).sum(axis=0), 0.95)),
                     "same_grade_as_equal_mean_share": _share_same(GR[comp == co], base_g[comp == co], graded[comp == co])})
    rnd_company = pd.DataFrame(crow)

    low_share = np.isin(GR, LOW_GRADES).mean(axis=1)
    same_share = (GR == base_g[:, None]).mean(axis=1)
    rk = np.vectorize(_rank1)(GR)
    stab = ov[["company_code", "overflow_id"] + (["site_name_ea"] if "site_name_ea" in ov else [])].copy()
    stab["components_scored"] = n_scored
    stab["overall_equal"] = base_s
    stab["grade_equal"] = base_g
    with np.errstate(all="ignore"):
        stab["overall_p05"] = np.nanquantile(SR, 0.05, axis=1)
        stab["overall_p95"] = np.nanquantile(SR, 0.95, axis=1)
    stab["best_grade"] = [_unrank(x) for x in rk.min(axis=1)]
    stab["worst_grade"] = [_unrank(x) for x in rk.max(axis=1)]
    stab["share_same_grade"] = same_share
    stab["share_d_or_e"] = low_share
    for i, c in enumerate(COMPONENTS):
        stab[c] = ov[c]
    stab = stab.sort_values(["share_d_or_e", "overall_equal"], ascending=[False, True])

    # headline counts
    g = graded
    summ = []
    for co in companies + ["ALL"]:
        m = (np.ones(len(ov), bool) if co == "ALL" else comp == co) & g
        summ.append({"company_code": co, "graded": int(m.sum()),
                     "same_grade_in_90pct_of_draws": int((same_share[m] >= 0.9).sum()),
                     "same_grade_in_every_draw": int((same_share[m] == 1).sum()),
                     "d_or_e_under_equal": int(np.isin(base_g[m], LOW_GRADES).sum()),
                     "d_or_e_in_every_draw": int((low_share[m] == 1).sum()),
                     "d_or_e_in_half_of_draws": int((low_share[m] >= 0.5).sum()),
                     "d_or_e_in_any_draw": int((low_share[m] > 0).sum()),
                     "worst_grade_d_or_e_but_equal_c_or_better": int(
                         ((low_share[m] > 0) & ~np.isin(base_g[m], LOW_GRADES)).sum())})
    return {"sens_schemes": sch, "sens_random_company": rnd_company,
            "sens_random_summary": pd.DataFrame(summ), "sens_overflow_stability": stab}


def _share_same(gr: np.ndarray, g0: np.ndarray, graded: np.ndarray) -> float:
    same = (gr == g0[:, None])[graded]
    return float(same.mean()) if same.size else np.nan


_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "not graded": -1}
_INV = {v: k for k, v in _ORDER.items()}


def _rank1(g) -> int:
    return _ORDER.get(g, -1)


def _rank(a: np.ndarray) -> np.ndarray:
    return np.array([_rank1(x) for x in a])


def _unrank(r) -> str:
    return _INV.get(int(r), "not graded")
