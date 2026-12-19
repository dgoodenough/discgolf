"""The season spec: one JSON file per season, roles instead of tournament ids.

`data/seasons/<year>.json` holds every rule the pipeline used to hardcode for
2026 — the points table, the counting caps, the playoff gates, the Cup's
field and seed ladder, how the schedule is built, which side events and
invitationals exist. `config.use_season(year)` loads one and re-exports its
values under the names `config` has always had, so most of the pipeline
reads `config.X` exactly as before (notes/SEASON_ROLLOVER.md §4).

What changed is *how events are found*. The 2026 code found "the first
playoff" by comparing against `TID_GMC`; in 2027 that id does not exist and
the lookup returned None without a word, which is a legitimate in-season state
(it is what "already banked" looked like). `roles()` replaces every such
lookup: it matches each role to a schedule row by class and date order — or,
for the calendar-built seasons, by the calendar's short name — and RAISES if
the schedule does not fit the spec (two playoff rows for two playoff roles, one
Cup). A missing role is a loud error, never a silent None.

Stdlib only: config imports this, and the live loop's gates run without numpy.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

SEASONS_DIR = Path(__file__).resolve().parent.parent / "data" / "seasons"

POINTS_CLASSES = ("elite", "elite_plus", "doubles", "playoff", "major", "jomez")


class SeasonError(ValueError):
    """The schedule does not fit the season spec. Loud by design."""


@dataclass(frozen=True)
class Spec:
    """One season's rules, read-only. `raw` is the JSON as written."""
    year: int
    raw: dict = field(repr=False, hash=False, compare=False)

    # ---------------------------------------------------------- shortcuts
    @property
    def status(self) -> str:
        return self.raw.get("status", "assumed")

    @property
    def schedule(self) -> dict:
        return self.raw["schedule"]

    @property
    def points(self) -> dict:
        return self.raw["points"]

    @property
    def postseason(self) -> dict:
        return self.raw["postseason"]

    @property
    def playoffs(self) -> list[dict]:
        return self.postseason["playoffs"]

    @property
    def championship(self) -> dict:
        return self.postseason["championship"]

    @property
    def events(self) -> dict:
        return self.raw.get("events") or {}

    @property
    def invitationals(self) -> list[dict]:
        return self.raw.get("invitationals") or []

    @property
    def mode(self) -> str:
        return self.schedule["mode"]

    def playoff(self, role: str) -> dict:
        for p in self.playoffs:
            if p["role"] == role:
                return p
        raise SeasonError(f"{self.year}: no playoff role {role!r} in the season spec")

    def cut(self, division: str) -> int:
        return int(self.championship["standings_cut"][division])

    def field_size(self, division: str) -> int:
        return int(self.championship["field_size"][division])

    def placeholder(self, tid: int) -> bool:
        """A synthetic id standing in for an event the PDGA has not created.

        Never fetched from PDGA (live_api guards on it), never banked."""
        rng = self.schedule.get("placeholder_ids")
        return bool(rng) and rng[0] <= int(tid) < rng[1]

    def assumptions(self) -> list[dict]:
        """Every block marked `status: assumed`, for meta and the page."""
        out = []

        def walk(node, path):
            if isinstance(node, dict):
                if node.get("status") == "assumed" and "why" in node:
                    out.append({"what": ".".join(path), "why": node["why"]})
                for k, v in node.items():
                    walk(v, path + [k])
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    walk(v, path + [str(v.get("role") or v.get("key") or i)
                                    if isinstance(v, dict) else str(i)])

        walk(self.raw, [])
        return out


@lru_cache(maxsize=None)
def load(year: int) -> Spec:
    path = SEASONS_DIR / f"{year}.json"
    if not path.exists():
        raise SeasonError(f"no season spec for {year} ({path})")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if int(raw["season"]) != int(year):
        raise SeasonError(f"{path} says season {raw['season']}, expected {year}")
    return Spec(year=int(year), raw=raw)


def current() -> Spec:
    from . import config
    return load(config.SEASON)


# ------------------------------------------------------------------ roles

