"""Does changing disc sponsors cost strokes while the new discs are learned? Does a brand play better?

    python -m dgpt.lab.sponsor [--report notes/LAB_SPONSOR.md]      # ~1.5 min

Sponsors are data/sponsors.csv (dgpt/sponsors.py): touring players whose deals were
reported. A switch is a season begun with another brand than the last one's, both
known, or the one dated change in mid-season. Starts are those in the archive, so a
player's first may not be their first with the new discs.

What was tried, all of it written down before the first look at a result:

    first 5     1 in a player's first five starts after a switch. The question asked
    next 5      1 in starts six to ten
    later       1 in the rest of that season
    fading      exp(-starts since / 5): an effect that wears off without a cliff
    season      1 all the season of the switch

What each explains is what the live model, all of it, leaves over: strokes a round
beyond the field's average miss, below zero for better than forecast.

    effect        players with it against the same event's field, tournaments and
                  players both resampled
    same player   the same, against each player's own average over other events.
                  The fairer one: who switches is not drawn at random
    dealt         the same-player effect with the switches dealt at random among the
                  player-seasons whose sponsor was known that year and the last
    log score     gain over the live model, walking forward

"Full" switches leave out mixed bags, open bags and free agents, where the discs may
not have changed. A rating is slow to fall, so the rating a year on is compared too.

Brands. Each brand's players against the model's forecast of them, only among players
whose sponsor is known. `spread` is how far apart the brands are, beside brands dealt
at random to whole careers: a brand that made its players better would push it past
the dealt ones. `repeats` is whether a brand ahead in one season is ahead the next.
"""
from __future__ import annotations

import argparse
import datetime as dt
import math
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import scoremodel, sponsors
from . import data, home

MEASURES = ("first 5", "next 5", "later", "fading", "season")
FADE = 5.0
SHUFFLES = 300
BOOT = 400
BRAND_MIN = 5            # players a brand needs in a division to be listed


@dataclass
class Row(home.Row):
    brand: np.ndarray = None         # the sponsor held at the event, "" where unknown


def switches(table: dict, full: bool = False) -> dict[int, list[dt.date]]:
    """{pdga: dates a new brand began}, both sides of it known"""
    out = defaultdict(list)
    for p, held in table.items():
        for (d0, was, mix0), (d1, now, mix1) in zip(held, held[1:]):
            if was == now or d1.year - d0.year > 1 or now == "Free agent" or was == "Free agent":
                continue
            if full and (mix0 or mix1 or "Open bag" in (was, now)):
                continue
            out[p].append(d1)
    return dict(out)


def since_switch(events, moved: dict[int, list[dt.date]]) -> dict[tuple[int, int], int]:
    """{(pdga, tournament): starts since the switch that season, 1 for the first}"""
    out, count = {}, Counter()
    for e in sorted(events, key=lambda e: (e.start, e.tid)):
        for p in e.pdga.tolist():
            began = [d for d in moved.get(p, ()) if d <= e.start and d.year == e.start.year]
            if began:
                count[p, began[-1]] += 1
                out[p, e.tid] = count[p, began[-1]]
    return out


def measure(k: int | None) -> list[float]:
    if not k:
        return [0.0] * len(MEASURES)
    return [float(k <= 5), float(5 < k <= 10), float(k > 10), math.exp(-(k - 1) / FADE), 1.0]


def rows_for(events, div: str, table: dict, moved: dict) -> list[Row]:
    live, out = scoremodel.LIVE, []
    mine = sorted((e for e in events if e.division == div), key=lambda e: e.start)
    k = since_switch(mine, moved)
    for e in mine:
        drawn = live.ratings(div, e.pdga, e.rating, components={**e.record, **e.signals})
        y = e.score / e.rounds
        beyond = y - y.mean() - live.expected(div, drawn, drawn.mean(), 1)
        held = [sponsors.at(table.get(p), e.start) for p in e.pdga.tolist()]
        out.append(Row(e, e.pdga, np.array([measure(k.get((p, e.tid))) for p in e.pdga.tolist()]), np.zeros(e.n),
                       beyond - beyond.mean(), drawn, e.place == e.place.min(),
                       np.array([h[0] if h and h[0] not in sponsors.NO_BRAND else "" for h in held], dtype=object)))
    return out


