"""Score the recorded prediction snapshots against actual outcomes.

Run after the season against the outcomes the pipeline recorded itself
(`predictions/outcomes.json`, written by `dgpt.scorecard`), or an actuals CSV
(pdga_number, auto_bid, made_cup, made_gmc, made_mvp, won_cup as 0/1):

    python -m dgpt.evaluate --division MPO [--actuals actuals.csv]

`dgpt.scorecard` runs the same functions on every refresh and publishes the
result as the site's Scorecard tab.

Reports Brier score by snapshot date (how the forecast sharpened over the
season) and a calibration table for the earliest snapshot (the hardest call).
Stdlib only.
"""
from __future__ import annotations

import argparse
import csv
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


def load_history(division: str) -> list[dict]:
    path = config.REPO_ROOT / "predictions" / f"history_{division.lower()}.csv"
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_actuals(path: str) -> dict[int, dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return {int(r["pdga_number"]): r for r in csv.DictReader(f)}


def brier_by_date(hist: list[dict], actuals: dict, pred_col: str, act_col: str) -> list[tuple[str, int, float, int]]:
    by_date: dict[str, list[float]] = defaultdict(list)
    n_completed: dict[str, int] = {}
    for r in hist:
        a = actuals.get(int(r["pdga_number"]))
        if not a or a.get(act_col, "") == "" or r.get(pred_col, "") == "":
            continue  # no outcome, or a column this snapshot predates (p_cup_win)
        p, y = float(r[pred_col]), float(a[act_col])
        by_date[r["snapshot_date"]].append((p - y) ** 2)
        n_completed[r["snapshot_date"]] = int(r["events_completed"])
    return [
        (d, n_completed[d], sum(v) / len(v), len(v))
        for d, v in sorted(by_date.items())
    ]


def calibration(hist: list[dict], actuals: dict, pred_col: str, act_col: str,
                snapshot_date: str, bins: int = 10) -> list[tuple[str, int, float]]:
    buckets: dict[int, list[float]] = defaultdict(list)
    for r in hist:
        if r["snapshot_date"] != snapshot_date:
            continue
        a = actuals.get(int(r["pdga_number"]))
        if not a or a.get(act_col, "") == "" or r.get(pred_col, "") == "":
            continue
        b = min(bins - 1, int(float(r[pred_col]) * bins))
        buckets[b].append(float(a[act_col]))
    out = []
    for b in range(bins):
        ys = buckets.get(b, [])
        if ys:
            out.append((f"{b/bins:.0%}-{(b+1)/bins:.0%}", len(ys), sum(ys) / len(ys)))
    return out


def reliability(hist: list[dict], actuals: dict, pred_col: str, act_col: str,
                bins: int = 10) -> list[tuple[float, float, int, float, float, int, int]]:
    """The reliability curve, pooled over every snapshot in `hist`.

    Unlike `calibration` (one snapshot), this is every forecast the rows hold,
    so the same player recurs once per snapshot: each bin reports both the
    forecast count and the distinct players behind it. Exact 0% and 100% calls
    are left out — they are not a probability to calibrate, and at 0% they
    would bury the first bin under the deep field; `dgpt.scorecard` reports
    them separately.

    Returns (lo, hi, n, mean predicted, observed rate, players, hits) per
    non-empty bin.
    """
    buckets: dict[int, list[tuple[float, float, str]]] = defaultdict(list)
    for r in hist:
        a = actuals.get(int(r["pdga_number"]))
        if not a or a.get(act_col, "") == "" or r.get(pred_col, "") == "":
            continue
        p = float(r[pred_col])
        if p <= 0.0 or p >= 1.0:
            continue
        buckets[min(bins - 1, int(p * bins))].append((p, float(a[act_col]), r["pdga_number"]))
    out = []
    for b in range(bins):
        xs = buckets.get(b)
        if xs:
            hits = sum(1 for _p, y, _n in xs if y)
            out.append((b / bins, (b + 1) / bins, len(xs), sum(p for p, _y, _n in xs) / len(xs),
                        hits / len(xs), len({n for *_x, n in xs}), hits))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--division", choices=["MPO", "FPO"], required=True)
    ap.add_argument("--actuals", help="CSV: pdga_number, auto_bid, made_cup, made_gmc, made_mvp, won_cup. "
                    "Default: the outcomes the pipeline recorded in predictions/outcomes.json")
    ap.add_argument("--season", type=int, default=config.SEASON)
    args = ap.parse_args()

    hist = [r for r in load_history(args.division) if r["snapshot_date"][:4] == str(args.season)]
    if args.actuals:
        actuals = load_actuals(args.actuals)
    else:
        # Recorded outcomes list only the players a market happened for, and
        # only decided markets; everyone else in a decided market is a 0.
        # (Grading snapshots taken after a market was decided is still up to
        # the reader here — `python -m dgpt.scorecard` applies that cutoff.)
        from . import scorecard
        store = scorecard.load_outcomes()
        div = (store.get(str(args.season)) or {}).get(args.division.lower()) or {}
        yes = scorecard.actuals_for(store, args.season, args.division)
        actuals = {int(r["pdga_number"]): {act: yes.get(int(r["pdga_number"]), {}).get(act, 0)
                                           for act in div} for r in hist}
    first_date = min(r["snapshot_date"] for r in hist)

    for pred_col, act_col in OUTCOMES.items():
        print(f"\n=== {pred_col} vs {act_col} — Brier by snapshot ===")
        print(f"{'date':<12}{'events_in':>10}{'brier':>10}{'n':>7}")
        for d, nev, score, n in brier_by_date(hist, actuals, pred_col, act_col):
            print(f"{d:<12}{nev:>10}{score:>10.4f}{n:>7}")
        print(f"  calibration @ {first_date}:")
        for label, n, obs in calibration(hist, actuals, pred_col, act_col, first_date):
            print(f"    predicted {label:<9} n={n:<4} observed {obs:.0%}")


if __name__ == "__main__":
    main()
