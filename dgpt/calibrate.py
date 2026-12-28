"""Recalibrate the score model against actual 2026 rounds.

The simulation's two physics constants are inherited from the 2021 model:
RATING_PTS_PER_STROKE = 6 (how many rating points equal one stroke per round)
and ROUND_SD = 6.82 (per-round noise). This fits both from every completed
2026 round in the local cache and checks the event model's calibration:

    python -m dgpt.calibrate

Within each (event, division, round) we regress score-vs-field-mean on
rating-vs-field-mean: the slope gives strokes per rating point, the residual
spread the true round SD. The PIT check asks whether actual event totals land
uniformly within each player's predicted distribution (too peaked a
histogram = our SD is too wide; U-shaped = too narrow).
"""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from pathlib import Path

from . import config, live_api, schedule, simulate

LIVE_CACHE = config.CACHE_DIR / "live"


def _round_files():
    for p in sorted(LIVE_CACHE.glob("round_*.json")):
        m = re.match(r"round_(\d+)_(MPO|FPO)_(\d+)\.json", p.name)
        if m:
            yield int(m.group(1)), m.group(2), int(m.group(3)), p


def collect_rounds() -> list[dict]:
    """One record per (event, division, round): paired (rating, score) lists."""
    sched = {r["tournament_id"]: r for r in schedule.load()}
    out = []
    for tid, div, rnum, path in _round_files():
        row = sched.get(tid)
        if not row or not row["completed"] or row["cls"] == "doubles":
            continue
        # through live_api._body: a pooled event (Pro Worlds) answers with a
        # list of per-pool sheets, which the old `.get("data").get` crashed on
        scores = live_api._body(json.loads(path.read_text(encoding="utf-8"))).get("scores") or []
        pairs = [
            (float(s["Rating"]), float(s["RoundScore"]))
            for s in scores
            if s.get("HasRoundScore") and s.get("Rating") and s.get("RoundScore")
            and not live_api._wd_total(s.get("GrandTotal"))
        ]
        if len(pairs) >= 20:
            out.append({"tid": tid, "div": div, "round": rnum, "cls": row["cls"], "pairs": pairs})
    return out


def fit(rounds: list[dict]) -> dict:
    """Pooled within-round regression: dscore = b * drating + eps."""
    sxy = sxx = 0.0
    resid: list[float] = []
    n_obs = 0
    for r in rounds:
        ratings = [x[0] for x in r["pairs"]]
        scores = [x[1] for x in r["pairs"]]
        mr, ms = sum(ratings) / len(ratings), sum(scores) / len(scores)
        for rat, sc in r["pairs"]:
            sxy += (rat - mr) * (sc - ms)
            sxx += (rat - mr) ** 2
        n_obs += len(r["pairs"])
    b = sxy / sxx
    for r in rounds:
        ratings = [x[0] for x in r["pairs"]]
        scores = [x[1] for x in r["pairs"]]
        mr, ms = sum(ratings) / len(ratings), sum(scores) / len(scores)
        resid += [(sc - ms) - b * (rat - mr) for rat, sc in r["pairs"]]
    sd = math.sqrt(sum(x * x for x in resid) / (len(resid) - 1))
    return {"slope": b, "rating_pts_per_stroke": -1.0 / b, "round_sd": sd, "n_rounds": len(rounds), "n_obs": n_obs}


def pit(rounds: list[dict], rpps: float, sd: float) -> list[float]:
    """Percentile of each actual round score within its predicted normal."""
    out = []
    for r in rounds:
        ratings = [x[0] for x in r["pairs"]]
        scores = [x[1] for x in r["pairs"]]
        mr, ms = sum(ratings) / len(ratings), sum(scores) / len(scores)
        for rat, sc in r["pairs"]:
            mu = ms - (rat - mr) / rpps
            z = (sc - mu) / sd
            out.append(0.5 * (1 + math.erf(z / math.sqrt(2))))
    return out


def pit_table(values: list[float], bins: int = 10) -> list[tuple[str, float]]:
    counts = [0] * bins
    for v in values:
        counts[min(bins - 1, int(v * bins))] += 1
    return [(f"{i/bins:.0%}-{(i+1)/bins:.0%}", c / len(values)) for i, c in enumerate(counts)]


