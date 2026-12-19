"""calibrate's rating-dependent SD study (MODEL_IDEAS item 1)."""
import math

import numpy as np

from dgpt import calibrate


def _synthetic_rounds(seed=3, n_events=6, n_players=120, b=-0.015):
    rng = np.random.default_rng(seed)
    ratings = rng.uniform(960, 1060, n_players)
    out = []
    for t in range(n_events):
        for rnd in (1, 2, 3):
            sd = np.clip(3.8 + b * (ratings - 1020), 2.5, 6.0)
            score = 60 - (ratings - 1000) / 6.0 + rng.normal(0, 1, n_players) * sd
            rows = [(i + 1, float(r), float(s), False) for i, (r, s) in enumerate(zip(ratings, score))]
            out.append({"tid": 1000 + t, "div": "MPO", "round": rnd, "cls": "elite", "rows": rows})
    return out


def test_default_residual_sample_matches_fit():
    rr = _synthetic_rounds()
    obs = calibrate.residual_obs(rr)
    legacy = [{"pairs": [(x[1], x[2]) for x in r["rows"]]} for r in rr]
    f = calibrate.fit(legacy)
    assert math.isclose(obs["slope"], f["slope"], rel_tol=1e-9)
    sd = math.sqrt((obs["resid"] ** 2).sum() / (len(obs["resid"]) - 1))
    assert math.isclose(sd, f["round_sd"], rel_tol=1e-9)


def test_linear_sd_fit_recovers_slope():
    obs = calibrate.residual_obs(_synthetic_rounds(n_events=20))
    a, b = calibrate.sd_linear_fit(obs["rating"], obs["resid"], 1020.0)
    assert abs(a - 3.8) < 0.15
    assert -0.022 < b < -0.008


def test_withdrawn_rows_excluded_by_default_and_restorable():
    rr = _synthetic_rounds()
    p, rt, sc, _ = rr[0]["rows"][0]
    rr[0]["rows"][0] = (p, rt, sc, True)
    n_default = len(calibrate.residual_obs(rr)["resid"])
    n_with = len(calibrate.residual_obs(rr, include_wd_rounds=True)["resid"])
    assert n_with == n_default + 1


def test_loeo_cv_prefers_linear_on_heteroskedastic_data():
    obs = calibrate.residual_obs(_synthetic_rounds(n_events=8, b=-0.025))
    cv = calibrate.loeo_cv(obs, "MPO")
    assert cv["gain_linear"] > 0
    assert set(cv["pit"]) == {"const", "linear", "step"}
