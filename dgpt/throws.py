"""Throw-by-throw records: where every throw of an archived card landed.

PDGA Live's site draws each card's throws from a public feed, one request per
card (keyed by the ScoreID on the round sheet). For every throw it gives the
zone it landed in, usually the feet left to the basket inside about 20 m, any
penalty, and where a penalised throw was played from next. This module reads
it and keeps it beside the round archive:

    data/archive/<season>/throws.csv
        season,tournament_id,division,round,pdga_number,state,throws

one row per scored card, keyed like rounds.csv. `throws` holds the card's
holes in order, separated by "|", and a hole's throws in order, separated by
spaces:

    zone[:feet][+strokes[!KIND]][>zone[:feet]]

`1` is a throw that came to rest on the fairway, `3:12` one 12 ft from the
basket, `5` the throw that went in, `6+1>10` one out of bounds for a one-stroke
penalty, played next from the drop zone. Nothing the feed says about a throw
is dropped but its database id. An empty hole is one nobody recorded.

The feet are not missing at random. Scorers fill them in with the make: over
2025 and 2026 every made putt has its distance and only a third of the missed
ones do. A make rate by distance, or "distance unknown" as an input,
therefore leaks the result. Use the zone.

`state` is `full` (every played hole's throws and penalties add up to the
hole's score), `part` (some holes are missing or do not add up; those holes
are left empty), or `none` (the feed has nothing for the card). A failed
request writes nothing for its event-division, which is retried next time.

The daily workflow reads the live season's new events, a few a day, after the site is
out (.github/workflows/refresh.yml); `python -m dgpt.archive --check` says what is missing.

    python -m dgpt.throws                      # the live season; resumes where it stopped
    python -m dgpt.throws --season 2024        # or an earlier one
"""
from __future__ import annotations

import argparse
import csv
import json
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from . import archive, config, live_api

FEED = "https://www.pdga.com/api/v1/feat/live-scores/{score_id}/throw-timelines"
FIELDS = ["season", "tournament_id", "division", "round", "pdga_number", "state", "throws"]

# The feed's zoneId. C1 is 33 ft (10 m) and C2 66 ft; PDGA's "parked" is C1
# inside 11 ft. 1, 2, 3, 4 and 6 are confirmed against its own hole-breakdowns.
FAIRWAY, OFF_FAIRWAY, C1, C2, TARGET, OB, HAZARD = 1, 2, 3, 4, 5, 6, 7
# 12 has no name anywhere read so far; it is always penalised and replayed (dgpt/lies.py).
TEE, DROP_ZONE, PENALTY = 9, 10, 11
WORKERS = 4
PACE = 0.2                      # seconds between requests, across the workers


class Throw(NamedTuple):
    zone: int
    feet: int | None = None         # left to the basket
    strokes: int = 0                # penalty strokes on this throw
    kind: str = ""                  # PDGA's penalty type, when it names one
    drop_zone: int | None = None    # played next from here, when not from where it lay
    drop_feet: int | None = None

    @property
    def lie(self) -> tuple[int, int | None]:
        """(zone, feet) the next throw is played from."""
        return (self.zone, self.feet) if self.drop_zone is None else (self.drop_zone, self.drop_feet)


def _throw(raw: dict) -> Throw:
    t = raw["liveScoreThrow"]
    return Throw(int(t["zoneId"]), t.get("distanceToTarget"), int(raw.get("penaltyCount") or 0),
                 t.get("penaltyType") or "", t.get("dropZoneId"), t.get("dropDistanceToTarget"))


def adds_up(hole: list[Throw], score: int | None) -> bool:
    """The last throw went in, and throws plus penalties make the hole's score."""
    return bool(hole) and hole[-1].zone == TARGET and len(hole) + sum(t.strokes for t in hole) == score


def card(payload: dict) -> tuple[str, list[list[Throw]]]:
    """(state, throws by hole) from the feed's answer for one finished card."""
    holes, good, played = [], 0, 0
    for h in sorted(payload.get("scoreThrows") or [], key=lambda h: h["liveLayoutDetail"]["holeOrdinal"]):
        score = (h.get("liveHoleScore") or {}).get("score")
        got = [_throw(t) for t in sorted(h.get("holeThrows") or [], key=lambda t: t["scoreOrdinal"])]
        ok = adds_up(got, score)
        played += bool(score)
        good += ok
        holes.append(got if ok else [])
    if not good:
        return "none", []
    return ("full" if good == played else "part"), holes


