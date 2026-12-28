"""Does how a player scored say more than what they scored? The throw-data test.

    python -m dgpt.lab.throwtest --report notes/LAB_THROWS.md

Two players can shoot the same number, one with steady drives and one with long
putts. If drives repeat and long putts do not, a forecast should trust the
first more. This splits each card into parts, using where every throw landed
(data/archive/<season>/throws.csv, dgpt/throws.py), and asks which parts repeat
and whether knowing them beats knowing the score alone.

**The split.** Every lie has a value: the strokes the division takes from it to
the end of the hole. On the green that is one number for circle 1 (inside 33 ft)
and one for circle 2 (33 to 66 ft); elsewhere it depends on the hole, the throw number and the zone (fairway or off it),
pulled toward the same lie on other holes of that par where few were there.
A throw costs 1, plus any penalty, plus the value of the lie it leaves, less
the value of the lie it left. A hole's throws then sum to its score less the
field's average. Each throw belongs to one part:

    drive      the first throw
    approach   later throws from outside circle 2
    c1, c2     putts from inside 33 ft, and from 33 to 66 ft
    penalty    any throw that drew a penalty stroke
    throw_in   any throw holed from outside circle 2

The feet are not used, because they give the next throw away: at the first
events read, a made putt had its distance 100% of the time and a missed one 12
to 45%, so "distance known" nearly means "made". The price is that a player who
leaves shorter putts is credited with putting, not approaching.

**The test, fixed before any result was seen.** For an upcoming event, a
player's last 180 days of strokes beyond their rating (the live forecast's own
"rating lag" window) is one number, `whole`. It is compared with the same
strokes cut in three: long game (drive + approach), putting (c1 + c2) and
chance (penalty + throw_in), each with its own fitted weight. Same cards, same
rating, same spread, fitted only on earlier events. The split passes if its log
score gain over `whole` has a 95% interval above zero in one division and is
not negative in the other. All six parts apart is a second, looser look.

The lie values are measured once per division over the whole archive, as units;
everything about a player comes from events before the one predicted.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

import numpy as np

from .. import archive, throws
from . import backtest, data, holes, lag
from .models import Candidate, FEATURES

PARTS = ("drive", "approach", "c1", "c2", "penalty", "throw_in")
GROUPS = {"long_game": ("drive", "approach"), "putting": ("c1", "c2"), "chance": ("penalty", "throw_in")}
WINDOW = 180          # days: the live lag's own reach
CELL = 10             # throws of evidence at which a hole's own lie value counts half
GREEN = (throws.C1, throws.C2)
MIN_EVENTS = 12       # for a player to be named


def _cards(years) -> dict:
    """{(tid, division, seq, pdga): throws by hole}"""
    out = {}
    for y in years:
        folder = archive.season_dir(y)
        seq = {(r["tournament_id"], r["division"], r["round"]): int(r["seq"])
               for r in archive._read(folder / "rounds.csv")}
        for r in archive._read(folder / "throws.csv"):
            if r["state"] != "none":
                key = (r["tournament_id"], r["division"], r["round"])
                out[int(key[0]), key[1], seq[key], int(r["pdga_number"])] = throws.decode(r["throws"])
    return out


def _lies(hole: list[throws.Throw]):
    """[(throw number, zone)] each throw was played from; the first is the tee."""
    at = [(1, throws.TEE)]
    n = 1
    for t in hole[:-1]:
        n += 1 + t.strokes
        at.append((min(n, 5), t.lie[0]))
    return at


def split(events, cards) -> None:
    """Fill e.parts (holes with throws x parts), e.p_rows (which hole rows)."""
    for div in ("MPO", "FPO"):
        evs = [e for e in events if e.division == div]
        green, wide = defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0])
        cell, tee = defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0])
        seen = []

        def add(d, k, v):
            d[k][0] += v
            d[k][1] += 1

        for e in evs:
            for row, (i, s, lay, no, par) in enumerate(zip(e.h_i, e.h_seq, e.h_layout, e.h_no, e.h_par)):
                got = cards.get((e.tid, div, int(s), int(e.pdga[i])))
                hole = got[no - 1] if got and no <= len(got) else []
                if not hole:
                    continue
                left = len(hole) + sum(t.strokes for t in hole)
                at = _lies(hole)
                where, par = (e.tid, int(lay), int(no), int(s)), int(par)
                seen.append((e, row, where, par, hole, at))
                add(tee, where, left)
                for t, (n, zone) in zip(hole, at):
                    if zone in GREEN:
                        add(green, zone, left)
                    else:
                        add(cell, (where, n, zone), left)
                        add(wide, (par, n, zone), left)
                    left -= 1 + t.strokes

        def value(where, par, n, zone):
            if zone in GREEN:
                s, c = green[zone]
                return s / c
            if (n, zone) == (1, throws.TEE):
                return tee[where][0] / tee[where][1]
            (s, c), (ws, wc) = cell[where, n, zone], wide[par, n, zone]
            return (s + CELL * ws / wc) / (c + CELL)

        rows, vals = defaultdict(list), defaultdict(list)
        for e, row, where, par, hole, at in seen:
            v = np.zeros(len(PARTS))
            worth = [value(where, par, *a) for a in at] + [0.0]
            for k, (t, (n, zone)) in enumerate(zip(hole, at)):
                cost = 1 + t.strokes + worth[k + 1] - worth[k]
                part = ("penalty" if t.strokes else "c1" if zone == throws.C1 else "c2" if zone == throws.C2
                        else "throw_in" if t.zone == throws.TARGET else "drive" if k == 0 else "approach")
                v[PARTS.index(part)] += cost
            rows[id(e)].append(row)
            vals[id(e)].append(v)
        for e in evs:
            e.p_rows = np.array(rows[id(e)], int)
            e.parts = np.array(vals[id(e)]).reshape(-1, len(PARTS))
            if len(e.p_rows):       # against the players whose throws were recorded on that hole
                keys = np.stack([e.h_seq, e.h_layout, e.h_no], 1)[e.p_rows]
                _, back = np.unique(keys, axis=0, return_inverse=True)
                back = back.ravel()
                n = np.bincount(back)
                e.parts = e.parts - np.stack([np.bincount(back, c) / n for c in e.parts.T], 1)[back]
                r = e.rating[e.h_i[e.p_rows]]
                e.p_x = r - (np.bincount(back, r) / n)[back]


def ledger(events) -> dict:
    """{(division, pdga): [(event, holes, rating gap summed, parts summed)]}"""
    out = defaultdict(list)
    for e in events:
        if not len(e.p_rows):
            continue
        who = e.h_i[e.p_rows]
        c = np.bincount(who, minlength=e.n)
        x = np.bincount(who, e.p_x, minlength=e.n)
        p = np.stack([np.bincount(who, v, minlength=e.n) for v in e.parts.T], 1)
        for i in np.flatnonzero(c):
            out[e.division, int(e.pdga[i])].append((e, int(c[i]), x[i], p[i]))
    return out


def slopes(events, before=None) -> np.ndarray:
    """Strokes a hole each part gives up per rating point of gap (positive: better players gain)."""
    use = [e for e in events if len(e.p_rows) and (before is None or e.end < before)]
    x = np.concatenate([e.p_x for e in use])
    return -np.array([x @ np.concatenate([e.parts[:, k] for e in use]) for k in range(len(PARTS))]) / (x @ x)


def add_history(events, window: int | None = WINDOW, only=None) -> None:
    """Fill e.record's throw values: per part and group, strokes a round beyond
    the rating over the last `window` days (None: ever), shrunk as the live lag
    is. `only`: just those of the events."""
    book = ledger(events)
    for div in ("MPO", "FPO"):
        evs = [e for e in events if e.division == div]
        for e in evs:
            if only is not None and not any(e is o for o in only):
                continue
            past = [b for b in evs if b.end < e.start and len(b.p_rows)]
            rows = np.zeros((e.n, len(PARTS)))
            if past:
                sl = slopes(past)
                for i, p in enumerate(e.pdga):
                    got = [g for g in book.get((div, int(p)), []) if 0 < (e.start - g[0].end).days < (window or 10 ** 6)]
                    n = sum(g[1] for g in got)
                    if n:
                        rows[i] = sum(g[3] + g[2] * sl for g in got) / (n + lag.SHRINK) * lag.PER_ROUND
            for k, name in enumerate(PARTS):
                e.record["t_" + name] = rows[:, k]
            for g, names in GROUPS.items():
                e.record["t_" + g] = rows[:, [PARTS.index(n) for n in names]].sum(1)
            e.record["t_whole"] = rows.sum(1)


def _register() -> None:
    for name in (*PARTS, *GROUPS, "whole"):
        FEATURES["t_" + name] = (lambda k: lambda e, state: e.record[k])("t_" + name)


def candidates() -> list[Candidate]:
    f = lambda *names: ("rating", *("t_" + n for n in names))
    return [Candidate("baseline", "Rating and spread alone", ("rating",), "rating"),
            Candidate("whole", "+ strokes beyond the rating, whole", f("whole"), "rating"),
            Candidate("groups", "+ long game, putting, chance", f(*GROUPS), "rating"),
            Candidate("parts", "+ all six parts", f(*PARTS), "rating"),
            *(Candidate("only_" + g, f"+ {g.replace('_', ' ')} alone", f(g), "rating") for g in GROUPS)]


def repeats(events, div: str, seed: int = 5, boot: int = 1000) -> list[dict]:
    """Per part: what one event says, and how much of it is the player.

    The skill variance is the average product of a player's results at two
    different events (noise cancels), beyond the rating; the interval resamples
    players."""
    evs = [e for e in events if e.division == div]
    sl = slopes(evs)
    book = {p: g for (d, p), g in ledger(evs).items() if len(g) >= 4}
    who = sorted(book)
    cols = {**{n: [k] for k, n in enumerate(PARTS)},
            **{g: [PARTS.index(n) for n in ns] for g, ns in GROUPS.items()}, "whole": list(range(len(PARTS)))}
    out = []
    for name, ks in cols.items():
        num, den, tot, cnt = [], [], [], []
        for p in who:
            r = np.array([(g[3] + g[2] * sl)[ks].sum() / g[1] * 18 for g in book[p]])
            w = np.array([g[1] for g in book[p]], float)
            pair, ww = np.outer(r * w, r * w), np.outer(w, w)
            num.append(pair.sum() - np.trace(pair))
            den.append(ww.sum() - np.trace(ww))
            tot.append((w * r ** 2).sum())
            cnt.append(w.sum())
        num, den, tot, cnt = map(np.array, (num, den, tot, cnt))
        idx = np.random.default_rng(seed).integers(0, len(who), (boot, len(who)))
        v = num.sum() / den.sum()
        bs = num[idx].sum(1) / den[idx].sum(1)
        root = lambda a: float(np.sign(a) * np.sqrt(abs(a)))
        out.append({"part": name, "sd": root(v), "lo": root(np.percentile(bs, 2.5)),
                    "hi": root(np.percentile(bs, 97.5)), "event_sd": root(tot.sum() / cnt.sum()),
                    "share": v / max(tot.sum() / cnt.sum(), 1e-12), "rating": float(sl[ks].sum() * 100 * 18),
                    "players": len(who)})
    return out


def standouts(events, div: str, reps: list[dict], top: int = 4) -> dict:
    """{part: [(name, strokes a round, standard error, events)]}, best first,
    each pulled toward zero by how little the part repeats."""
    evs = [e for e in events if e.division == div]
    sl, names = slopes(evs), {}
    for e in evs:
        names.update({int(p): n for p, n in zip(e.pdga, e.names)})
    out = {}
    for r in reps:
        ks = [PARTS.index(n) for n in GROUPS.get(r["part"], (r["part"],) if r["part"] in PARTS else PARTS)]
        skill = max(r["sd"], 0.0) ** 2
        rows = []
        for (_, p), got in ledger(evs).items():
            if len(got) < MIN_EVENTS or not skill:
                continue
            w = np.array([g[1] for g in got], float)
            x = np.array([(g[3] + g[2] * sl)[ks].sum() / g[1] * 18 for g in got])
            noise = max(r["event_sd"] ** 2 - skill, 1e-6) * (w ** 2).sum() / w.sum() ** 2
            keep = skill / (skill + noise)
            rows.append((names[p], float(keep * (w @ x) / w.sum()), float(np.sqrt(keep * noise)), len(got)))
        rows.sort(key=lambda t: t[1])
        out[r["part"]] = (rows[:top], rows[-top:][::-1], sum(abs(t[1]) > 2 * t[2] for t in rows), len(rows))
    return out


def report(years=None) -> str:
    events = data.load(years)
    split(events, _cards(years or data.seasons()))
    add_history(events)
    _register()
    result = backtest.walk_forward(events, candidates())
    summ = backtest.summary(result)
    f = lambda v: f"{v:+.4f}"
    L = ["# Throw data: does how a player scored beat what they scored?", "",
         "Generated by `python -m dgpt.lab.throwtest` from `data/archive/<season>/throws.csv`. The method, "
         "and the bar it had to clear, are in the module's docstring; what it means is in MODEL_IDEAS §3. "
         "Strokes are beyond what the rating predicts, per 18 holes; negative is better.", ""]
    for div in ("MPO", "FPO"):
        evs = [e for e in events if e.division == div]
        have = sum(len(e.p_rows) for e in evs) / sum(len(e.h_i) for e in evs)
        reps = repeats(events, div)
        L += [f"## {div}: throws for {have:.0%} of holes", "", "### Which parts repeat", "",
              "| part | player skill, SD [95%] | one event's result, SD | share of that which is the player "
              "| strokes per 100 rating points |", "|---|---|---|---|---|"]
        L += [f"| {r['part'].replace('_', ' ')} | {r['sd']:+.2f} [{r['lo']:+.2f}, {r['hi']:+.2f}] | {r['event_sd']:.2f} "
              f"| {r['share']:.0%} | {r['rating']:.2f} |" for r in reps]
        L += ["", "### Forecasting the next event", "",
              "| model | gain over rating alone [95%] | gain over `whole` [95%] | events better than `whole` | winner | top 10 |",
              "|---|---|---|---|---|---|"]
        for c in candidates():
            r, g = summ[div][c.name], backtest.gain(result[div], c.name, "whole")
            L.append(f"| {c.label} | {f(r['gain'])} [{f(r['lo'])}, {f(r['hi'])}] | {f(g['gain'])} [{f(g['lo'])}, {f(g['hi'])}] "
                     f"| {g['beat']} of {g['events']} | {r['winner']:.3f} | {r['top10']:.4f} |")
        L += ["", "Weights on the whole archive:", ""]
        L += [f"- **{c.label}**: " + ", ".join(f"{n[2:].replace('_', ' ')} x{b:.2f}" for n, b in zip(c.features[1:], c.beta[1:]))
              for c in result[div]["final"].values() if len(c.features) > 1]
        L += ["", f"### Players who stand out ({MIN_EVENTS}+ events)", "",
              "| part | best | worst | beyond two standard errors |", "|---|---|---|---|"]
        for part, (best, worst, clear, n) in standouts(events, div, reps).items():
            show = lambda rows: "; ".join(f"{a} {b:+.2f} ± {c:.2f}" for a, b, c, _ in rows)
            L.append(f"| {part.replace('_', ' ')} | {show(best)} | {show(worst)} | {clear} of {n} |")
        L.append("")
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", type=Path, help="write the markdown here (default: print it)")
    args = ap.parse_args()
    text = report()
    if args.report:
        args.report.write_text(text, encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
