"""Rating drift over a forecast horizon (notes/MODEL_IDEAS.md item 2).

Two halves:

* the fit, an offline tool: ``python -m dgpt.ratingdrift`` rebuilds a dated
  ratings archive from the git history of ``data/current_ratings.json`` (the
  pipeline commits it every refresh, so every monthly PDGA update since July
  2026 is in there, for the whole pool — ~15k MPO players, not just the
  standings table), and fits an Ornstein-Uhlenbeck / AR(1) form

      r(t+h) - mu = phi_h * (r(t) - mu) + e,   phi_h = exp(-k h)

  per division, at every available lag, with a rating-dependent spread
  sigma(r) fitted on the longest lag;

* the sampler, used by ``project.py`` when ``season2027.RATING_DRIFT`` is set:
  per simulated season, one rating path per player through the event dates.

Nothing here runs in the refresh unless that flag is switched on.
"""
from __future__ import annotations

import json
import math
import subprocess
from datetime import date

import numpy as np

from . import config

RATINGS_PATH = "data/current_ratings.json"
# below these the pool is mostly amateurs nobody in a DGPT table resembles
FIT_FLOOR = {"MPO": 900.0, "FPO": 800.0}


# ---------------------------------------------------------------- the fit

def load_states(repo=None) -> list[dict]:
    """[{date, ratings: {div: {pdga: rating}}}] — one entry per PDGA update.

    A new state starts at the first committed version in which >1000 MPO
    ratings changed at once (the monthly publish). Players first seen later in
    the same month join that state; nobody's rating is overwritten within it.
    """
    repo = str(repo or config.REPO_ROOT)
    log = subprocess.run(["git", "-C", repo, "log", "--reverse", "--format=%H %aI", "--", RATINGS_PATH],
                         capture_output=True, text=True, check=True).stdout.split("\n")
    versions = []
    for line in log:
        if not line.strip():
            continue
        h, when = line.split()
        blob = subprocess.run(["git", "-C", repo, "show", f"{h}:{RATINGS_PATH}"],
                              capture_output=True, text=True).stdout
        try:
            versions.append((when[:10], json.loads(blob)))
        except ValueError:
            continue
    states: list[dict] = []
    prev = None
    for d, v in versions:
        m = v.get("MPO", {})
        changed = sum(1 for k in m if prev is not None and k in prev and prev[k] != m[k])
        if prev is None or changed > 1000:
            states.append({"date": d, "ratings": {"MPO": {}, "FPO": {}}})
        for div in ("MPO", "FPO"):
            for k, r in v.get(div, {}).items():
                if r is not None:
                    states[-1]["ratings"][div].setdefault(k, float(r))
        prev = m
    return states


def _pairs(states, div, h, *, ids=None, active=False):
    xs, ys, ts = [], [], []
    for i in range(len(states) - h):
        a, b = states[i]["ratings"][div], states[i + h]["ratings"][div]
        dt = (date.fromisoformat(states[i + h]["date"]) - date.fromisoformat(states[i]["date"])).days / 365.25
        for k in a.keys() & b.keys():
            if a[k] < FIT_FLOOR[div] or (ids is not None and k not in ids):
                continue
            if active and all(states[j]["ratings"][div].get(k) == a[k] for j in range(i + 1, i + h + 1)):
                continue
            xs.append(a[k]); ys.append(b[k]); ts.append(dt)
    return np.array(xs), np.array(ys), np.array(ts)


def _v(k: float, t):
    """OU variance factor: Var = sigma^2 * v(k, t); t for k == 0."""
    t = np.asarray(t, dtype=float)
    return t if k <= 1e-9 else (1 - np.exp(-2 * k * t)) / (2 * k)


