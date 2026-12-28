"""Does knowing the lie make the live forecast better? Replay finished rounds and see.

    python -m dgpt.liereplay [--archive DIR]      # by hand, a minute or two

Every archived final round is played again on the clock. Cards go off at their
real tee times and take PACE minutes a hole. Within a hole the clock says how
many throws a player has made from its par alone, never from how many they went
on to need; whoever is in by then has the hole on their score, in every
forecast. At FREEZES moments (set by how far the last card out has got) the
event is frozen, and the score model forecasts the finish three ways:

    today      from hole scores alone, as the site does now
    all        knowing the lie of everyone whose throws were recorded
    measured   knowing it for a random COVERAGE of the cards, which is about how
               many arrive throw by throw rather than hole by hole

What a lie is worth is fitted only on events that ended before the one being
graded, after WARMUP tournaments to learn from. The feet to the basket are
never used: a live putt has none until it is made (dgpt/lies.py). Both sides
use each player's rating at the event, without the rating lag.

Per frozen moment, then averaged over the event:

    winner     -log P(the player who won)
    brier      squared error of the win probabilities, summed over the field
    score      root mean square error of the projected final score, over the
               players still on the course

The bar, set before the first full run: turn it on if, at `measured`, the winner
score improves by at least 1% of today's with a 95% interval (tournaments
resampled) clear of zero, and neither other measure is clearly worse. `all`
says what it would be worth if every throw arrived as it was made.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from . import archive, lies, scoremodel

PACE = 14.0                         # minutes a hole: an 18-hole round in about 4h10
# holes played by the last card, on an 18-hole layout (scaled for a shorter one)
FREEZES = [hole + part for hole in (4, 9, 13, 16, 17) for part in (0.35, 0.65, 0.9)]
COVERAGE = 0.235                    # notes/MODEL_IDEAS.md §4: 169 of 720 holes sampled
DRAWS = 10                          # random choices of which cards are covered
WARMUP = 3                          # tournaments
BOOT = 4000
MEASURES = ("winner", "brier", "score")


@dataclass
class Final:
    """One event-division's last round, ready to replay."""
    tid: str
    division: str
    start: str
    end: str
    ratings: np.ndarray
    before: np.ndarray              # to par going into the round
    tee: np.ndarray                 # minutes before the last card
    pars: list
    lengths: list
    scores: list
    holes: list                     # throws by hole; [] where not recorded
    won: np.ndarray

    @property
    def total(self) -> np.ndarray:
        return self.before + np.array([sum(s) - sum(p) for s, p in zip(self.scores, self.pars)])


def _minutes(tee_time: str) -> float | None:
    try:
        h, m = tee_time.split(":")[:2]
        return 60.0 * int(h) + int(m)
    except ValueError:
        return None