def dealt(events, rows, table: dict, moved: dict, times: int = SHUFFLES, seed: int = 9) -> np.ndarray:
    """(times, MEASURES): same-player effects with each season's switches dealt among those who could have switched"""
    y, w, ev, who = home._stack(rows)
    _, pl = np.unique(who, return_inverse=True)
    mine = [r.event for r in rows]
    played = defaultdict(set)
    for e in mine:
        for p in e.pdga.tolist():
            played[e.start.year].add(p)
    could, n = {}, {}
    for year, there in played.items():
        known = lambda p, d: sponsors.at(table.get(p), d)
        could[year] = [p for p in sorted(there) if known(p, dt.date(year, 12, 31)) and known(p, dt.date(year - 1, 12, 31))]
        n[year] = sum(any(d.year == year for d in moved.get(p, ())) for p in there)
    rng, out = np.random.default_rng(seed), []
    order = [(r.event.tid, r.who.tolist()) for r in rows]
    for _ in range(times):
        fake = defaultdict(list)
        for year in could:
            for p in rng.choice(could[year], min(n[year], len(could[year])), replace=False).tolist():
                fake[p].append(dt.date(year, 1, 1))
        k = since_switch(mine, fake)
        X = np.array([measure(k.get((p, t))) for t, ps in order for p in ps])
        out.append([home.slope(X[:, c], y, w, ev, pl) for c in range(len(MEASURES))])
    return np.array(out)


def grade(rows, col: int) -> np.ndarray:
    """(events, 2): log score gain and players, the effect fitted on earlier events alone"""
    used, out = home._used(rows, [col]), []
    for k, r in enumerate(rows):
        past = [j for j, b in enumerate(rows) if b.event.end < r.event.start]
        if len(past) < home.WARMUP:
            continue
        said = used[k] @ home.fit([rows[j] for j in past], [used[j] for j in past])
        R = r.event.rounds
        sd = scoremodel.LIVE.spread(r.event.division, r.rating, R)
        out.append(((0.5 * ((r.beyond * R / sd) ** 2 - ((r.beyond - said) * R / sd) ** 2)).sum(), len(said)))
    return np.array(out)


def size_of_miss(rows, seed: int = 4) -> tuple[float, float, float]:
    """How much bigger the misses are in the first five starts than the same players' other ones:
    the ratio of their mean squares, each over the model's own spread, players resampled"""
    got = defaultdict(lambda: np.zeros(4))
    for r in rows:
        z = (r.beyond * r.event.rounds / scoremodel.LIVE.spread(r.event.division, r.rating, r.event.rounds)) ** 2
        for p, v, new in zip(r.who.tolist(), z, r.X[:, 0]):
            got[p] += (v * new, new, v * (1 - new), 1 - new)
    G = np.array([v for v in got.values() if v[1] and v[3]])
    f = lambda g: (g[:, 0].sum() / g[:, 1].sum()) / (g[:, 2].sum() / g[:, 3].sum())
    pick = np.random.default_rng(seed).integers(0, len(G), (2000, len(G)))
    return (f(G), *np.percentile([f(G[i]) for i in pick], [2.5, 97.5]))


def year_on(rows, table, moved, seed: int = 6) -> tuple:
    """(switchers, stayers, difference in rating change with its interval): from a season's first
    event to the next season's, beyond what the starting rating and the season say"""
    first = {}
    for r in rows:
        for p, v in zip(r.who.tolist(), r.event.rating):
            first.setdefault((p, r.event.start.year), v)
    D = []
    for (p, y), v in first.items():
        if (p, y + 1) in first and all(sponsors.at(table.get(p), dt.date(q, 12, 31)) for q in (y - 1, y)):
            D.append((p, y, v, first[p, y + 1] - v, any(d.year == y for d in moved.get(p, ()))))
    D = np.array(D, float)
    A = np.column_stack([D[:, 4], D[:, 2] - D[:, 2].mean(), *[D[:, 1] == y for y in sorted(set(D[:, 1]))]])
    f = lambda i: np.linalg.lstsq(A[i], D[i, 3], rcond=None)[0][0]
    ids, rng = np.unique(D[:, 0]), np.random.default_rng(seed)
    at = {p: np.flatnonzero(D[:, 0] == p) for p in ids}
    boot = [f(np.concatenate([at[p] for p in rng.choice(ids, len(ids))])) for _ in range(1000)]
    return int(D[:, 4].sum()), int((1 - D[:, 4]).sum()), (f(np.arange(len(D))), *np.percentile(boot, [2.5, 97.5]))