def residuals_by_rating(rounds: list[dict], nbuckets: int = 6) -> list[dict]:
    """Round-score residual SD in equal-count rating buckets, for one division.

    Uses the division's own within-round slope to strip the rating-expected mean
    (and the field mean, which absorbs course/conditions), then reports the SD of
    what's left within each rating band. If the offseason hunch holds — better
    players are more consistent — SD should fall as the bucket rating rises.
    Equal-count buckets keep every SD estimate on the same footing.
    """
    b = fit(rounds)["slope"]
    obs: list[tuple[float, float]] = []  # (rating, residual)
    for r in rounds:
        ratings = [x[0] for x in r["pairs"]]
        scores = [x[1] for x in r["pairs"]]
        mr, ms = sum(ratings) / len(ratings), sum(scores) / len(scores)
        obs += [(rat, (sc - ms) - b * (rat - mr)) for rat, sc in r["pairs"]]
    obs.sort(key=lambda t: t[0])
    n = len(obs)
    out = []
    for i in range(nbuckets):
        lo, hi = i * n // nbuckets, (i + 1) * n // nbuckets
        chunk = obs[lo:hi]
        if len(chunk) < 2:
            continue
        res = [t[1] for t in chunk]
        m = sum(res) / len(res)
        sd = math.sqrt(sum((x - m) ** 2 for x in res) / (len(res) - 1))
        out.append({
            "lo_rating": chunk[0][0], "hi_rating": chunk[-1][0],
            "n": len(chunk), "sd": sd,
        })
    return out


def print_variance_by_rating(rounds: list[dict]) -> None:
    """Text histogram of round-score SD by rating bucket, per division."""
    print("\nROUND-SCORE SD BY RATING BUCKET "
          "(equal-count buckets; hunch: SD falls as rating rises)")
    for div in ("MPO", "FPO"):
        sub = [r for r in rounds if r["div"] == div]
        if not sub:
            continue
        buckets = residuals_by_rating(sub)
        overall = fit(sub)["round_sd"]
        print(f"\n  {div}  (pooled SD {overall:.2f}, {sum(len(r['pairs']) for r in sub)} player-rounds)")
        hi = max((bk["sd"] for bk in buckets), default=1.0)
        for bk in buckets:
            bar = "█" * round(bk["sd"] / hi * 40)
            print(f"    {bk['lo_rating']:>4.0f}-{bk['hi_rating']:<4.0f}  "
                  f"n={bk['n']:>4}  sd={bk['sd']:5.2f}  {bar}")


# ---------------------------------------------------------------------------
# Rating-dependent SD (notes/MODEL_IDEAS.md item 1). numpy from here down; the
# functions above stay stdlib so the default `python -m dgpt.calibrate` is
# unchanged.
# ---------------------------------------------------------------------------

# Fixed reporting tiers for the per-tier PIT: round numbers near the division's
# terciles of player-rounds, fixed so tables are comparable across runs.
PIT_TIERS = {"MPO": (1010.0, 1030.0), "FPO": (930.0, 960.0)}


def collect_round_rows() -> list[dict]:
    """Like collect_rounds, but every entered row, with its player and WD flag.

    Rows: (pdga, rating, score or None, wd). `score` is None when the sheet
    carries no round score (a withdrawal's unplayed rounds). collect_rounds
    drops a withdrawn player's *completed* rounds as well as the missing ones;
    keeping them here is what lets the WD-truncation confound be measured.
    """
    sched = {r["tournament_id"]: r for r in schedule.load()}
    out = []
    for tid, div, rnum, path in _round_files():
        row = sched.get(tid)
        if not row or not row["completed"] or row["cls"] == "doubles":
            continue
        scores = live_api._body(json.loads(path.read_text(encoding="utf-8"))).get("scores") or []
        rows = []
        for s in scores:
            if not s.get("Rating"):
                continue
            has = bool(s.get("HasRoundScore") and s.get("RoundScore"))
            sc = float(s["RoundScore"]) if has else None
            if sc is not None and live_api._wd_total(sc):
                sc = None
            rows.append((int(s.get("PDGANum") or 0), float(s["Rating"]), sc,
                         live_api._wd_total(s.get("GrandTotal"))))
        out.append({"tid": tid, "div": div, "round": rnum, "cls": row["cls"], "rows": rows})
    return out


