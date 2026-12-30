"""Current official player ratings (PDGA publishes an update roughly monthly).

Event results carry the rating a player HELD when they played, so a standings
table built purely from results goes stale the moment PDGA publishes a new
ratings batch — a player's model rating wouldn't move until their next start.
This module keeps data/current_ratings.json in sync with the official
player-statistics endpoint and lets the rest of the pipeline overlay it:

- standings.compute() prefers these ratings over last-event ratings
- simulate.run() applies them to roster-added first-timers too
- livecheck folds the file's content hash into its change signature, so the
  monthly update triggers a re-simulation like any live-score change would

Fetches are throttled via a stamp in the (gitignored) cache dir, so the
15-minute cron stays cheap: at most one API sweep per TTL, and the committed
JSON is rewritten only when some rating actually changed. Everything degrades
gracefully without API credentials (validate in CI, local runs): the committed
snapshot keeps serving and the fetch is skipped with a note.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import time

from . import config, poolnames

RATINGS_FILE = config.DATA_DIR / "current_ratings.json"
FETCH_STAMP = config.CACHE_DIR / "ratings_fetch_stamp"
TTL_SECONDS = 6 * 3600   # ratings move ~monthly; check a few times a day
MIN_PLAYERS = 50         # fewer than this in a division = partial response, keep old

_memo: dict | None = None  # one load/fetch decision per process

# Dated ratings archive (notes/MODEL_IDEAS.md item 2: the offseason drift fit
# had only RATINGS_FILE's single current snapshot to work from). Append-only and
# change-encoded: a row is written only when a player's rating differs from the
# last one archived for them, so ~one PDGA monthly update adds a few thousand
# rows and a quiet day adds none. Cross-run state, read back every run to know
# what changed, and unrecoverable once overwritten — so it is TRACKED.
ARCHIVE_FILE = config.DATA_DIR / "ratings_archive.csv"
ARCHIVE_FIELDS = ["date", "division", "pdga_number", "rating"]
# Who enters the archive: anyone at or above the floor (generous — the touring
# fields sit 50-100 points higher — so the fit is not selected on the standings
# table), and from then on every change for them, BELOW the floor included, so
# a decline is never truncated out of the record. Keeps the file to ~11k rows
# at seed instead of ~19k.
ARCHIVE_FLOOR = {"MPO": 930, "FPO": 850}


def _extract(rec: dict) -> tuple[int, int] | None:
    """(pdga_number, rating) from a player-statistics record, defensively."""
    pdga = rec.get("pdga_number") or rec.get("PDGANum") or rec.get("pdga_num")
    rating = rec.get("rating") or rec.get("player_rating") or rec.get("Rating")
    try:
        pdga, rating = int(pdga), int(float(rating))
    except (TypeError, ValueError):
        return None
    return (pdga, rating) if pdga > 0 and rating > 0 else None


def _load_file() -> dict:
    if RATINGS_FILE.exists():
        try:
            return json.loads(RATINGS_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _stamp_age() -> float:
    try:
        return time.time() - float(FETCH_STAMP.read_text().strip())
    except (OSError, ValueError):
        return float("inf")


def _sweep(client, year: int, div: str, people: dict[int, tuple[str, str]] | None = None) -> dict[str, int]:
    """{pdga: rating}; names and countries land in `people` (dgpt/poolnames.py)."""
    m: dict[str, int] = {}
    for rec in client.player_statistics(year=year, division_code=div):
        kv = _extract(rec)
        if kv:
            m[str(kv[0])] = kv[1]
            if people is not None and kv[1] >= poolnames.KEEP[div]:
                people[kv[0]] = poolnames.profile(rec)
    return m


def refresh_if_stale() -> dict:
    """Return {"MPO": {pdga: rating}, "FPO": ...}, refetching past the TTL.

    Writes RATINGS_FILE only when a rating actually changed, so the committed
    snapshot (and livecheck's signature over it) is quiet between updates.
    """
    global _memo
    if _memo is not None:
        return _memo
    data = _load_file()
    # the pool's names come off the same sweep, so one that never had them is stale
    if _stamp_age() < TTL_SECONDS and poolnames.PATH.exists():
        _memo = data
        return data
    try:
        from .pdga_api import PDGAClient

        client = PDGAClient()
        fresh: dict = {}
        people: dict[int, tuple[str, str]] = {}
        for div in ("MPO", "FPO"):
            m = _sweep(client, config.SEASON, div, people)
            # Early in a season the new year's statistics list only the few
            # players who have played (a January list is near-empty). While it
            # holds well under the snapshot's count, the previous season's list
            # goes underneath and the new one is overlaid on it — everyone's
            # current rating either way, and nobody drops out of the table at
            # the rollover. Once the new year has caught up the second sweep
            # stops, so a mature season costs what it always did.
            if len(m) < 0.8 * len(data.get(div) or {}):
                m = {**_sweep(client, config.SEASON - 1, div, people), **m}
            if len(m) < MIN_PLAYERS:
                raise RuntimeError(f"{div}: only {len(m)} rated players parsed — keeping previous snapshot")
            fresh[div] = m
        FETCH_STAMP.parent.mkdir(parents=True, exist_ok=True)
        FETCH_STAMP.write_text(str(time.time()), encoding="utf-8")
        if fresh != {k: data.get(k) for k in fresh}:
            RATINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            RATINGS_FILE.write_text(json.dumps(fresh, separators=(",", ":"), sort_keys=True), encoding="utf-8")
            data = fresh
        print(f"  {poolnames.save(people)}")
    except Exception as e:  # no creds / API down / partial payload: serve the snapshot
        print(f"  current-ratings fetch skipped ({e})")
    _memo = data
    return data


def current(division: str) -> dict[int, int]:
    """{pdga_number: current official rating} for a division ({} if unknown)."""
    data = refresh_if_stale()
    return {int(k): int(v) for k, v in (data.get(division) or {}).items()}


def signature_component() -> str:
    """Hash of the ratings snapshot for livecheck's change signature."""
    data = refresh_if_stale()
    payload = json.dumps({k: data[k] for k in ("MPO", "FPO") if k in data}, sort_keys=True)
    return hashlib.md5(payload.encode()).hexdigest()


def _last_archived() -> dict[tuple[str, int], int]:
    last: dict[tuple[str, int], int] = {}
    if ARCHIVE_FILE.exists():
        with open(ARCHIVE_FILE, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                last[(r["division"], int(r["pdga_number"]))] = int(r["rating"])
    return last


def archive(today: str | None = None) -> str:
    """Append today's rating CHANGES to the dated archive; returns a log line.

    Additive capture: the caller treats any failure as non-fatal.
    """
    data = refresh_if_stale()
    today = today or dt.date.today().isoformat()
    last = _last_archived()
    rows = []
    for division in ("MPO", "FPO"):
        floor = ARCHIVE_FLOOR[division]
        for pdga_s, rating in sorted((data.get(division) or {}).items(), key=lambda kv: int(kv[0])):
            pdga, rating = int(pdga_s), int(rating)
            prev = last.get((division, pdga))
            if prev == rating or (prev is None and rating < floor):
                continue
            rows.append({"date": today, "division": division, "pdga_number": pdga, "rating": rating})
    if not rows:
        return "ratings archive: no changes"
    new_file = not ARCHIVE_FILE.exists()
    ARCHIVE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(ARCHIVE_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ARCHIVE_FIELDS, lineterminator="\n")
        if new_file:
            w.writeheader()
        w.writerows(rows)
    return f"ratings archive: {len(rows)} rating changes appended ({today})"
