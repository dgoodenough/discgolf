"""Paths, the live season, and that season's rules (from its season spec).

Sources for the 2026 rules (data/seasons/2026.json):
- Base per-place curves: DGPT/StatMando 2025 curves (data/pointslogic/base_curves_2025.csv),
  unchanged for 2026 per dgpt.com/announcements/2026-points-structure/
- Class multipliers: Elite win=150, DGPT+=200, Playoff=250, Major=300 (straight
  multiples of the base curve, verified against 2026 standings data)
2027 (data/seasons/2027.json) carries 2026's rules forward by role, every
block marked `status: assumed` until the DGPT publishes (owner, 2026-12-19).
"""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
BASE_CURVES_CSV = DATA_DIR / "pointslogic" / "base_curves_2025.csv"

# The live season. Everything season-shaped is read from
# data/seasons/<SEASON>.json by use_season() at the bottom of this module.
SEASON = 2027

# Who we say we are to PDGA (REST API and live scoring alike), so a request in
# their logs points back here. The two scrapes of third-party pages keep their
# own browser-like agents (live_api.doubles_teams, validate, tourplan).
USER_AGENT = "dgpt-forecast/1.0 (github.com/dgoodenough/discgolf)"

# ------------------------------------------------------------------ the season
#
# Every rule below USED to be a literal here, written for 2026. It now lives
# in data/seasons/<year>.json (see dgpt/season.py and
# notes/SEASON_ROLLOVER.md §4), and use_season() re-exports it under the names
# this module has always had, so the rest of the pipeline keeps reading
# `config.X`. tests/test_season.py pins the 2026 file to the values that were
# here; the golden tests pin the pipeline's output.
#
# What does NOT come back is identity by tournament id. TID_GMC, TID_MVP,
# TID_DOUBLES and TID_CHAMPIONSHIP are kept for the 2026 spec only (tests and
# the 2026 archive use them) and are None for any other season: the live code
# finds those events by role (season.roles), never by these names.

# Event class -> multiplier applied to the base (Elite Series) curve.
MULTIPLIERS: dict[str, float] = {}
JOMEZ_BANDS: tuple = ()

# Season counting rules: per-class caps, not one pooled best-N. Keep the best
# N of each class; JomezPro Series points are bonus (all count).
COUNT_DGPT = COUNT_PLAYOFF = COUNT_MAJOR = MAJORS_COUNTED = TOP_N_FINISHES = 0

# 2026 tournament ids with special handling (None outside 2026).
TID_HEINOLA = TID_DOUBLES = TID_GMC = TID_MVP = TID_CHAMPIONSHIP = None
TID_USWDGC = TID_USDGC = None
TID_WORLDS = TID_WORLDS_PLAYIN = None   # Pro Worlds and its play-in, where pinned
WORLDS_PLAYIN_SPOTS: dict[str, int] = {}
PLAYIN_ROUNDS = 1

# Team pairings: PDGA Live's Team/Teammates fields are empty until the event
# is staged for live scoring, so until then teams are read from the DGS
# registration page. None when the season has no known page yet (2027: ask the
# owner once the PDGA creates the event).
DOUBLES_REG_URL: str | None = None

# Events allowed to run past the end date PDGA lists for them (Competition
# Manual 4.10 lets a weather-disrupted Elite Series event finish on the
# Monday, and PDGA does not move EndDate). schedule._row applies the later
# date only while the event is unfinished. 2026: the MVP Open's pre-authorized
# Monday (dgpt.com/news/2026-mvp-open-weekend-plan).
END_DATE_EXTENSIONS: dict[int, str] = {}

# Odds-only events (dgpt/sideodds.py): no World Standings points and no part
# in the forecast. Named by tournament id where known, by name otherwise.
SIDE_EVENTS: tuple[dict, ...] = ()
SIDE_SEARCH_TIERS: tuple[str, ...] = ()

# Playoff qualification, keyed by ROLE ("playoff1", "playoff2") with the 2026
# event names kept as aliases ("gmc" is playoff1's dict, "mvp" playoff2's),
# because the bundle and the site still read those names. "cut" is the
# points-qualification line, "fill" the size the field expands to if the
# primary window does not fill, "perf" the top finishers at the previous
# playoff who advance without qualifying on points. 2026's two cuts read one
# snapshot taken after Pro Worlds; 2027's are each gated on the standings
# after the event before them (owner, notes/SEASON_ROLLOVER.md §5b) — and
# simulate ranks before each playoff, which is the 2027 rule exactly.
PLAYOFF_QUAL: dict[str, dict] = {}

# Registration windows, keyed like PLAYOFF_QUAL (2026 only: the owner chose not
# to model 2027's early-invite waves). A dated phase opens on its date; a
# result-gated one (`after_event`) once that event is banked.
REG_PHASES: dict[str, list[dict]] = {}
REG_PHASES_BY_ROLE: dict[str, list[dict]] = {}

# The Cup: stroke play over CUP_ROUNDS rounds from a seeded start. Bands are
# (last rank in the band, starting score); ranks past the last band start at
# even, where the wildcards and an event winner's special invite land.
CUP_ROUNDS = 4
CUP_START_STROKES: dict[str, list[tuple[int, int]]] = {}

MAJOR_TIDS_MPO: set[int] = set()   # 2026 only: the M-tier allowlist
MAJOR_TIDS_FPO: set[int] = set()

# JomezPro Series stops, filled by schedule.build (from the calendar's class
# in 2027, from PDGA names in 2026).
JOMEZ_TIDS: set[int] = set()

# Synthetic ids [lo, hi) for events the PDGA has not created yet. Never
# fetched, never banked (live_api, schedule, invariants).
PLACEHOLDER_IDS: tuple[int, int] | None = None