def residual_obs(round_rows: list[dict], slope: float | None = None, *,
                 include_wd_rounds: bool = False):
    """Within-round residuals as numpy arrays (tid, round, pdga, rating, resid).

    With include_wd_rounds False this is exactly the sample collect_rounds +
    fit use (scored rows of non-withdrawn players, rounds with >= 20 of them).
    `slope` defaults to the pooled within-round fit on that sample.
    """
    import numpy as np
    keep = []
    for r in round_rows:
        pairs = [(p, rt, sc) for p, rt, sc, wd in r["rows"]
                 if sc is not None and (include_wd_rounds or not wd)]
        clean = [x for x in r["rows"] if x[2] is not None and not x[3]]
        if len(clean) >= 20:
            keep.append((r, pairs))
    if slope is None:
        sxy = sxx = 0.0
        for r, pairs in keep:
            rt = np.array([x[1] for x in pairs]); sc = np.array([x[2] for x in pairs])
            sxy += float(((rt - rt.mean()) * (sc - sc.mean())).sum())
            sxx += float(((rt - rt.mean()) ** 2).sum())
        slope = sxy / sxx
    cols: dict[str, list] = {k: [] for k in ("tid", "round", "pdga", "rating", "resid")}
    for r, pairs in keep:
        rt = np.array([x[1] for x in pairs]); sc = np.array([x[2] for x in pairs])
        res = (sc - sc.mean()) - slope * (rt - rt.mean())
        cols["tid"] += [r["tid"]] * len(pairs)
        cols["round"] += [r["round"]] * len(pairs)
        cols["pdga"] += [x[0] for x in pairs]
        cols["rating"] += list(rt)
        cols["resid"] += list(res)
    out = {k: np.array(v) for k, v in cols.items()}
    out["slope"] = slope
    return out


def event_obs(obs: dict):
    """Per (event, player) event-level residuals: sum over rounds / sqrt(R).

    The simulation draws an event's total in one shot with SD ROUND_SD*sqrt(R),
    so its ROUND_SD is this quantity's SD (4.2 on this data; the forecast uses
    4.5, see simulate.ROUND_SD), not the round residual's (3.65): within-event form correlation is the difference. Only players with
    every round of the event scored are kept, so R is the event's own count.
    """
    import numpy as np
    from collections import defaultdict as dd
    n_rounds = dd(set)
    for t, rd in zip(obs["tid"], obs["round"]):
        n_rounds[int(t)].add(int(rd))
    acc = dd(list)
    rating = {}
    for t, p, rt, e in zip(obs["tid"], obs["pdga"], obs["rating"], obs["resid"]):
        acc[(int(t), int(p))].append(float(e))
        rating[(int(t), int(p))] = float(rt)
    tid, rt, z, R = [], [], [], []
    for (t, p), es in acc.items():
        if len(es) == len(n_rounds[t]) and p:
            tid.append(t); rt.append(rating[(t, p)])
            z.append(sum(es) / math.sqrt(len(es))); R.append(len(es))
    return {"tid": np.array(tid), "rating": np.array(rt), "z": np.array(z), "R": np.array(R)}


def sd_linear_fit(rating, e, center: float):
    """Glejser fit: E|e| = sqrt(2/pi) * sd(r), sd(r) = a + b*(r - center).

    OLS of |e| on rating is unbiased for a linear SD under normality and
    needs no optimiser. Returns (a, b) with b in strokes per rating point.
    """
    import numpy as np
    k = math.sqrt(math.pi / 2)
    x = rating - center
    X = np.column_stack([np.ones_like(x), x])
    coef, *_ = np.linalg.lstsq(X, np.abs(e) * k, rcond=None)
    return float(coef[0]), float(coef[1])


def sd_step_fit(rating, e, grid=None):
    """Two-tier step: sd_hi below threshold t, sd_lo at/above it, t by MLE."""
    import numpy as np
    if grid is None:
        grid = np.unique(np.quantile(rating, np.linspace(0.1, 0.9, 33)).round())
    best = None
    for t in grid:
        lo, hi = e[rating < t], e[rating >= t]
        if len(lo) < 50 or len(hi) < 50:
            continue
        s1, s2 = math.sqrt(float((lo ** 2).mean())), math.sqrt(float((hi ** 2).mean()))
        ll = -len(lo) * math.log(s1) - len(hi) * math.log(s2)
        if best is None or ll > best[0]:
            best = (ll, float(t), s1, s2)
    _, t, s_below, s_above = best
    return t, s_below, s_above