def finals(year: int, root: Path | None = None) -> list[Final]:
    """The last round of every singles event-division of a season with throws."""
    where = (root or archive.ROOT) / str(year)
    thrown = {(r["tournament_id"], r["division"], r["round"], r["pdga_number"]): (holes, lengths)
              for r, holes, _, lengths, _ in lies.cards(year, root)}
    has = {k[:2] for k in thrown}
    held = {(r["tournament_id"], r["division"], r["pdga_number"]): float(r["rating"])
            for r in archive._read(where / "event_ratings.csv") if r["rating"]}
    layouts = {(r["tournament_id"], r["layout_id"]): r for r in archive._read(where / "layouts.csv")}
    rounds = defaultdict(list)
    for r in archive._read(where / "rounds.csv"):
        rounds[r["tournament_id"], r["division"]].append(r)
    out = []
    for ev in archive._read(where / "events.csv"):
        key = (ev["tournament_id"], ev["division"])
        rows = rounds.get(key, [])
        if key not in has or any(r["team"] for r in rows):
            continue
        last = max(int(r["seq"]) for r in rows if r["status"] == "scored")
        earlier: dict[str, dict[int, float]] = defaultdict(dict)
        for r in rows:
            if r["status"] == "scored" and int(r["seq"]) < last:
                earlier[r["pdga_number"]][int(r["seq"])] = float(r["to_par"])
        field = []
        for r in rows:
            layout = layouts.get((r["tournament_id"], r["layout_id"]))
            if int(r["seq"]) != last or r["status"] != "scored" or not layout or not r["place"]:
                continue
            scores = [int(s) if s else 0 for s in r["hole_scores"].split(",")]
            pars = [int(p) for p in layout["hole_pars"].split(",")]
            if len(earlier[r["pdga_number"]]) == last - 1 and all(scores) and len(scores) == len(pars):
                field.append((r, scores, pars))
        if len(field) < 10 or not any((*key, r["round"], r["pdga_number"]) in thrown for r, _, _ in field):
            continue
        rated = [held.get((*key, r["pdga_number"])) or float(r["rating"] or 0) for r, _, _ in field]
        floor = min(x for x in rated if x)
        tee = [_minutes(r["tee_time"]) for r, _, _ in field]
        if any(t is None for t in tee) or any(r["tee_start"] for r, _, _ in field):
            tee = [0.0] * len(field)              # a shotgun start: everyone together
        nothing = ([[]] * 40, [None] * 40)
        cards = [thrown.get((*key, r["round"], r["pdga_number"]), nothing) for r, _, _ in field]
        place = np.array([int(r["place"]) for r, _, _ in field])
        out.append(Final(
            *key, ev["start_date"], ev["end_date"],
            ratings=np.array([x or floor for x in rated]),
            before=np.array([sum(earlier[r["pdga_number"]].values()) for r, _, _ in field]),
            tee=np.array(tee) - max(tee),
            pars=[p for _, _, p in field], scores=[s for _, s, _ in field],
            holes=[c[0] for c in cards], lengths=[c[1] for c in cards],
            won=place == place.min()))
    return out


def freeze(f: Final, at: float) -> tuple[np.ndarray, np.ndarray, list]:
    """(score so far, rounds left, lie or None) per player when the last card
    has played `at` holes of 18."""
    cur, rem, where = f.before.astype(float).copy(), np.zeros(len(f.scores)), []
    for i, (scores, pars) in enumerate(zip(f.scores, f.pars)):
        n = len(scores)
        gone = min(max(at * n / 18 - f.tee[i] / PACE, 0.0), n)
        done = int(gone)
        made = int((gone - done) * (pars[done] + 0.5)) if done < n else 0
        hole = f.holes[i][done] if done < n else []
        if made and made >= (len(hole) or scores[done]):
            done, made = done + 1, 0                      # in already
        cur[i] += sum(scores[:done]) - sum(pars[:done])
        rem[i] = (n - done) / 18
        lie = None
        if made and hole:
            taken = made + sum(t.strokes for t in hole[:made])
            lie = lies.Lie(taken, hole[made - 1].lie[0], None, pars[done], f.lengths[i][done], made)
        where.append(lie)
    return cur, rem, where


def win_odds(mu: np.ndarray, sd: np.ndarray) -> np.ndarray:
    """P(each has the lowest score), for independent normals, by integration."""
    sd = np.maximum(sd, 0.05)       # a finished score; keeps ties an even split
    x = np.arange((mu - 5 * sd).min(), (mu + 5 * sd).min() + 0.02, 0.02)
    z = (x[None, :] - mu[:, None]) / sd[:, None]
    density = np.exp(-0.5 * z * z) / sd[:, None]
    beaten = np.log(np.maximum(1.0 - _normal_cdf(z), 1e-300))
    p = (density * np.exp(beaten.sum(axis=0)[None, :] - beaten)).sum(axis=1)
    return p / p.sum()


_GRID = np.linspace(-8, 8, 16001)
_CDF = np.cumsum(np.exp(-0.5 * _GRID ** 2))
_CDF /= _CDF[-1]


def _normal_cdf(z: np.ndarray) -> np.ndarray:
    return np.interp(z, _GRID, _CDF)