_HOOKS: list = []


def on_season_change(fn) -> None:
    """Register a callback re-run whenever use_season() switches seasons —
    for module-level paths other modules derive from the season."""
    _HOOKS.append(fn)


def use_season(year: int) -> None:
    """Load data/seasons/<year>.json and re-export it as this module's names."""
    from . import season as _season
    g = globals()
    spec = _season.load(year)
    pts = spec.points
    sch = spec.schedule
    g["SEASON"] = int(year)
    g["SPEC"] = spec
    g["BASE_CURVES_CSV"] = DATA_DIR / pts["base_curves"]
    g["MULTIPLIERS"] = {k: float(v) for k, v in pts["multipliers"].items()}
    g["JOMEZ_BANDS"] = tuple((int(a), float(b)) for a, b in pts["jomez_bands"])
    g["COUNT_DGPT"] = int(pts["count"]["dgpt"])
    g["COUNT_PLAYOFF"] = int(pts["count"]["playoff"])
    g["COUNT_MAJOR"] = int(pts["count"]["major"])
    g["MAJORS_COUNTED"] = g["COUNT_MAJOR"]
    g["TOP_N_FINISHES"] = g["COUNT_DGPT"] + g["COUNT_PLAYOFF"] + g["COUNT_MAJOR"]

    legacy = spec.raw.get("legacy_tids") or {}
    for name in ("TID_HEINOLA", "TID_DOUBLES", "TID_GMC", "TID_MVP", "TID_CHAMPIONSHIP",
                 "TID_USWDGC", "TID_USDGC"):
        g[name] = legacy.get(name)
    worlds = spec.events.get("worlds") or {}
    g["TID_WORLDS"] = worlds.get("tid")
    g["TID_WORLDS_PLAYIN"] = worlds.get("playin_tid")
    g["WORLDS_PLAYIN_SPOTS"] = dict(worlds.get("playin_spots") or {})
    g["PLAYIN_ROUNDS"] = int(worlds.get("playin_rounds") or 1)
    g["DOUBLES_REG_URL"] = (spec.events.get("doubles") or {}).get("reg_url")
    g["END_DATE_EXTENSIONS"] = {int(k): v for k, v in (sch.get("end_date_extensions") or {}).items()}
    g["SIDE_EVENTS"] = tuple(
        {**s, **({"divisions": tuple(s["divisions"])} if "divisions" in s else {})}
        for s in spec.raw.get("side_events") or ())
    g["SIDE_SEARCH_TIERS"] = tuple(spec.raw.get("side_search_tiers") or ())

    qual: dict[str, dict] = {}
    phases: dict[str, list[dict]] = {}
    by_role: dict[str, list[dict]] = {}
    for p in spec.playoffs:
        q = {"cut": dict(p["cut"])}
        if "fill" in p:
            q["fill"] = dict(p["fill"])
        if "perf" in p:
            q["perf"] = dict(p["perf"]["spots"])
        qual[p["role"]] = q
        if p.get("legacy"):
            qual[p["legacy"]] = q
    for p in spec.playoffs:
        out = []
        for ph in p.get("reg_phases") or ():
            ph = dict(ph)
            if ph.get("perf") and isinstance(ph["perf"], str):
                ph["perf"] = qual[ph["perf"]]["perf"]
            out.append(ph)
        by_role[p["role"]] = out
        if p.get("legacy"):
            phases[p["legacy"]] = out
    g["PLAYOFF_QUAL"] = qual
    g["REG_PHASES"] = phases          # the bundle's slot names (gmc / mvp)
    g["REG_PHASES_BY_ROLE"] = by_role
    cup = spec.championship
    g["CUP_ROUNDS"] = int(cup["rounds"])
    g["CUP_START_STROKES"] = {d: [tuple(b) for b in bands] for d, bands in cup["start_strokes"].items()}

    majors = sch.get("major_tids") or {}
    g["MAJOR_TIDS_MPO"] = set(majors.get("MPO") or ())
    g["MAJOR_TIDS_FPO"] = set(majors.get("FPO") or ())
    g["JOMEZ_TIDS"] = set(sch.get("jomez_seed_tids") or ())
    g["DEFAULT_ROUNDS"] = {k: int(v) for k, v in (sch.get("default_rounds") or {"major": 4}).items()}
    rng = sch.get("placeholder_ids")
    g["PLACEHOLDER_IDS"] = (int(rng[0]), int(rng[1])) if rng else None
    for fn in _HOOKS:
        fn()


def is_placeholder(tid) -> bool:
    """A synthetic id for an event the PDGA has not created (never fetched)."""
    rng = PLACEHOLDER_IDS
    try:
        return bool(rng) and rng[0] <= int(tid) < rng[1]
    except (TypeError, ValueError):
        return False


def cup_start_strokes(division: str) -> list[int]:
    """Starting score by final World Standings rank, indexed by rank - 1.

    Length is the standings cut (28 MPO / 18 FPO); deeper ranks are bottom
    seeds and start at even, which is what the last band already pays.
    """
    out: list[int] = []
    for last_rank, strokes in CUP_START_STROKES[division]:
        out += [strokes] * (last_rank - len(out))
    return out


def load_env(path: Path | None = None) -> dict[str, str]:
    """Read KEY=VALUE pairs from .env (no external deps). Env vars win."""
    path = path or REPO_ROOT / ".env"
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            key, _, val = line.strip().partition("=")
            if key and not key.startswith("#"):
                out[key] = val
    out.update({k: v for k, v in os.environ.items() if k.startswith("PDGA_")})
    return out


use_season(SEASON)