def sd_eval(model: dict, rating):
    """SD per observation for a fitted model dict (const / linear / step)."""
    import numpy as np
    if model["kind"] == "const":
        return np.full(len(rating), model["sd"])
    if model["kind"] == "linear":
        sd = model["a"] + model["b"] * (np.asarray(rating, dtype=float) - model["center"])
        return np.clip(sd, model["floor"], model["ceil"])
    return np.where(np.asarray(rating) < model["t"], model["below"], model["above"])


def fit_sd_models(rating, e, center: float) -> dict[str, dict]:
    """Const, clipped-linear and step SD models on one sample."""
    import numpy as np
    const = {"kind": "const", "sd": math.sqrt(float((e ** 2).mean()))}
    a, b = sd_linear_fit(rating, e, center)
    lo_r, hi_r = np.quantile(rating, [0.01, 0.99])
    ends = [a + b * (lo_r - center), a + b * (hi_r - center)]
    linear = {"kind": "linear", "a": a, "b": b, "center": center,
              "floor": min(ends), "ceil": max(ends)}
    t, below, above = sd_step_fit(rating, e)
    step = {"kind": "step", "t": t, "below": below, "above": above}
    return {"const": const, "linear": linear, "step": step}


def gauss_ll(e, sd):
    import numpy as np
    return -np.log(sd) - 0.5 * (e / sd) ** 2 - 0.5 * math.log(2 * math.pi)


def norm_cdf(z):
    import numpy as np
    from math import erf
    return 0.5 * (1 + np.vectorize(erf)(np.asarray(z) / math.sqrt(2)))


def pit_by_tier(rating, e, sd, tiers: tuple[float, float], bins: int = 10) -> dict:
    """Decile PIT table per rating tier (below t1 / t1..t2 / t2 and up).

    The single-SD model's signature, if SD really falls with rating, is a
    peaked PIT for the top tier (totals land too near the median: SD too
    wide) and fat ends for the bottom tier (SD too narrow).
    """
    import numpy as np
    u = norm_cdf(e / sd)
    t1, t2 = tiers
    masks = {f"<{t1:.0f}": rating < t1, f"{t1:.0f}-{t2:.0f}": (rating >= t1) & (rating < t2),
             f">={t2:.0f}": rating >= t2}
    out = {}
    for name, m in masks.items():
        uu = u[m]
        if len(uu) == 0:
            continue
        counts = np.bincount(np.minimum((uu * bins).astype(int), bins - 1), minlength=bins) / len(uu)
        out[name] = {"n": int(m.sum()), "deciles": counts,
                     # outer two deciles: 20% if calibrated, less if SD too wide
                     "tails": float(counts[0] + counts[-1]),
                     "l1": float(np.abs(counts - 1 / bins).sum())}
    return out


DIV_CENTER = {"MPO": 1020.0, "FPO": 945.0}