@dataclass
class Roles:
    """Schedule rows by role, for one season's schedule.

    `playoffs` is in spec order (playoff1, playoff2, ...), each the full
    schedule row. `championship` is the Cup row. Single-event roles the
    model needs by name (`doubles`, `worlds`, invitationals) are in `events`,
    None where the schedule has no such row.
    """
    playoffs: list[dict]
    championship: dict | None
    events: dict[str, dict | None]
    spec: Spec | None = None

    def playoff_tid(self, role: str) -> int | None:
        for spec_row, row in zip((self.spec or current()).playoffs, self.playoffs):
            if spec_row["role"] == role:
                return row["tournament_id"]
        return None

    def role_of(self, tid: int) -> str | None:
        for spec_row, row in zip((self.spec or current()).playoffs, self.playoffs):
            if row["tournament_id"] == tid:
                return spec_row["role"]
        return None


def _match(rows: list[dict], m: dict) -> list[dict]:
    """Rows a role's `match` block selects, in date order."""
    out = []
    for r in rows:
        if "cls" in m and r.get("cls") != m["cls"]:
            continue
        if "short" in m and (r.get("short_name") or "") != m["short"]:
            continue
        if "division" in m and not r.get(m["division"].lower()):
            continue
        out.append(r)
    return sorted(out, key=lambda r: (r["start_date"], r["tournament_id"]))


def roles(sched: list[dict], spec: Spec | None = None) -> Roles:
    """Resolve every role against a points schedule, or raise SeasonError.

    The playoffs are the schedule's `playoff`-class rows in date order, and
    there must be exactly as many as the spec has playoff roles: a season
    whose schedule carries a third playoff, or has lost one, is a season the
    postseason engine would silently model wrong. Same for the Cup (at most
    one; none is allowed only for an empty schedule).
    """
    spec = spec or current()
    po_rows = _match(sched, {"cls": "playoff"})
    if sched and len(po_rows) != len(spec.playoffs):
        raise SeasonError(
            f"{spec.year}: the schedule has {len(po_rows)} playoff-class event(s) "
            f"({', '.join(r['name'] for r in po_rows) or 'none'}) but the season spec "
            f"has {len(spec.playoffs)} playoff role(s) — fix data/seasons/{spec.year}.json "
            "or the schedule's classes")
    for p, r in zip(spec.playoffs, po_rows):
        want = p.get("short_name")
        if want and r.get("short_name") and r["short_name"] != want:
            raise SeasonError(
                f"{spec.year}: {p['role']} is expected to be {want!r} but the schedule's "
                f"playoff #{spec.playoffs.index(p) + 1} is {r['short_name']!r}")
    cups = _match(sched, {"cls": "championship"})
    if len(cups) > 1:
        raise SeasonError(f"{spec.year}: {len(cups)} championship rows in the schedule")
    if sched and not cups:
        raise SeasonError(f"{spec.year}: the schedule has no championship (Powerball Cup) row")

    events: dict[str, dict | None] = {}
    dbl = _match(sched, {"cls": "doubles"})
    if len(dbl) > 1:
        raise SeasonError(f"{spec.year}: {len(dbl)} doubles rows in the schedule")
    events["doubles"] = dbl[0] if dbl else None
    worlds = spec.events.get("worlds") or {}
    events["worlds"] = _single(sched, worlds, "worlds", spec)
    for inv in spec.invitationals:
        if inv.get("points_event"):
            events[inv["key"]] = _single(sched, inv.get("match") or {}, inv["key"], spec)
    return Roles(playoffs=po_rows, championship=cups[0] if cups else None, events=events,
                 spec=spec)


def _single(sched: list[dict], m: dict, name: str, spec: Spec) -> dict | None:
    """The one row a by-id or by-match role names; None when absent."""
    if m.get("tid"):
        return next((r for r in sched if r["tournament_id"] == int(m["tid"])), None)
    keys = {k: v for k, v in m.items() if k in ("cls", "short", "division")}
    if not keys:
        return None
    found = _match(sched, keys)
    if len(found) > 1:
        raise SeasonError(f"{spec.year}: role {name!r} matches {len(found)} schedule rows")
    return found[0] if found else None


def schedule_roles() -> Roles:
    """roles() over the schedule on disk."""
    from . import schedule
    return roles(schedule.load())
