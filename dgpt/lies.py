"""Where a player's disc lies on the hole they are playing, and what it is worth.

Between hole scores the live forecast knows nothing: a player five feet from
the basket for birdie and one in the woods after an out-of-bounds count the
same until the hole is scored. This module supplies the missing part, in three
steps:

    read(row, sheet)          the lie, from the round sheet the pipeline already
                              fetches (PlayerThrowStatus on each player's row)
    worth(division, lie)      strokes still to come from there, and how sure
                              that is, from data/lie_strokes.csv
    standing(division, ...)   both, for a whole field, in the form
                              scoremodel.ScoreModel.remaining takes

It is used only when the score model says so (`ScoreModel.lies`, off as
shipped), and it can only ever add information: a status that is missing,
unrecognised or inconsistent with the hole scores reads as no lie, and the
player is projected exactly as they are without it. Nothing here makes a
request, and reading a lie needs no numpy, because livecheck reads the same
sheets without it.

The table is fitted on the archived throws (dgpt/throws.py):

    python -m dgpt.lies                  # refit data/lie_strokes.csv on every season held
    python -m dgpt.lies --archive DIR    # the archive kept somewhere else

and what live scoring really sends mid-hole, which no capture has shown yet, is
checked against the sheets the pipeline saved while an event was on:

    python -m dgpt.lies --check data/cache/flight

A lie is described from the most to the least specific way the archive can
support: near the basket by the feet left, elsewhere by the hole's par, the
throws made so far and the hole's length. A description seen fewer than
MIN_SEEN times is left out and the next one down answers for it; those kept are
pulled towards it by PRIOR throws' worth.

The feet in the archive cannot be taken at face value. A made putt always has
its distance (the scorer enters it with the make), a missed one mostly does
not, so "12 ft" in the record mostly means "holed from 12 ft" and "no distance"
means "missed". Distances are therefore learned only from cards that give one
for their misses too (`_logs_misses`), and a lie with no distance is worth what
its whole zone is worth.
"""
from __future__ import annotations

import argparse
import csv
import functools
import json
import math
from collections import Counter
from pathlib import Path
from typing import Iterable, Iterator, NamedTuple

from . import archive, config, live_api
from .throws import C1, C2, DROP_ZONE, HAZARD, OB, PENALTY, TARGET, TEE, decode

TABLE = config.DATA_DIR / "lie_strokes.csv"
FIELDS = ["division", "zone", "feet", "par", "throws", "length", "n", "strokes", "variance"]

# Zone 12 has no name in anything read so far. In the archive it is always a
# penalised throw replayed from its last lie: a lost disc, by the look of it.
LOST = 12
LIES = {1, 2, C1, C2, OB, HAZARD, TEE, DROP_ZONE, PENALTY, LOST}   # every zone but the basket
PENALISED = {OB, HAZARD, PENALTY, LOST}
MIN_SEEN = 30
PRIOR = 30.0
MOST_THROWS = 15          # more strokes than this on one hole is not read as golf

# Upper edges, in feet. Early 2026's distances arrive rounded to 6, 16, 26, 39
# and 49, so each of those has to fall well inside a band.
FEET_BANDS = (10, 20, 33, 44, 66, 150, 300)
LENGTH_BANDS = {3: (300, 375, 450), 4: (500, 600, 700), 5: (800, 900, 1000)}
FEET_PER = {"Feet": 1.0, "Meters": 3.28084}


class Lie(NamedTuple):
    """One player's position on a hole not scored yet."""
    taken: int                    # strokes on the hole so far, penalties included
    zone: int                     # where the next throw is played from; TARGET once in
    feet: float | None            # to the basket, where given
    par: int
    length: float | None          # of the hole, in feet
    throws: int                   # throws made, penalties not included


class Worth(NamedTuple):
    strokes: float                # expected from here to the basket
    variance: float
    share: float                  # of the hole's play still to come: 1 on the tee, 0 when in