def loeo_cv(obs: dict, div: str, level: str = "round") -> dict:
    """Leave-one-event-out cross-validation of the SD models.

    For each event: refit the rating slope and every SD model on the other
    events, then score the held-out event's residuals (held-out log-likelihood
    per observation, and PIT). level='event' scores event-level residuals.
    """
    import numpy as np
    tids = sorted(set(int(t) for t in obs["tid"]))
    held = {k: [] for k in ("const", "linear", "step")}
    per_event = {k: [] for k in ("linear", "step")}
    pit_e, pit_r = [], []
    pit_sd = {k: [] for k in ("const", "linear", "step")}
    for t in tids:
        tr = obs["tid"] != t
        # refit the slope on training rounds only, then residualise everything
        sub = {k: (v[tr] if isinstance(v, np.ndarray) else v) for k, v in obs.items()}
        b = _slope_from_obs(sub)
        e_all = obs["resid"] + (obs["slope"] - b) * (obs["rating"] - _round_mean(obs))
        cur = dict(obs, resid=e_all)
        if level == "event":
            ev = event_obs(cur)
            rt, e, et = ev["rating"], ev["z"], ev["tid"]
        else:
            rt, e, et = obs["rating"], e_all, obs["tid"]
        trm, tem = et != t, et == t
        if tem.sum() == 0:
            continue
        models = fit_sd_models(rt[trm], e[trm], DIV_CENTER[div])
        base = gauss_ll(e[tem], sd_eval(models["const"], rt[tem]))
        for k, m in models.items():
            ll = gauss_ll(e[tem], sd_eval(m, rt[tem]))
            held[k].append(ll)
            if k != "const":
                per_event[k].append(float((ll - base).sum()))
            pit_sd[k].append(sd_eval(m, rt[tem]))
        pit_e.append(e[tem]); pit_r.append(rt[tem])
    n = sum(len(x) for x in held["const"])
    res = {"n": n, "events": len(tids)}
    for k in held:
        res[f"ll_{k}"] = float(np.concatenate(held[k]).sum() / n)
    for k, v in per_event.items():
        v = np.array(v)
        res[f"gain_{k}"] = float(v.sum() / n)
        # paired-by-event standard error of the total gain, per obs
        res[f"gain_{k}_se"] = float(v.std(ddof=1) * math.sqrt(len(v)) / n)
        res[f"wins_{k}"] = int((v > 0).sum())
    e_cat, r_cat = np.concatenate(pit_e), np.concatenate(pit_r)
    res["pit"] = {k: pit_by_tier(r_cat, e_cat, np.concatenate(v), PIT_TIERS[div])
                  for k, v in pit_sd.items()}
    return res


def _round_mean(obs):
    """Per-observation mean rating of its (event, round) sample."""
    import numpy as np
    key = obs["tid"] * 100 + obs["round"]
    uniq, inv = np.unique(key, return_inverse=True)
    sums = np.bincount(inv, weights=obs["rating"])
    cnt = np.bincount(inv)
    return (sums / cnt)[inv]


def _slope_from_obs(obs) -> float:
    """Pooled within-round slope recomputed from residualised observations:
    the residual already removes slope b0, so b = b0 + cov(e, r~)/var(r~)."""
    rc = obs["rating"] - _round_mean(obs)
    return float(obs["slope"] + (obs["resid"] * rc).sum() / (rc * rc).sum())


def bootstrap_slope(rating, e, center: float, n_boot: int = 400, groups=None, seed: int = 7):
    """Cluster bootstrap (resampling players) of the linear-SD slope."""
    import numpy as np
    rng = np.random.default_rng(seed)
    if groups is None:
        groups = np.arange(len(e))
    uniq, inv = np.unique(groups, return_inverse=True)
    idx_by = [np.flatnonzero(inv == g) for g in range(len(uniq))]
    bs = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(uniq), len(uniq))
        ix = np.concatenate([idx_by[g] for g in pick])
        bs.append(sd_linear_fit(rating[ix], e[ix], center)[1])
    return float(np.std(bs, ddof=1)), np.quantile(bs, [0.025, 0.975])