def fit_ou(states, div: str, h: int | None = None, *, ids=None, active=False,
           center: float | None = None, force_k: float | None = None) -> dict:
    """OU fit at lag h (default: the longest). k < 0 is floored at 0 (no
    reversion; mu is then undefined and reported as None)."""
    h = h or len(states) - 1
    x, y, t = _pairs(states, div, h, ids=ids, active=active)
    X = np.column_stack([np.ones_like(x), x])
    (c0, phi), *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - (c0 + phi * x)
    T = float(t.mean())
    k = -math.log(phi) / T if 0 < phi < 1 else 0.0
    if force_k is not None:   # e.g. 0 where no reversion is identified (FPO)
        k = force_k
    mu = float(c0 / (1 - phi)) if phi < 1 and k > 0 else None
    center = center if center is not None else float(np.median(x))
    # Glejser: E|res| = sqrt(2/pi) * sd(r), linear in rating, then per sqrt(yr)
    Z = np.column_stack([np.ones_like(x), x - center])
    (sa, sb), *_ = np.linalg.lstsq(Z, np.abs(res) * math.sqrt(math.pi / 2), rcond=None)
    scale = 1 / math.sqrt(float(_v(k, T)))
    lo_r, hi_r = np.quantile(x, [0.01, 0.99])
    ends = sorted([(sa + sb * (lo_r - center)) * scale, (sa + sb * (hi_r - center)) * scale])
    return {"k": round(k, 4), "mu": round(mu, 1) if mu is not None else None,
            "sigma_a": round(float(sa * scale), 3), "sigma_b": round(float(sb * scale), 5),
            "center": round(center, 0), "sigma_lo": round(float(max(ends[0], 0.5)), 3),
            "sigma_hi": round(float(ends[1]), 3), "lag_years": round(T, 3), "n": int(len(x)),
            "phi": float(phi), "resid_sd": float(res.std())}


# -------------------------------------------------------------- the sampler

def sigma_of(params: dict, r):
    return np.clip(params["sigma_a"] + params["sigma_b"] * (r - params["center"]),
                   params["sigma_lo"], params["sigma_hi"])


def sample_paths(r0: np.ndarray, years: list[float], params: dict, c: int,
                 rng: np.random.Generator) -> list[np.ndarray]:
    """Ratings at each time in `years` (ascending, measured from the ratings'
    as-of date), for `c` sims: a list of (c, n) arrays, one per time.

    Exact OU transition between consecutive times, with sigma evaluated at the
    rating the step starts from (so the spread a player draws tracks where
    they have drifted to). One path per sim: a player who drifts down by June
    is still down in July.
    """
    k, mu = params["k"], params["mu"]
    cur = np.broadcast_to(np.asarray(r0, dtype=float), (c, len(r0))).copy()
    out, t_prev = [], 0.0
    for t in years:
        dt = max(t - t_prev, 0.0)
        if dt > 0:
            mean = cur if k <= 0 or mu is None else mu + (cur - mu) * math.exp(-k * dt)
            cur = mean + sigma_of(params, cur) * math.sqrt(float(_v(k, dt))) * rng.standard_normal(cur.shape)
        out.append(cur.copy())
        t_prev = max(t, t_prev)
    return out


# --------------------------------------------------------------------- cli

def main() -> None:
    import csv
    states = load_states()
    print("rating states (one per PDGA update):", ", ".join(s["date"] for s in states))
    for div in ("MPO", "FPO"):
        from . import snapshot   # the 2026 fit's table: that season's history
        hist = snapshot.history_path(div, 2026, config.REPO_ROOT / "predictions")
        with open(hist, newline="", encoding="utf-8") as f:
            table_ids = {r["pdga_number"] for r in csv.DictReader(f)}
        print(f"\n===== {div} (ratings >= {FIT_FLOOR[div]:.0f}) =====")
        for label, kw in (("whole pool", {}), ("whole pool, active only", {"active": True}),
                          ("2026 standings table", {"ids": table_ids})):
            print(f"  {label}:")
            for h in range(1, len(states)):
                f_ = fit_ou(states, div, h, **kw)
                mu = f"{f_['mu']:.1f}" if f_["mu"] is not None else "  n/a"
                print(f"    lag {h} ({f_['lag_years']*12:4.1f} mo) n={f_['n']:<6} phi {f_['phi']:.4f} "
                      f"k {f_['k']:.3f}/yr mu {mu}  resid sd {f_['resid_sd']:.2f}  "
                      f"sigma(r) {f_['sigma_a']:.2f}{f_['sigma_b']*100:+.2f}/100pts "
                      f"clip [{f_['sigma_lo']:.2f},{f_['sigma_hi']:.2f}] per sqrt(yr)")


if __name__ == "__main__":
    main()