def grade(f: Final, table: dict, model: scoremodel.ScoreModel, rng: np.random.Generator) -> tuple[dict, int, int]:
    """({way: (n moments, 3 measures)}, lies used, players still out)."""
    ways: dict[str, list] = {"today": [], "all": [], "measured": []}
    used = out_there = 0
    covered = rng.random((DRAWS, len(f.scores))) < COVERAGE
    for at in FREEZES:
        cur, rem, where = freeze(f, at)
        playing = rem > 0
        if not playing.any():
            continue
        used += sum(w is not None for w in where)
        out_there += int(playing.sum())

        def one(known: list) -> list[float]:
            standing = lies.standing(f.division, known, table)
            left, sd = model.remaining(f.division, f.ratings, f.ratings.mean(), rem, standing)
            p = win_odds(cur + left, sd)
            miss = (cur + left - f.total)[playing]
            return [-np.log(max(p[f.won].sum(), 1e-6)), float(((p - f.won / f.won.sum()) ** 2).sum()),
                    float(np.sqrt((miss ** 2).mean()))]
        ways["today"].append(one([None] * len(where)))
        ways["all"].append(one(where))
        ways["measured"].append(np.mean([one([w if c else None for w, c in zip(where, row)])
                                         for row in covered], axis=0))
    return {k: np.array(v) for k, v in ways.items()}, used, out_there


def replay(root: Path | None = None, seed: int = 11) -> list[dict]:
    """Every gradable final, walking forward."""
    model = replace(scoremodel.LIVE, lag=None, lies=True)
    years = sorted(int(p.name) for p in (root or archive.ROOT).iterdir() if p.name.isdigit())
    events, seen = [], defaultdict(list)
    for y in years:
        events += finals(y, root)
        for card in lies.cards(y, root):
            seen[card[0]["tournament_id"]].append(card)
    learned = {tid: lies.tally(rows) for tid, rows in seen.items()}
    ends = {f.tid: f.end for f in events}
    out = []
    for f in sorted(events, key=lambda f: (f.start, f.tid, f.division)):
        before = [tid for tid, end in ends.items() if end < f.start]
        if len(before) < WARMUP:
            continue
        total = lies.Tally()
        for tid in before:
            total.add(learned[tid])
        rng = np.random.default_rng([seed, int(f.tid), f.division == "FPO"])
        grades, used, playing = grade(f, total.table(), model, rng)
        out.append({"tid": f.tid, "division": f.division, "start": f.start, "used": used,
                    "playing": playing, "grades": grades})
    return out


def compare(rows: list[dict], way: str, moments: slice = slice(None), seed: int = 5) -> dict:
    """{measure: (today's mean, change, low, high)}; negative is better."""
    by = defaultdict(list)
    for r in rows:
        g = r["grades"]
        by[r["tid"]].append((g["today"][moments].mean(axis=0), (g[way] - g["today"])[moments].mean(axis=0)))
    size = np.array([len(v) for v in by.values()], dtype=float)
    base = sum(b for v in by.values() for b, _ in v) / size.sum()
    diff = np.array([sum(d for _, d in v) for v in by.values()])
    pick = np.random.default_rng(seed).integers(0, len(size), (BOOT, len(size)))
    boot = diff[pick].sum(axis=1) / size[pick].sum(axis=1)[:, None]
    low, high = np.percentile(boot, [2.5, 97.5], axis=0)
    return {m: (base[i], diff[:, i].sum() / size.sum(), low[i], high[i]) for i, m in enumerate(MEASURES)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--archive", type=Path, default=None, help="another data/archive to read")
    args = ap.parse_args()
    rows = replay(args.archive)
    if not rows:
        raise SystemExit(f"nothing to grade: needs throws for more than {WARMUP} tournaments")
    groups = [("all", rows)] + [(d, [r for r in rows if r["division"] == d]) for d in ("MPO", "FPO")]
    parts = [("whole round", slice(None)), ("last card on 5-14", slice(0, 9)), ("last card on 17-18", slice(9, None))]
    print(f"{len(rows)} finals of {len({r['tid'] for r in rows})} tournaments; "
          f"{sum(r['used'] for r in rows) / sum(r['playing'] for r in rows):.0%} of players still out had a lie")
    print("| finals | moments | lies known | measure | today | change | 95% interval |\n|---|---|---|---|---|---|---|")
    for name, group in groups:
        for part, moments in parts if name == "all" else parts[:1]:
            for way in ("measured", "all"):
                if not group:
                    continue
                for m, (base, d, low, high) in compare(group, way, moments).items():
                    print(f"| {name} | {part} | {way} | {m} | {base:.4f} | {d:+.4f} | [{low:+.4f}, {high:+.4f}] |")


if __name__ == "__main__":
    main()