# ------------------------------------------------------- reading a live lie

def _whole(v) -> int | None:
    """An integer in any shape PDGA sends one, or None."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if math.isfinite(f) and f == int(f) else None


def _feet(status: dict, key: str, zone: int) -> float | None:
    """A distance to the basket; ValueError if it is not one for that zone."""
    raw = status.get(key)
    if raw is None or raw == "":
        return None
    feet = float(raw)
    # C1 ends at 33 ft and C2 at 66; the archive has a few a foot or two over
    if not 0 <= feet <= {C1: 40, C2: 75}.get(zone, 2000):
        raise ValueError(f"{key}={raw} in zone {zone}")
    return feet or None


def read(row: dict, sheet: dict) -> Lie | None:
    """The lie a player's row reports for the hole they are on, or None.

    PlayerThrowStatus describes the last throw recorded for the card, whatever
    hole that was on, and goes on showing it after the hole is scored. So it
    counts only when it names a hole with no score yet, the rest of the row
    agrees about which holes those are, and that hole is the next one up.
    Everything else, including anything not understood, is None.

    ThrowCount includes the penalties of earlier throws on the hole; finished
    cards show that. Whether it already includes the last throw's own is not
    known, so an out-of-bounds with no penalty in the count is not used
    (`python -m dgpt.lies --check` will show which it is).
    """
    status = row.get("PlayerThrowStatus")
    if not isinstance(status, dict):
        return None
    try:
        return _read(row, sheet, status)
    except (TypeError, ValueError, KeyError, IndexError, AttributeError):
        return None


def _read(row: dict, sheet: dict, status: dict) -> Lie | None:
    n = _whole(row.get("Holes"))
    hole = _whole(status.get("HoleOrdinal"))
    if not n or not hole or not 1 <= hole <= n or row.get("Completed"):
        return None
    scores = [_whole(s) or 0 for s in row["HoleScores"][:n]]
    pars = [_whole(p) for p in str(row["Pars"]).split(",")[:n]]
    if len(scores) != n or len(pars) != n or scores[hole - 1]:
        return None                              # the hole is scored: old news
    # The row has to agree with itself: `cur` must hold exactly the scored
    # holes, or the hole in play could be counted twice.
    played = sum(1 for s in scores if s)
    if (_whole(row.get("Played")) or 0) != played:
        return None
    if played and _whole(row.get("RoundtoPar")) != sum(s - p for s, p in zip(scores, pars) if s):
        return None
    if played and not scores[hole - 2]:          # -1 wraps: hole 1 follows hole 18
        return None                              # not the next hole up
    par = _whole(status.get("HolePar"))
    if par not in (3, 4, 5, 6) or par != pars[hole - 1]:
        return None

    count, throws = _whole(status["ThrowCount"]), _whole(status["ThrowOrdinal"])
    zone, drop = _whole(status["ZoneID"]), status.get("DropZoneID")
    if not count or not throws or not 1 <= throws <= count <= MOST_THROWS:
        return None
    length = _whole(status.get("HoleLength"))
    unit = FEET_PER.get(((sheet.get("layouts") or [{}])[0] or {}).get("Units"))
    length = length * unit if length and unit else None
    if zone == TARGET:
        return Lie(count, TARGET, None, par, length, throws)
    if zone not in LIES or zone == TEE:
        return None
    if zone in PENALISED and count == throws:
        return None                              # no stroke counted for the penalty (yet)
    feet = _feet(status, "DistanceToTarget", zone)
    if drop is not None:
        zone = _whole(drop)
        if zone not in LIES:
            return None
        feet = _feet(status, "DropDistanceToTarget", zone)
    return Lie(count, zone, feet, par, length, throws)


# ----------------------------------------------------------- the table

def _band(value: float | None, edges: tuple) -> str:
    """"0-10", "11-20", ..., "301+"; "" for no value."""
    if value is None:
        return ""
    low = 0
    for edge in edges:
        if value <= edge:
            return f"{low}-{edge}"
        low = edge + 1
    return f"{low}+"


def _descriptions(zone: int, feet: float | None, par: int, throws: int,
                  length: float | None) -> list[tuple]:
    """(zone, feet, par, throws, length) keys, most specific first."""
    band = _band(length, LENGTH_BANDS.get(min(par, 5), ()))
    par, n = str(min(par, 5)), str(min(throws, 4))
    z = str(zone)
    if zone in (C1, C2):
        par = n = band = ""
    out = [(z, _band(feet, FEET_BANDS), "", "", "")] if feet is not None else []
    if zone == TEE:
        return out + [(z, "", par, "", band), (z, "", par, "", ""), (z, "", "", "", "")]
    return list(dict.fromkeys(out + [(z, "", par, n, band), (z, "", par, n, ""), (z, "", par, "", ""),
                                     (z, "", "", "", "")]))


class Tally:
    """Strokes to hole out, summed over every description of every lie seen.
    Tallies add, so a backtest can fit on "everything before" one event at a time."""

    def __init__(self):
        self.sums: dict[tuple, list[float]] = {}

    def see(self, division: str, zone: int, feet, par: int, throws: int, length, left: int) -> None:
        for key in _descriptions(zone, feet, par, throws, length):
            s = self.sums.setdefault((division, *key), [0, 0.0, 0.0])
            s[0] += 1
            s[1] += left
            s[2] += left * left

    def add(self, other: "Tally") -> None:
        for key, (n, x, xx) in other.sums.items():
            s = self.sums.setdefault(key, [0, 0.0, 0.0])
            s[0] += n
            s[1] += x
            s[2] += xx

    def table(self) -> dict[tuple, tuple[int, float, float]]:
        """{(division, *description): (n, strokes, variance)}."""
        out: dict[tuple, tuple[int, float, float]] = {}

        def parent(key: tuple) -> tuple | None:
            """The next description down: drop the last thing said, but one."""
            division, zone, feet, par, throws, length = key
            for shorter in ((division, zone, feet, par, throws, ""), (division, zone, feet, par, "", ""),
                            (division, zone, "", "", "", "")):
                if shorter != key and shorter in self.sums:
                    return shorter
            return None

        # least specific first, so each is pulled towards a finished one
        for key in sorted(self.sums, key=lambda k: (sum(bool(v) for v in k), k)):
            n, x, xx = self.sums[key]
            if n < MIN_SEEN:
                continue
            mean, var = x / n, max(xx / n - (x / n) ** 2, 0.0)
            above = out.get(parent(key))
            if above:
                mean = (n * mean + PRIOR * above[1]) / (n + PRIOR)
                var = (n * var + PRIOR * above[2]) / (n + PRIOR)
            out[key] = (n, mean, var)
        return out


def lies_of(holes: list, pars: list[int], lengths: list, scores: list) -> Iterator[tuple]:
    """(hole index, throws made, strokes taken, zone landed in, zone, feet, par,
    length, strokes left) before every throw of a card, from throws.decode()."""
    for i, (hole, par, length, score) in enumerate(zip(holes, pars, lengths, scores)):
        if not hole:
            continue
        taken = 0
        yield i, 0, 0, TEE, TEE, None, par, length, score
        for k, t in enumerate(hole[:-1], 1):
            taken += 1 + t.strokes
            yield i, k, taken, t.zone, *t.lie, par, length, score - taken


def cards(year: int, root: Path | None = None) -> Iterator[tuple[dict, list, list, list, list]]:
    """(rounds.csv row, throws by hole, pars, lengths in feet, scores) for every
    card of a season with recorded throws."""
    where = (root or archive.ROOT) / str(year)
    layouts = {(r["tournament_id"], r["layout_id"]): r for r in archive._read(where / "layouts.csv")}
    held = {(r["tournament_id"], r["division"], r["round"], r["pdga_number"]): r["throws"]
            for r in archive._read(where / "throws.csv") if r["throws"]}
    if not held:
        return
    for r in archive._read(where / "rounds.csv"):
        text = held.get((r["tournament_id"], r["division"], r["round"], r["pdga_number"]))
        layout = layouts.get((r["tournament_id"], r["layout_id"]))
        if not text or not layout or r["status"] != "scored" or r["team"]:
            continue
        unit = FEET_PER.get(layout["units"])
        pars = [int(p) for p in layout["hole_pars"].split(",")]
        lengths = [float(x) * unit if x and unit else None for x in layout["hole_lengths"].split(",")]
        scores = [int(s) if s else 0 for s in r["hole_scores"].split(",")]
        holes = decode(text)
        if len(holes) == len(pars) == len(lengths) == len(scores):
            yield r, holes, pars, lengths, scores


def _logs_misses(holes: list) -> list[bool]:
    """For each hole of a card, whether its other holes show a scorer who gives
    the distance of putts that miss: two or more misses from C1 or C2, all with
    one. Judged on the other holes so that a hole's own result never decides
    whether it is learned from."""
    misses = [(i, t.lie[1] is not None) for i, hole in enumerate(holes)
              for t, after in zip(hole, hole[1:]) if t.lie[0] in (C1, C2) and after.zone != TARGET]
    out = []
    for i in range(len(holes)):
        others = [given for j, given in misses if j != i]
        out.append(len(others) >= 2 and all(others))
    return out


def tally(card_rows: Iterable[tuple]) -> Tally:
    out = Tally()
    for r, holes, pars, lengths, scores in card_rows:
        feet_ok = _logs_misses(holes)
        for i, throws, _, landed, zone, feet, par, length, left in lies_of(holes, pars, lengths, scores):
            out.see(r["division"], zone, feet if feet_ok[i] else None, par, throws, length, left)
            if landed in PENALISED and landed != zone:
                # for a live penalty whose drop is not reported yet
                out.see(r["division"], landed, None, par, throws, length, left)
    return out


def write(table: dict, path: Path | None = None) -> None:
    with open(path or TABLE, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(FIELDS)
        for key in sorted(table):
            n, mean, var = table[key]
            w.writerow([*key, n, f"{mean:.4f}", f"{var:.4f}"])


@functools.lru_cache(maxsize=1)
def table() -> dict:
    with open(TABLE, newline="", encoding="utf-8") as f:
        return {tuple(r[c] for c in FIELDS[:6]): (int(r["n"]), float(r["strokes"]), float(r["variance"]))
                for r in csv.DictReader(f)}


# ------------------------------------------------------- what a lie is worth

def _look_up(division: str, lie: Lie, zone: int, tab: dict) -> tuple | None:
    for key in _descriptions(zone, lie.feet if zone == lie.zone else None,
                             lie.par, lie.throws, lie.length):
        if (division, *key) in tab:
            return tab[(division, *key)]
    return None


def worth(division: str, lie: Lie, tab: dict | None = None) -> Worth | None:
    """What is left of the hole from this lie; None when the table cannot say."""
    if lie.zone == TARGET:
        return Worth(0.0, 0.0, 0.0)
    tab = table() if tab is None else tab
    here, tee = _look_up(division, lie, lie.zone, tab), _look_up(division, lie, TEE, tab)
    if here is None or tee is None or tee[1] <= 1:
        return None
    return Worth(here[1], here[2], min(max((here[1] - 1) / (tee[1] - 1), 0.0), 1.0))


def standing(division: str, lies: list[Lie | None], tab: dict | None = None):
    """A field's lies as scoremodel.Standing, or None when nobody has one.

    Never raises: throw data is an extra, and must not cost a publish."""
    from . import scoremodel
    try:
        known = {i: (lie, w) for i, lie in enumerate(lies)
                 if lie is not None and (w := worth(division, lie, tab)) is not None}
        if not known:
            return None
        return scoremodel.Standing.of(
            len(lies), {i: (lie.taken + w.strokes - lie.par, w.variance, w.share)
                        for i, (lie, w) in known.items()})
    except Exception as e:  # noqa: BLE001 - see docstring
        print(f"::warning::{division} lies left out ({type(e).__name__}: {e})")
        return None


# ------------------------------------------------- checking saved live sheets

def check(folder: Path) -> list[str]:
    """What the throw statuses in saved round sheets (live_api's flight recorder)
    looked like while holes were being played, as lines to read.

    The numbers to look for: some statuses on holes not scored yet (else the
    lies never arrive in time to use), none of them unread, and no hole that
    finished in fewer strokes than its lie said were already taken (else
    ThrowCount does not mean what `read` thinks).
    """
    sheets = players = open_holes = 0
    zones: Counter = Counter()
    unread: dict[str, dict] = {}
    waiting: dict[tuple, Lie] = {}
    finished, wrong = 0, []
    for path in sorted(folder.glob("round_*.json")):       # by sheet, then time
        sheet = live_api._body(json.loads(path.read_text(encoding="utf-8")))
        sheets += 1
        for row in sheet.get("scores") or []:
            scores, status = live_api._hole_list(row), row.get("PlayerThrowStatus")
            card = (path.name.split(".")[0], row.get("PDGANum"))
            for key in [k for k in waiting if k[:2] == card]:
                score = _whole(scores[key[2] - 1]) if key[2] <= len(scores) else None
                if score:
                    lie = waiting.pop(key)
                    finished += 1
                    least = lie.taken + (lie.zone != TARGET)
                    if score < least or (lie.zone == TARGET and score != lie.taken):
                        wrong.append(f"{card[0]} player {card[1]} hole {key[2]}: scored {score} from {lie}")
            if not live_api._started(row) or live_api._done(row):
                continue
            players += 1
            hole = _whole(status.get("HoleOrdinal")) if isinstance(status, dict) else None
            if not hole or hole > len(scores) or _whole(scores[hole - 1]):
                continue                                   # nothing about the hole in play
            open_holes += 1
            lie = read(row, sheet)
            if lie is None:
                unread.setdefault(f"zone {status.get('ZoneID')}", {"row": path.name, **status})
            else:
                zones[lie.zone, "with feet" if lie.feet else "no feet"] += 1
                waiting[(*card, hole)] = lie
    out = [f"{sheets} sheets; {players} readings of a player mid-round, "
           f"{open_holes} with a throw on a hole not scored yet",
           "read: " + (", ".join(f"zone {z} {feet} {n}" for (z, feet), n in sorted(zones.items())) or "none"),
           f"holes later scored: {finished}, at odds with the lie: {len(wrong)}"]
    return out + wrong[:20] + [f"not read, {why}: {status}" for why, status in unread.items()]


def main() -> None:
    ap = argparse.ArgumentParser(description="Refit what each lie is worth from the archived throws.")
    ap.add_argument("--archive", type=Path, default=None, help="another data/archive to read")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--check", type=Path, metavar="DIR", help="read saved live sheets instead of fitting")
    args = ap.parse_args()
    if args.check:
        print("\n".join(check(args.check)))
        return
    total = Tally()
    seen = 0
    for season in sorted(p for p in (args.archive or archive.ROOT).iterdir() if p.name.isdigit()):
        rows = list(cards(int(season.name), args.archive))
        print(f"{season.name}: {len(rows)} cards with throws")
        seen += len(rows)
        total.add(tally(rows))
    if not seen:
        raise SystemExit("no throws in the archive; run python -m dgpt.throws first")
    write(total.table(), args.out)


if __name__ == "__main__":
    main()