def brands(rows, times: int = 1000, seed: int = 8) -> dict:
    """Each brand's players against forecast, and whether brands differ more than chance has them"""
    y, w, ev, who = home._stack(rows)
    br = np.concatenate([r.brand for r in rows])
    year = np.array([r.event.start.year for r in rows])[ev]
    on = br != ""
    y, w, ev, who, br, year = (v[on] for v in (y, w, ev, who, br, year))
    ev = np.unique(ev, return_inverse=True)[1]
    y = home._within(y, w, ev, ev.max() + 1)
    some = [b for b, n in Counter(b for b, _ in set(zip(br, who))).items() if n >= BRAND_MIN]
    # one line per player and brand: weight, strokes
    keys = sorted(set(zip(who.tolist(), br.tolist())))
    ix = {k: i for i, k in enumerate(keys)}
    at = np.array([ix[k] for k in zip(who.tolist(), br.tolist())])
    W, Y = np.bincount(at, w), np.bincount(at, w * y)
    label, person = np.array([k[1] for k in keys], dtype=object), np.array([k[0] for k in keys])

    def each(lab, W=W, Y=Y):
        return np.array([Y[lab == b].sum() / max(W[lab == b].sum(), 1e-9) for b in some])

    def apart(lab):
        n = np.array([W[lab == b].sum() for b in some])
        m = each(lab)
        return math.sqrt((n * (m - (n * m).sum() / n.sum()) ** 2).sum() / n.sum())
    rng = np.random.default_rng(seed)
    boot = []
    ids, pos = np.unique(person, return_inverse=True)
    for _ in range(times):
        m = rng.multinomial(len(ids), np.full(len(ids), 1 / len(ids)))[pos]
        boot.append(each(label, W * m, Y * m))
    lo, hi = np.percentile(boot, [2.5, 97.5], axis=0)
    null = [apart(label[rng.permutation(len(label))]) for _ in range(times)]
    table = {b: (len(set(who[br == b].tolist())), int((br == b).sum()), v, a, z)
             for b, v, a, z in zip(some, each(label), lo, hi)}
    # a brand's average one season against the next
    pairs = []
    for b in some:
        by = {q: (w * y)[(br == b) & (year == q)].sum() / w[(br == b) & (year == q)].sum()
              for q in sorted(set(year.tolist())) if len(set(who[(br == b) & (year == q)].tolist())) >= 3}
        pairs += [(by[q], by[q + 1]) for q in by if q + 1 in by]
    r = float(np.corrcoef(np.array(pairs).T)[0, 1]) if len(pairs) > 3 else np.nan
    return {"table": table, "apart": apart(label), "null": np.percentile(null, [50, 95]),
            "p": float((np.array(null) >= apart(label)).mean()), "repeats": (r, len(pairs))}