def wd_by_rating(round_rows: list[dict], div: str, nbuckets: int = 6) -> list[dict]:
    """Withdrawal rate per rating bucket: share of (event, player) entries that
    end with the 999 sentinel, and how the WD'd players' completed rounds sat."""
    import numpy as np
    entries: dict[tuple[int, int], dict] = {}
    for r in round_rows:
        if r["div"] != div:
            continue
        for p, rt, sc, wd in r["rows"]:
            k = (r["tid"], p)
            d = entries.setdefault(k, {"rating": rt, "wd": wd, "played": 0, "missed": 0})
            d["wd"] = d["wd"] or wd
            d["played" if sc is not None else "missed"] += 1
    rows = sorted(entries.values(), key=lambda d: d["rating"])
    n = len(rows)
    out = []
    for i in range(nbuckets):
        chunk = rows[i * n // nbuckets:(i + 1) * n // nbuckets]
        wds = [d for d in chunk if d["wd"]]
        out.append({"lo": chunk[0]["rating"], "hi": chunk[-1]["rating"], "n": len(chunk),
                    "wd_rate": len(wds) / len(chunk),
                    "missed_rounds": sum(d["missed"] for d in wds),
                    "played_rounds": sum(d["played"] for d in chunk)})
    return out


def bucket_sd(rating, e, nbuckets: int = 6):
    import numpy as np
    order = np.argsort(rating, kind="stable")
    n = len(order)
    out = []
    for i in range(nbuckets):
        ix = order[i * n // nbuckets:(i + 1) * n // nbuckets]
        out.append((float(rating[ix].min()), float(rating[ix].max()), len(ix),
                    float(np.sqrt((e[ix] ** 2).mean()))))
    return out


def print_sd_study(round_rows: list[dict]) -> None:
    """Everything MODEL_IDEAS item 1 asks for, per division."""
    import numpy as np
    for div in ("MPO", "FPO"):
        rr = [r for r in round_rows if r["div"] == div]
        if not rr:
            continue
        obs = residual_obs(rr)
        rt, e = obs["rating"], obs["resid"]
        c = DIV_CENTER[div]
        print(f"\n===== {div}: {len(e)} player-rounds, {len(set(obs['tid'].tolist()))} events, "
              f"rating slope {obs['slope']:.4f} (rpps {-1/obs['slope']:.2f}) =====")
        print("  round-level residual SD by rating bucket (equal count):")
        for lo, hi, n, sd in bucket_sd(rt, e):
            print(f"    {lo:>4.0f}-{hi:<4.0f} n={n:<5} sd {sd:.2f}")
        ev = event_obs(obs)
        print(f"  event-level SD (sum of round residuals / sqrt(R)), {len(ev['z'])} player-events:")
        for lo, hi, n, sd in bucket_sd(ev["rating"], ev["z"]):
            print(f"    {lo:>4.0f}-{hi:<4.0f} n={n:<5} sd {sd:.2f}")
        for lvl, (r_, e_, g_) in (("round", (rt, e, obs["pdga"])),
                                  ("event", (ev["rating"], ev["z"], None))):
            m = fit_sd_models(r_, e_, c)
            lin, st = m["linear"], m["step"]
            p5, p95 = np.quantile(r_, [0.05, 0.95])
            span = lin["b"] * (p5 - p95)
            se, ci = bootstrap_slope(r_, e_, c, groups=g_ if g_ is not None else None)
            print(f"  {lvl}-level fits: const sd {m['const']['sd']:.3f}")
            print(f"    linear: sd = {lin['a']:.3f} {lin['b']*100:+.3f}/100pts*(r-{c:.0f}), "
                  f"clip [{lin['floor']:.2f}, {lin['ceil']:.2f}]; slope SE {se*100:.3f}/100pts "
                  f"(95% CI {ci[0]*100:+.3f}..{ci[1]*100:+.3f}); "
                  f"span p5->p95 ({p5:.0f}->{p95:.0f}) = {span:.2f} strokes")
            print(f"    step:   sd {st['below']:.3f} below {st['t']:.0f}, {st['above']:.3f} at/above")
            # in-sample BP-style: log(e^2) on rating
            X = np.column_stack([np.ones_like(r_), r_ - c])
            coef, *_ = np.linalg.lstsq(X, np.log(e_ ** 2 + 1e-9), rcond=None)
            print(f"    log(e^2) on rating slope {coef[1]*100:+.3f}/100pts "
                  f"(=> sd ratio per 100pts {math.exp(coef[1]*50):.3f})")
        for lvl in ("round", "event"):
            cv = loeo_cv(obs, div, level=lvl)
            print(f"  leave-one-event-out CV ({lvl} level, {cv['events']} folds, {cv['n']} obs):")
            print(f"    held-out loglik/obs: const {cv['ll_const']:.5f}  linear {cv['ll_linear']:.5f}  "
                  f"step {cv['ll_step']:.5f}")
            for k in ("linear", "step"):
                print(f"    {k} gain vs const {cv[f'gain_{k}']:+.5f} ± {cv[f'gain_{k}_se']:.5f} per obs; "
                      f"better on {cv[f'wins_{k}']}/{cv['events']} held-out events")
            print("    held-out PIT by tier (deciles %; tails = outer two, 20 if calibrated):")
            for k, tab in cv["pit"].items():
                for tier, d in tab.items():
                    cells = " ".join(f"{x*100:4.1f}" for x in d["deciles"])
                    print(f"      {k:<6} {tier:<10} n={d['n']:<5} {cells}  tails {d['tails']*100:4.1f}  L1 {d['l1']:.3f}")
        print("  withdrawals by rating (event entries, equal-count buckets):")
        for b in wd_by_rating(rr, div):
            print(f"    {b['lo']:>4.0f}-{b['hi']:<4.0f} n={b['n']:<4} WD {b['wd_rate']*100:4.1f}%  "
                  f"rounds lost {b['missed_rounds']:<3} of {b['played_rounds'] + b['missed_rounds']}")
        obs_wd = residual_obs(rr, obs["slope"], include_wd_rounds=True)
        print("  round-level SD with WD'd players' completed rounds put back:")
        for lo, hi, n, sd in bucket_sd(obs_wd["rating"], obs_wd["resid"]):
            print(f"    {lo:>4.0f}-{hi:<4.0f} n={n:<5} sd {sd:.2f}")
        # worst case: every round a WD cost is a blow-up at +2.5 bucket SDs
        lost_r = []
        for r in rr:
            for p, rt_, sc, wd in r["rows"]:
                if wd and sc is None:
                    lost_r.append(rt_)
        lost_r = np.array(lost_r)
        lin = fit_sd_models(rt, e, c)["linear"]
        imp = 2.5 * sd_eval(lin, lost_r)
        r2, e2 = np.concatenate([obs_wd["rating"], lost_r]), np.concatenate([obs_wd["resid"], imp])
        print(f"  worst case: {len(lost_r)} lost rounds imputed at +2.5 sd(rating):")
        for lo, hi, n, sd in bucket_sd(r2, e2):
            print(f"    {lo:>4.0f}-{hi:<4.0f} n={n:<5} sd {sd:.2f}")
        m2 = fit_sd_models(r2, e2, c)["linear"]
        p5, p95 = np.quantile(r2, [0.05, 0.95])
        print(f"    linear slope {m2['b']*100:+.3f}/100pts, span p5->p95 {m2['b']*(p5-p95):.2f} strokes")


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Recalibrate / probe the score model.")
    ap.add_argument("--by-rating", action="store_true",
                    help="only print the round-SD-by-rating-bucket histogram (MPO + FPO)")
    ap.add_argument("--sd-study", action="store_true",
                    help="rating-dependent SD: linear + step fits, leave-one-event-out "
                         "CV, per-tier PIT, WD-truncation check (needs numpy)")
    args = ap.parse_args()

    if args.sd_study:
        rr = collect_round_rows()
        print(f"round sheets in cache: {len(rr)}")
        print_sd_study(rr)
        return

    rounds = collect_rounds()
    divs = sorted({r["div"] for r in rounds})
    print(f"completed 2026 rounds in cache: {len(rounds)} "
          f"({sum(len(r['pairs']) for r in rounds)} player-rounds)\n")

    if args.by_rating:
        print_variance_by_rating(rounds)
        return

    print(f"current constants: RATING_PTS_PER_STROKE={simulate.RATING_PTS_PER_STROKE}  ROUND_SD={simulate.ROUND_SD}")
    overall = fit(rounds)
    print(f"\nOVERALL fit: rating_pts_per_stroke={overall['rating_pts_per_stroke']:.2f}  "
          f"round_sd={overall['round_sd']:.2f}  ({overall['n_rounds']} rounds, {overall['n_obs']} obs)")

    for div in divs:
        f = fit([r for r in rounds if r["div"] == div])
        print(f"  {div}: rpps={f['rating_pts_per_stroke']:.2f}  sd={f['round_sd']:.2f}  ({f['n_rounds']} rounds)")
    for cls in sorted({r["cls"] for r in rounds}):
        f = fit([r for r in rounds if r["cls"] == cls])
        print(f"  {cls:<11}: rpps={f['rating_pts_per_stroke']:.2f}  sd={f['round_sd']:.2f}  ({f['n_rounds']} rounds)")

    cur_rpps = simulate.RATING_PTS_PER_STROKE
    cur_rpps = cur_rpps.get("MPO", 6.0) if isinstance(cur_rpps, dict) else cur_rpps
    print("\nPIT (should be ~10% per bucket; peaked middle = SD too wide, fat ends = too narrow)")
    for label, cur in (("current", (cur_rpps, simulate.ROUND_SD)),
                       ("refit", (overall["rating_pts_per_stroke"], overall["round_sd"]))):
        vals = pit(rounds, *cur)
        cells = " ".join(f"{frac:.0%}" for _, frac in pit_table(vals))
        print(f"  {label:<8} rpps={cur[0]:.2f} sd={cur[1]:.2f}: {cells}")


if __name__ == "__main__":
    main()
