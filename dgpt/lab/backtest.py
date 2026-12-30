"""Walk forward through a season, grade every candidate, write the report.

For each event in start order (after a few to learn from), every candidate is
fitted on the events that ended before it started and then predicts it. Three
grades per candidate per event:

    log score   the mean log-likelihood of each player's event total relative
                to the field: rewards the right centre AND the right spread.
                The headline, because it is what a points forecast is built on.
    winner      -log P(the actual winner wins), from simulated events: the
                event-odds tab's question
    top 10      the Brier score of P(top 10)

and the share of totals inside the model's central 80% range (calibrated is
0.80). A candidate's log score is compared with the baseline's event by event,
and the 95% interval on the difference comes from resampling events.
"""
from __future__ import annotations

import copy
import math

import numpy as np

from . import tails
from .. import scoremodel
from .data import Event
from .models import Candidate, candidates

WARMUP = 3          # events per division learned from before the first graded one
SIMS = 4000
BOOT = 2000


def _grade(e: Event, pred, rng: np.random.Generator, sims: int = SIMS) -> dict:
    R = e.rounds
    obs = e.score - e.score.mean()
    mean = R * pred.mu
    sd = pred.sd * math.sqrt(R)
    z = (obs - mean) / sd
    ll = -0.5 * z ** 2 - np.log(sd) - 0.5 * math.log(2 * math.pi)
    lo, hi = -1.2816, 1.2816                          # central 80%
    if pred.skew:
        ll = tails.loglik(z, "skewed", pred.skew) - np.log(sd)
        lo, hi = tails.quantile("skewed", pred.skew, 0.1), tails.quantile("skewed", pred.skew, 0.9)
    inside = (z >= lo) & (z <= hi)
    out = {"n": e.n, "ll": float(ll.mean()), "ll_each": ll, "cover80": float(inside.mean())}
    if not sims:                                      # the log score alone
        return out
    noise = scoremodel.leaning(rng, (sims, e.n), pred.skew) if pred.skew else rng.standard_normal((sims, e.n))
    draws = mean[None, :] + sd[None, :] * noise
    draws += rng.uniform(0, 1e-6, draws.shape)        # break exact ties
    order = np.argsort(draws, axis=1)
    p_win = np.bincount(order[:, 0], minlength=e.n) / sims
    top = np.zeros(e.n)
    np.add.at(top, order[:, :10].ravel(), 1.0)
    p_top = top / sims
    won = e.place == e.place.min()
    hit = (e.place <= 10).astype(float)
    out["winner"] = float(-math.log(max(p_win[won].sum(), 0.5 / sims)))
    out["top10"] = float(np.mean((p_top - hit) ** 2))
    return out


def walk_forward(events: list[Event], cands: list[Candidate] | None = None,
                 seed: int = 7, sims: int = SIMS) -> dict:
    """{division: {"events": [...], "grades": {name: [grade per event]}, "final": {name: Candidate}}}"""
    out = {}
    for div in ("MPO", "FPO"):
        evs = [e for e in events if e.division == div]
        cs = cands if cands is not None else candidates()
        grades = {c.name: [] for c in cs}
        graded = []
        for e in evs:
            history = [b for b in evs if b.end < e.start]
            if len(history) < WARMUP:
                continue
            graded.append(e)
            for c in cs:
                c.fit(history)
                # the same draws for every candidate: differences are the models'
                rng = np.random.default_rng([seed, e.tid])
                grades[c.name].append(_grade(e, c.predict(e), rng, sims))
        final = {}
        # copies: `cands` are shared by both divisions, and the next would refit these
        for c in (copy.deepcopy(cands) if cands is not None else candidates()):
            c.fit(evs)                                   # the whole season, for the weights
            final[c.name] = c
        out[div] = {"events": graded, "grades": grades, "final": final}
    return out


def _weighted(rows: list[dict], key: str) -> float:
    n = sum(r["n"] for r in rows)
    return sum(r[key] * r["n"] for r in rows) / n