def encode(holes: list[list[Throw]]) -> str:
    def one(t: Throw) -> str:
        s = f"{t.zone}" + (f":{t.feet}" if t.feet is not None else "")
        if t.strokes or t.kind:
            s += f"+{t.strokes}" + (f"!{t.kind}" if t.kind else "")
        if t.drop_zone is not None:
            s += f">{t.drop_zone}" + (f":{t.drop_feet}" if t.drop_feet is not None else "")
        return s
    return "|".join(" ".join(map(one, h)) for h in holes)


def decode(text: str) -> list[list[Throw]]:
    def place(s: str) -> tuple[int, int | None]:
        zone, _, feet = s.partition(":")
        return int(zone), int(feet) if feet else None

    def one(s: str) -> Throw:
        s, _, drop = s.partition(">")
        s, _, pen = s.partition("+")
        strokes, _, kind = pen.partition("!")
        return Throw(*place(s), int(strokes or 0), kind, *(place(drop) if drop else (None, None)))
    return [[one(s) for s in h.split()] for h in text.split("|")] if text else []


_turn = threading.Lock()


def _wait_turn() -> None:
    with _turn:
        time.sleep(PACE)


def fetch(score_id: int) -> dict | None:
    """The feed's answer for one card; None when it says it has none."""
    req = urllib.request.Request(FEED.format(score_id=int(score_id)), headers=live_api.UA)
    for backoff in (0, 5, 15, 45):
        time.sleep(backoff)
        _wait_turn()
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (404, 422):         # not recorded; match play is a 422
                return None
            if e.code != 429 and e.code < 500:
                raise
            error = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            error = e
    raise RuntimeError(f"no throws for card {score_id}: {error}")


def capture(year: int, tid: int, division: str, cards: list[dict], pool) -> list[dict]:
    """The throws of one event-division's scored cards (rounds.csv rows)."""
    out = []
    for rnd in sorted({int(c["round"]) for c in cards}):
        sheet = live_api.fetch_round(tid, division, rnd)
        ids = {str(s.get("PDGANum")): s["ScoreID"] for s in sheet.get("scores") or [] if s.get("ScoreID")}
        want = [c["pdga_number"] for c in cards if int(c["round"]) == rnd]
        got = pool.map(lambda p: fetch(ids[p]) if p in ids else None, want)
        for pdga, payload in zip(want, got):
            state, holes = card(payload) if payload else ("none", [])
            out.append({"season": year, "tournament_id": tid, "division": division, "round": rnd,
                        "pdga_number": pdga, "state": state, "throws": encode(holes)})
    return out


def collect(year: int, limit: int | None = None) -> Counter:
    """Add every archived event-division the throws file does not hold yet."""
    path = archive.season_dir(year) / "throws.csv"
    have = {(r["tournament_id"], r["division"]) for r in archive._read(path)}
    todo: dict[tuple[str, str], list[dict]] = {}
    for r in archive._read(archive.season_dir(year) / "rounds.csv"):
        if r["status"] == "scored" and (r["tournament_id"], r["division"]) not in have:
            todo.setdefault((r["tournament_id"], r["division"]), []).append(r)
    total: Counter = Counter()
    with ThreadPoolExecutor(WORKERS) as pool:
        for (tid, division), cards in list(todo.items())[:limit]:
            try:
                rows = capture(year, int(tid), division, cards, pool)
            except (RuntimeError, urllib.error.URLError, KeyError, TypeError, ValueError) as e:
                print(f"::warning::{tid} {division}: {type(e).__name__}: {e}; will retry", flush=True)
                total["failed events"] += 1
                continue
            archive._append(path, FIELDS, rows)
            n = Counter(r["state"] for r in rows)
            total += n
            print(f"{year} {tid} {division}: {dict(n)}", flush=True)
    return total


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--season", type=int, default=config.SEASON, help="default: the live one")
    ap.add_argument("--limit", type=int, help="event-divisions to read this run")
    args = ap.parse_args()
    total = collect(args.season, args.limit)
    print(dict(total) or "throws: nothing new")
    if total["failed events"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