def study(events, div: str) -> dict:
    table, got = sponsors.load(), {}
    for kind, full in (("all", False), ("full", True)):
        moved = switches(table, full)
        rows = rows_for(events, div, table, moved)
        X, (y, w, ev, who) = np.vstack([r.X for r in rows]), home._stack(rows)
        year = np.array([r.event.start.year for r in rows])[ev]
        g = got[kind] = {"n": X.sum(axis=0), "who": len(set(who[X[:, 4] == 1].tolist())),
                         "switches": len(set(zip(who[X[:, 4] == 1].tolist(), year[X[:, 4] == 1].tolist())))}
        if full:                      # the seasons of the other switches count for neither side
            other = {(p, d.year) for p, ds in switches(table).items() for d in ds if d not in moved.get(p, ())}
            out = np.array([(p, q) in other for p, q in zip(who.tolist(), year.tolist())])
            X = np.where(out[:, None], np.nan, X)
        g["effect"] = [home.spread_of(X[:, c], rows, same=False, boot=BOOT) for c in range(len(MEASURES))]
        g["same"] = [home.spread_of(X[:, c], rows, same=True, boot=BOOT) for c in range(len(MEASURES))]
        if not full:
            g["dealt"] = dealt(events, rows, table, moved)
            g["log"] = [home._ci(grade(rows, c), lambda q: q[:, 0].sum() / q[:, 1].sum()) for c in range(len(MEASURES))]
            g["seasons"] = {q: home.slope(np.where(year == q, X[:, 0], np.nan), y, w, ev) for q in sorted(set(year.tolist()))}
            g["miss"], g["year on"] = size_of_miss(rows), year_on(rows, table, moved)
            g["brands"] = brands(rows)
            g["known"] = float(np.mean(np.concatenate([r.brand for r in rows]) != ""))
            g["rows"] = len(rows), len(y)
    return got


def section(div: str, got: dict) -> list[str]:
    a, f = got["all"], got["full"]
    cell = home._cell
    L = ["", f"## {div}", "", f"{a['rows'][0]} events, {a['rows'][1]:,} player-events, {a['known']:.0%} with a known brand. "
         f"{a['switches']} switches by {a['who']} players; {f['switches']} of them full.", "",
         "### Changing brands", "",
         "| measure | starts | effect, strokes a round | same player | dealt at random, 95% | same player, full switches | log score gain |",
         "|---|---|---|---|---|---|---|"]
    for c, name in enumerate(MEASURES):
        lo, hi = np.percentile(a["dealt"][:, c], [2.5, 97.5])
        n = "" if name == "fading" else f"{int(a['n'][c]):,}"
        L.append(f"| {name} | {n} | {cell(a['effect'][c])} | {cell(a['same'][c])} | {lo:+.2f} to {hi:+.2f} | "
                 f"{cell(f['same'][c])} | {cell(a['log'][c], 4)} |")
    m, (n1, n0, d) = a["miss"], a["year on"]
    L += ["", "`first 5` by season: " + ", ".join(f"{y} {v:+.2f}" for y, v in a["seasons"].items()) + ".", "",
          f"Size of the misses in the first five starts, against the same players' others: {m[0]:.2f} times [{m[1]:.2f}, {m[2]:.2f}].", "",
          f"Official rating a year on, {n1} switches against {n0} seasons without one: {cell(d, 1)} points."]
    b = a["brands"]
    L += ["", "### Brands", "", "| brand | players | starts | strokes a round against forecast |", "|---|---|---|---|"]
    L += [f"| {k} | {v[0]} | {v[1]:,} | {cell(v[2:])} |" for k, v in sorted(b["table"].items(), key=lambda x: x[1][2])]
    L += ["", f"Brands are {b['apart']:.2f} strokes a round apart. Dealt at random to the same players they are {b['null'][0]:.2f} "
          f"apart on average and under {b['null'][1]:.2f} 19 times in 20 (p = {b['p']:.2f}). One season against the next: "
          f"correlation {b['repeats'][0]:+.2f} over {b['repeats'][1]} pairs."]
    return L


def report(events) -> str:
    with ProcessPoolExecutor(2) as pool:
        jobs = {div: pool.submit(study, events, div) for div in scoremodel.DIVISIONS}
        got = {div: j.result() for div, j in jobs.items()}
    L = ["# Disc sponsors: does switching cost strokes, and does a brand play better?", "",
         "Generated by `python -m dgpt.lab.sponsor`, which says how and what each measure is. Strokes a round beyond what the",
         "live model expects, below zero is better for the player. The log score gain is over the live model, above zero is",
         "better. Brackets are 95% intervals; one that includes zero is not a finding."]
    for div, g in got.items():
        L += section(div, g)
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", type=Path, help="write the markdown here (default: print it)")
    args = ap.parse_args()
    text = report(data.load())
    if args.report:
        args.report.write_text(text, encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