def summary(result: dict, seed: int = 11) -> dict:
    """Per division and candidate: means, and the log-score gain over baseline
    with a 95% interval from resampling events."""
    out = {}
    for div, res in result.items():
        g = res["grades"]
        base = g["baseline"]
        n = np.array([r["n"] for r in base], float)
        rows = {}
        for name, rs in g.items():
            # the same resamples for every candidate, so adding one never moves another
            rng = np.random.default_rng(seed)
            diff = np.array([a["ll"] - b["ll"] for a, b in zip(rs, base)])
            idx = rng.integers(0, len(diff), (BOOT, len(diff)))
            boot = (diff[idx] * n[idx]).sum(axis=1) / n[idx].sum(axis=1)
            rows[name] = {
                "ll": _weighted(rs, "ll"), "gain": float((diff * n).sum() / n.sum()),
                "lo": float(np.percentile(boot, 2.5)), "hi": float(np.percentile(boot, 97.5)),
                "winner": float(np.mean([r["winner"] for r in rs])),
                "top10": _weighted(rs, "top10"), "cover80": _weighted(rs, "cover80"),
                "beat_events": int((diff > 0).sum()), "events": len(diff),
            }
        out[div] = rows
    return out


def gain(res: dict, name: str, base: str = "baseline", keep=None, seed: int = 11) -> dict | None:
    """One candidate's log-score gain over another in one division's result,
    counted only over the player-events `keep(event)` marks True (a mask per
    player): an attribute known for few courses can only move the events that
    have it, and the season-wide mean dilutes it. None if nothing is kept."""
    tot, n = [], []
    for e, a, b in zip(res["events"], res["grades"][name], res["grades"][base]):
        m = np.ones(e.n, bool) if keep is None else keep(e)
        if m.any():
            tot.append(float((a["ll_each"] - b["ll_each"])[m].sum()))
            n.append(int(m.sum()))
    if not n:
        return None
    tot, n = np.array(tot), np.array(n, float)
    idx = np.random.default_rng(seed).integers(0, len(n), (BOOT, len(n)))
    boot = tot[idx].sum(axis=1) / n[idx].sum(axis=1)
    return {"gain": float(tot.sum() / n.sum()), "lo": float(np.percentile(boot, 2.5)),
            "hi": float(np.percentile(boot, 97.5)), "beat": int((tot > 0).sum()),
            "events": len(n), "players": int(n.sum())}


def report(result: dict, seasons) -> str:
    s = summary(result)
    seasons = [seasons] if isinstance(seasons, int) else list(seasons)
    span = f"{seasons[0]}" if len(seasons) == 1 else f"{seasons[0]}–{seasons[-1]}"
    lines = [
        f"# Model lab: {span} walk-forward backtest",
        "",
        "Generated by `python -m dgpt.lab` from `data/archive/` "
        f"({', '.join(str(y) for y in seasons)}). "
        "Each event is predicted by candidates fitted only on events that ended before it "
        f"started (the first {WARMUP} per division are learned from, not graded). "
        "Graded on each player's total over the event's common rounds, relative to the field.",
        "",
        "How to read it: **log score gain** is the change in mean log-likelihood per "
        "player-event against the refitted baseline; above zero is better, and the bracket is "
        "a 95% interval from resampling events, so a bracket that includes zero is not yet a "
        "finding. **Winner** is the mean −log P(the actual winner) (lower is better), "
        "**top 10** the Brier score of P(top 10) (lower is better), and **80% range** the share "
        "of totals inside the model's central 80% (0.80 is calibrated).",
        "",
    ]
    for div in ("MPO", "FPO"):
        res, rows = result[div], s[div]
        evs = res["events"]
        lines += [f"## {div}: {len(evs)} events graded, {sum(e.n for e in evs):,} player-events", "",
                  "| candidate | log score gain [95%] | beat baseline | winner | top 10 | 80% range |",
                  "|---|---|---|---|---|---|"]
        labels = {c.name: c.label for c in res["final"].values()}
        for name, r in rows.items():
            gain = "—" if name == "baseline" else f"{r['gain']:+.4f} [{r['lo']:+.4f}, {r['hi']:+.4f}]"
            beat = "—" if name == "baseline" else f"{r['beat_events']} of {r['events']}"
            lines.append(f"| {labels[name]} | {gain} | {beat} | {r['winner']:.3f} | "
                         f"{r['top10']:.4f} | {r['cover80']:.2f} |")
        lines += ["", "Weights fitted on every archived event of the division:", ""]
        for name, c in res["final"].items():
            lines.append(f"- **{labels[name]}**: {c.describe()}")
        lines.append("")
    return "\n".join(lines)
