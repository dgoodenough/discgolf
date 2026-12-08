"""Score the recorded prediction snapshots against actual outcomes.

Run after the season with an actuals CSV (pdga_number, auto_bid, made_cup,
made_gmc, made_mvp, won_cup as 0/1, built from the final standings + playoff
fields):

    python -m dgpt.evaluate --division MPO --actuals actuals.csv

or derive the actuals from the season's final published bundle (the
docs/data/<div>.json on the `site` branch, read-only, never committed):

    git show origin/site:docs/data/mpo.json > /tmp/mpo.json
    python -m dgpt.evaluate --division MPO --bundle /tmp/mpo.json \
        [--write-actuals actuals_mpo.csv]

Reports Brier score by snapshot date (how the forecast sharpened over the
season) against a no-skill base-rate forecast, and calibration tables for the
earliest snapshot that carries the column (the hardest call) and pooled over
every snapshot taken while the outcome was still open. Stdlib only.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict

from . import config

# prediction column -> actuals column
OUTCOMES = {
    "p_champ": "made_cup",
    "p_cut": "auto_bid",
    "p_gmc": "made_gmc",
    "p_mvp": "made_mvp",
    "p_cup_win": "won_cup",
}
ACTUAL_COLS = ["auto_bid", "made_cup", "made_gmc", "made_mvp", "won_cup"]


def load_history(division: str) -> list[dict]:
    path = config.REPO_ROOT / "predictions" / f"history_{division.lower()}.csv"
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_actuals(path: str) -> dict[int, dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return {int(r["pdga_number"]): r for r in csv.DictReader(f)}


def _locked(hist: list[dict], col: str) -> dict[int, int] | None:
    """The last snapshot where `col` is populated and every value is 0 or 1.

    The playoff points gates (top 100 before the GMC, top 72 before the MVP)
    resolve before the season does, and the sim then reports them as certain;
    after the playoff is played the column falls back to all-zero, which is
    why the *last non-empty* binary block is the one that records the gate.
    """
    by: dict[str, list[dict]] = defaultdict(list)
    for r in hist:
        by[r["snapshot_date"]].append(r)
    for d in sorted(by, reverse=True):
        vals = [r[col] for r in by[d]]
        if any(v == "" for v in vals):
            continue
        fv = [float(v) for v in vals]
        if sum(fv) > 0 and all(v in (0.0, 1.0) for v in fv):
            return {int(r["pdga_number"]): int(float(r[col])) for r in by[d]}
    return None


def actuals_from_bundle(bundle: dict, hist: list[dict]) -> dict[int, dict]:
    """Outcomes from a post-Cup bundle plus the history's locked gate blocks.

    The final bundle reports the season's resolved facts as 0/1 probabilities:
    p_cut (automatic bid), p_champ (in the Cup field, auto bid or MVP path) and
    p_cup_win. It cannot say who cleared the GMC / MVP points gates — those
    columns read 0 once the playoffs are played — so those come from the last
    snapshot where the history had them locked. A player in the history but
    not in the bundle's roster scores 0 on everything.
    """
    for p in bundle["players"]:
        for k in ("p_cut", "p_champ", "p_cup_win"):
            if p[k] not in (0, 1, 0.0, 1.0):
                raise ValueError(f"bundle is not final: {p['name']} {k}={p[k]}")
    gmc = _locked(hist, "p_gmc") or {}
    mvp = _locked(hist, "p_mvp") or {}
    out: dict[int, dict] = {}
    for p in bundle["players"]:
        n = int(p["pdga"])
        out[n] = {
            "pdga_number": n, "auto_bid": int(p["p_cut"]), "made_cup": int(p["p_champ"]),
            "made_gmc": gmc.get(n, 0), "made_mvp": mvp.get(n, 0), "won_cup": int(p["p_cup_win"]),
        }
    for r in hist:
        n = int(r["pdga_number"])
        out.setdefault(n, {"pdga_number": n, **{c: 0 for c in ACTUAL_COLS}})
    return out


def _retired_dates(hist: list[dict], col: str) -> set[str]:
    """Snapshots where `col` is zero for every player: the quantity no longer
    applies (p_gmc / p_mvp once that playoff is played), not a forecast that
    nobody makes it. Grading them would score a retired column as a miss."""
    tot: dict[str, float] = defaultdict(float)
    for r in hist:
        if r.get(col, "") != "":
            tot[r["snapshot_date"]] += float(r[col])
    return {d for d, s in tot.items() if s == 0.0}


def _pairs(hist, actuals, pred_col, act_col):
    skip = _retired_dates(hist, pred_col)
    for r in hist:
        a = actuals.get(int(r["pdga_number"]))
        if not a or a.get(act_col, "") == "" or r.get(pred_col, "") == "":
            continue
        if r["snapshot_date"] in skip:
            continue
        yield r, float(r[pred_col]), float(a[act_col])


def brier_by_date(hist: list[dict], actuals: dict, pred_col: str, act_col: str) -> list[tuple[str, int, float, int]]:
    by_date: dict[str, list[float]] = defaultdict(list)
    n_completed: dict[str, int] = {}
    for r, p, y in _pairs(hist, actuals, pred_col, act_col):
        by_date[r["snapshot_date"]].append((p - y) ** 2)
        n_completed[r["snapshot_date"]] = int(r["events_completed"])
    return [
        (d, n_completed[d], sum(v) / len(v), len(v))
        for d, v in sorted(by_date.items())
    ]


def scores_by_date(hist: list[dict], actuals: dict, pred_col: str, act_col: str) -> list[dict]:
    """Brier, the base-rate Brier, skill (1 - B/B0) and log loss per snapshot."""
    by: dict[str, list[tuple[float, float]]] = defaultdict(list)
    nev: dict[str, int] = {}
    for r, p, y in _pairs(hist, actuals, pred_col, act_col):
        by[r["snapshot_date"]].append((p, y))
        nev[r["snapshot_date"]] = int(r["events_completed"])
    out = []
    for d, py in sorted(by.items()):
        n = len(py)
        base = sum(y for _, y in py) / n
        b = sum((p - y) ** 2 for p, y in py) / n
        b0 = sum((base - y) ** 2 for _, y in py) / n
        eps = 1e-4
        ll = -sum(y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps)) for p, y in py) / n
        out.append({"date": d, "events": nev[d], "brier": b, "brier0": b0,
                    "skill": (1 - b / b0) if b0 > 0 else float("nan"), "logloss": ll, "n": n})
    return out


def calibration(hist: list[dict], actuals: dict, pred_col: str, act_col: str,
                snapshot_date: str | None, bins: int = 10) -> list[tuple[str, int, float, float]]:
    """(bin label, n, mean predicted, observed rate). snapshot_date None pools
    every snapshot in which the prediction was still strictly between 0 and 1."""
    buckets: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for r, p, y in _pairs(hist, actuals, pred_col, act_col):
        if snapshot_date is not None and r["snapshot_date"] != snapshot_date:
            continue
        if snapshot_date is None and not (0.0 < p < 1.0):
            continue
        b = min(bins - 1, int(p * bins))
        buckets[b].append((p, y))
    out = []
    for b in range(bins):
        py = buckets.get(b, [])
        if py:
            out.append((f"{b/bins:.0%}-{(b+1)/bins:.0%}", len(py),
                        sum(p for p, _ in py) / len(py), sum(y for _, y in py) / len(py)))
    return out


def calibration_by_player(hist: list[dict], actuals: dict, pred_col: str, act_col: str,
                          bins: int = 10) -> list[tuple[str, int, float, float]]:
    """One point per player: their mean prediction over the snapshots in which
    it was still open, against their one outcome. Pooling snapshots counts a
    bubble player fifty times; this counts them once, so n is honest."""
    acc: dict[int, list[float]] = defaultdict(list)
    ys: dict[int, float] = {}
    for r, p, y in _pairs(hist, actuals, pred_col, act_col):
        if 0.0 < p < 1.0:
            n = int(r["pdga_number"])
            acc[n].append(p)
            ys[n] = y
    buckets: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for n, ps in acc.items():
        p = sum(ps) / len(ps)
        buckets[min(bins - 1, int(p * bins))].append((p, ys[n]))
    out = []
    for b in range(bins):
        py = buckets.get(b, [])
        if py:
            out.append((f"{b/bins:.0%}-{(b+1)/bins:.0%}", len(py),
                        sum(p for p, _ in py) / len(py), sum(y for _, y in py) / len(py)))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--division", choices=["MPO", "FPO"], required=True)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--actuals", help="CSV: pdga_number, auto_bid, made_cup, made_gmc, made_mvp, won_cup")
    src.add_argument("--bundle", help="final docs/data/<div>.json to derive the actuals from")
    ap.add_argument("--write-actuals", help="with --bundle: also write the derived actuals CSV here")
    args = ap.parse_args()

    hist = load_history(args.division)
    if args.bundle:
        with open(args.bundle, encoding="utf-8") as f:
            actuals = actuals_from_bundle(json.load(f), hist)
        if args.write_actuals:
            with open(args.write_actuals, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["pdga_number", *ACTUAL_COLS])
                w.writeheader()
                w.writerows(sorted(actuals.values(), key=lambda a: a["pdga_number"]))
    else:
        actuals = load_actuals(args.actuals)

    for pred_col, act_col in OUTCOMES.items():
        rows = scores_by_date(hist, actuals, pred_col, act_col)
        print(f"\n=== {pred_col} vs {act_col} — by snapshot ===")
        print(f"{'date':<12}{'events_in':>10}{'brier':>10}{'base':>10}{'skill':>8}{'logloss':>9}{'n':>6}")
        for s in rows:
            print(f"{s['date']:<12}{s['events']:>10}{s['brier']:>10.5f}{s['brier0']:>10.5f}"
                  f"{s['skill']:>8.3f}{s['logloss']:>9.4f}{s['n']:>6}")
        if not rows:
            continue
        first = rows[0]["date"]
        for label, date in ((f"calibration @ {first}", first),
                            ("calibration pooled over open snapshots", None)):
            print(f"  {label}:")
            for b, n, mp, obs in calibration(hist, actuals, pred_col, act_col, date):
                print(f"    predicted {b:<9} n={n:<6} mean_p {mp:6.1%}  observed {obs:6.1%}")
        print("  calibration, one row per player (mean p over open snapshots):")
        for b, n, mp, obs in calibration_by_player(hist, actuals, pred_col, act_col):
            print(f"    predicted {b:<9} n={n:<6} mean_p {mp:6.1%}  observed {obs:6.1%}")


if __name__ == "__main__":
    main()
