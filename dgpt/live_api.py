"""Results fetcher using PDGA's public live-scoring API (no auth required).

live_results_fetch_event gives divisions + final round number; the final
round's scores carry RunningPlace = finishing place. Requests are throttled
and completed-event responses are cached to disk since they never change.
"""
from __future__ import annotations

import json
import re
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from . import config

BASE = "https://www.pdga.com/apps/tournament/live-api"
UA = {"User-Agent": config.USER_AGENT}
LIVE_CACHE = config.CACHE_DIR / "live"
RESULTS_CACHE = config.CACHE_DIR / "results"

# Flight recorder: a rolling archive of raw API responses in the results cache
# (persisted across CI runs by actions/cache, gitignored locally). Every
# one-shot probe workflow this season existed because the payload that caused
# a wrong number was gone by the time it was investigated — this keeps the
# recent history of each sheet so a bad number can be replayed locally
# (tests/fixtures/capture.py is the tool for promoting one to a fixture).
# Snapshots are written only when a sheet's content actually changed; the
# newest FLIGHT_KEEP versions per sheet are retained.
FLIGHT_DIR = config.CACHE_DIR / "flight"
FLIGHT_KEEP = 48


def _flight_name(url: str) -> str | None:
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    tid = (q.get("TournID") or ["x"])[0]
    if "live_results_fetch_round" in url:
        return f"round_{tid}_{(q.get('Division') or ['x'])[0]}_{(q.get('Round') or ['x'])[0]}"
    if "live_results_fetch_event" in url:
        return f"event_{tid}"
    return None


def _record_flight(url: str, data: dict) -> None:
    """Archive one raw response. Must never break a fetch: best-effort only."""
    name = _flight_name(url)
    if name is None or os.environ.get("DGPT_FLIGHT_OFF"):
        return
    try:
        payload = json.dumps(data, separators=(",", ":"))
        FLIGHT_DIR.mkdir(parents=True, exist_ok=True)
        snaps = sorted(FLIGHT_DIR.glob(f"{name}.*.json"))
        if snaps and snaps[-1].read_text(encoding="utf-8") == payload:
            return  # unchanged since the newest snapshot
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        (FLIGHT_DIR / f"{name}.{stamp}.json").write_text(payload, encoding="utf-8")
        for old in snaps[: max(len(snaps) + 1 - FLIGHT_KEEP, 0)]:
            old.unlink()
    except OSError:
        pass

# PDGA marks a withdrawal with the sentinel 999. It is documented by
# observation in GrandTotal — but it also lands in the per-round score fields,
# and nothing here was reading it there. That is how Sander Bahnerth reached
# the model at +981 through Pro Worlds R4 (999 for the round he left, on top
# of -18 of real golf) on 2026-08-29: a certain last place, dragging every
# other projection at the event with it, caught only because it tripped the
# publish-gate bounds check. Read the marker wherever it appears.
WD_SENTINEL = 999.0
# And, because the next sentinel PDGA invents will not be 999 either, a to-par
# too large to be golf is read the same way.
#
# The bound has to clear the worst REAL round there is, and that is much worse
# than it sounds: a player who does not appear takes par+4 on every hole they
# miss, so a no-show round scores exactly +72 and a player who starts, blows up
# and leaves can pass it. Those are not withdrawals — the penalties are the
# score, and the player often comes back. Sarah Hokum led the world
# championship into a car accident on the way to a round, missed the opening
# holes, played on, and lost the title to Paige Pierce by the penalty strokes.
# Dropping her would have erased the single most consequential thing at that
# tournament, so this sits at nearly three times a no-show round: its only job
# is catching sentinels, and being generous costs nothing (999 is caught
# exactly, above, whatever this is set to).
MAX_TO_PAR_PER_ROUND = 200.0


def _num(v) -> float | None:
    """A payload number in whatever shape PDGA sent it: int, float, or str."""
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _wd_total(grand_total) -> bool:
    """GrandTotal is a STROKE total, so only the exact sentinel means withdrawn.

    Compared numerically, not as a string: 999, "999" and 999.0 are the same
    withdrawal, and `str(x) == "999"` only ever matched the first two.
    """
    return _num(grand_total) == WD_SENTINEL


def _wd_to_par(value, rounds: int = 1) -> bool:
    """True when a to-par field carries a marker rather than a score."""
    n = _num(value)
    if n is None:
        return False
    return abs(n) == WD_SENTINEL or abs(n) >= MAX_TO_PAR_PER_ROUND * max(rounds, 1)


def _withdrawn(s: dict, played_rounds: int) -> bool:
    """A row carrying the withdrawal marker in any of the three fields that
    can hold it: GrandTotal (a stroke total), RoundtoPar (one round), ToPar
    (the running total, `played_rounds` rounds deep)."""
    return (_wd_total(s.get("GrandTotal"))
            or _wd_to_par(s.get("RoundtoPar"))
            or _wd_to_par(s.get("ToPar"), played_rounds))


_MIN_INTERVAL = 0.5  # be polite: max ~2 req/s
_last_request = 0.0
# per-process memo: registration/live lookups hit the same round-1 URLs from
# several places in one refresh (fields, roster, doubles) — fetch each once.
# A refresh is a fresh process, so this never serves stale data across runs.
_memo: dict[str, dict] = {}


_TOURN_ID = re.compile(r"TournID=(\d+)")


def _placeholder_url(url: str) -> bool:
    m = _TOURN_ID.search(url)
    return bool(m) and config.is_placeholder(int(m.group(1)))


def _get(url: str, cache_file: Path | None = None) -> dict:
    global _last_request
    if _placeholder_url(url):
        # A synthetic id for an event the PDGA has not created (the season
        # spec's placeholder_ids): there is nothing to ask, so it reads
        # exactly like an event live scoring does not have yet.
        raise urllib.error.HTTPError(url, 404, "placeholder id, never fetched", None, None)
    if cache_file and cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    if url in _memo:
        return _memo[url]
    for backoff in (0, 5, 15, 45):
        if backoff:
            time.sleep(backoff)
        wait = _MIN_INTERVAL - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                continue
            raise
    else:
        raise RuntimeError(f"still rate-limited after retries: {url}")
    _record_flight(url, data)
    if cache_file:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(data), encoding="utf-8")
    _memo[url] = data
    return data


def _body(envelope: dict) -> dict:
    """The `data` body of a live-API response, normalized to an object.

    PDGA serializes an EMPTY payload as a JSON list — `"data": []` — because
    the PHP array behind it has no keys to make it an object. Pro Worlds 2026
    was staged for live scoring with its round sheets still empty, so the
    moment its start date opened the live window every caller doing
    `.get("scores")` died with `'list' object has no attribute 'get'`. That is
    livecheck, which crashed on all three loop iterations, failed the run, and
    left the site serving Sunday's numbers a day before round 1 (2026-08-26).
    Sixth live-API shape variant this season; see notes/HARDENING.md item 1.

    A NON-empty list is read as the rows themselves rather than discarded, so
    this can never quietly empty a sheet that really does carry scores.
    """
    data = envelope.get("data") if isinstance(envelope, dict) else None
    if isinstance(data, dict):
        return data
    if isinstance(data, list) and data:
        # A POOLED event answers with a list of per-pool round bodies, each the
        # same object `data` is at a single-pool event. Pro Worlds splits its
        # ~200 MPO players across two courses, so both round sheets came back
        # as two bodies and the old branch here wrapped them as if the bodies
        # themselves were score rows — no PDGANum on any of them, so live_field
        # dropped the lot and the field read as dark for a day and a half.
        #
        # Pools are a course-assignment device, not a separate competition:
        # one leaderboard, and PDGA repools on standing once both pools have
        # played both courses. Nothing downstream needs to know they existed,
        # so merge the rows and hand back one sheet. Safe across courses
        # because live_field sums per-round RoundtoPar, which is layout-local,
        # rather than ToPar, which is not.
        sheets = [d for d in data if isinstance(d, dict) and "scores" in d]
        if sheets:
            merged = dict(sheets[0])
            merged["scores"] = [r for sheet in sheets for r in (sheet.get("scores") or [])]
            return merged
        return {"scores": data}
    return {}


def fetch_event(tournament_id: int, *, cache: bool = False) -> dict:
    cf = LIVE_CACHE / f"event_{tournament_id}.json" if cache else None
    return _body(_get(f"{BASE}/live_results_fetch_event?TournID={tournament_id}", cf))


def fetch_round(tournament_id: int, division: str, round_num: int, *, cache: bool = False) -> dict:
    cf = LIVE_CACHE / f"round_{tournament_id}_{division}_{round_num}.json" if cache else None
    url = f"{BASE}/live_results_fetch_round?TournID={tournament_id}&Division={division}&Round={round_num}"
    return _body(_get(url, cf))


def _day_span(event: dict) -> int | None:
    """How many days the event runs, or None if the payload doesn't say.

    An upper bound on rounds played: no 2026 DGPT event plays two rounds in a
    day, so a 3-day event plays at most 3.
    """
    start, end = event.get("StartDate"), event.get("EndDate")
    if not start or not end:
        return None
    try:
        return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    except ValueError:
        return None


def _real_rounds(event: dict, latest: int | None = None) -> list[int]:
    """The ids of rounds the field actually plays, in order (no playoff).

    `latest` bounds the list to sheets that exist; omit it for the full plan.
    """
    if latest is None:
        listed = [int(k) for k in (event.get("RoundsList") or {}) if str(k).isdigit()]
        # not an arbitrary large number: _round_plan's no-RoundsList fallback
        # builds range(1, latest + 1), so an unbounded value allocates it
        latest = max(listed) if listed else int(event.get("FinalRound") or event.get("Rounds") or 1)
    ids, n = _round_plan(event, int(latest))
    return ids[:n]


def _label(entry: dict) -> str:
    """A RoundsList entry's label ("Round 3", "Finals", "Playoff", "* adv")."""
    return " ".join(str(entry.get(k) or "") for k in ("Label", "LabelAbbreviated")).strip()


def _division(event: dict, division: str) -> dict | None:
    """The event payload's entry for one division, or None if PDGA lists none."""
    return next((d for d in (event.get("Divisions") or []) if d["Division"] == division), None)


def _fetch_sheets(tournament_id: int, division: str, sheet_ids: list[int],
                  latest: int) -> list[tuple[int, int, dict]]:
    """(position in the round plan, round id, sheet body) for each sheet id.

    An earlier sheet that 404s or errors is skipped (a restructured schedule
    can leave a gap); the LATEST sheet failing is fatal, because without it
    there is no current standing to report. The position counts skipped
    sheets too, so it stays the round's place in the plan.
    """
    out: list[tuple[int, int, dict]] = []
    for pos, rnd in enumerate(sheet_ids, 1):
        try:
            out.append((pos, rnd, fetch_round(tournament_id, division, rnd)))
        except urllib.error.HTTPError:
            if rnd == latest:
                raise
    return out


def _is_playoff(entry: dict, rid: int, final: int | None) -> bool:
    """Is this RoundsList entry a sudden-death playoff rather than a round?

    Prefers PDGA's own label ("Playoff" / "P", vs "Round 3" or "Finals").
    Where an entry carries no label at all, falls back to the position of
    FinalRound, which points at the last real round — anything listed beyond
    it is a playoff.
    """
    label = _label(entry)
    if label:
        return "playoff" in label.lower()
    return final is not None and rid > final


def _is_advantage(entry: dict) -> bool:
    """Is this RoundsList entry the Powerball Cup's starting-strokes "round"?

    The Cup seeds the field with a head start (config.CUP_START_STROKES), and
    PDGA Live carries it as a fake round labelled "* adv": no holes, just each
    player's advantage as their score. It is not a round — counting it would
    hand everyone a phantom 18 holes, and on a four-day event the day-span cap
    in _round_plan would then drop the real final round to make room — but its
    strokes ARE part of the score the sheet ranks on (see live_field `adv`).
    Matched on the label: "adv", or the leading "*" PDGA uses for it.
    """
    label = _label(entry)
    return label.startswith("*") or "adv" in label.lower()


def _adv_rounds(event: dict) -> list[int]:
    """Ids of the starting-strokes pseudo-rounds (see _is_advantage), if any."""
    rounds_list = event.get("RoundsList") or {}
    return sorted(int(k) for k, v in rounds_list.items()
                  if str(k).isdigit() and _is_advantage(v or {}))


def _round_plan(event: dict, latest: int) -> tuple[list[int], int]:
    """(sheet ids to read, number of rounds the field plays).

    "FinalRound" is NOT a round count — where an event has a round PDGA labels
    "Finals", it is that round's ID. Ledgestone 2026 reports FinalRound=12 with
    RoundsList {1, 2, 3, 12: "Finals"}. Treating 12 as a count told the
    remaining-holes model everyone had ~11 rounds left, which inflates the
    projected spread enormously and flattens the live win odds (caught by the
    rem bounds invariant, 2026-07-30).

    Nor is the "Finals" round a top-card shootout to be excluded: at Ledgestone
    its sheet carries the full field (156 MPO / 55 FPO rows) over 18 holes on
    its own layout — it is simply the fourth round, numbered oddly. Ledgestone
    is a four-round event. "Rounds" is no good either, since it reports 3 there
    (numbered rounds only).

    But a sudden-death PLAYOFF is listed in RoundsList too, and it is not a
    round: at USWDGC 2026 id 13 ("Playoff") is a one-row sheet over 8 holes,
    and PDGA does not fold its strokes into anyone's ToPar. Counting every
    listed id therefore handed the whole field a phantom round — a 3-round
    event with a playoff listed read "rem 4.0" for everyone before a disc was
    thrown (DGPT Discmania Challenge, 2026-08-07), inflating the projected
    spread and flattening the live win odds exactly the way the FinalRound bug
    above did. It slips past the rem bounds invariant because 4 rounds is a
    perfectly legal number.

    So: every listed round counts, except a playoff. PDGA labels it, and
    "FinalRound" independently points at the last real round (12 at USWDGC,
    with the playoff at 13) — we use the label where there is one and the
    FinalRound bound for payloads that carry no labels.

    Backstop for both: a tournament cannot play more rounds than it has days.
    The date span is the one number PDGA cannot get creative with, and it
    matches every 2026 event (3-day elites play 3, 4-day majors and DGPT+
    play 4; Worlds runs 4 rounds over 5 days, so this only ever caps). When
    the span says fewer rounds than the list does, the extra ids are not
    rounds whatever they are labelled, and the last ones listed go first.

    Caveat for a future variant: a genuine 9-hole Final 9 would be counted as a
    whole round here, overstating rem by half a round for the players in it.
    No 2026 event does that — every listed round has been a full 18 — and the
    hole counts needed to do better only exist on sheets already published.

    Iterating the listed ids rather than 1..latest also stops us requesting the
    nonexistent rounds 4-11 on every refresh, and keeps the playoff sheet out
    of the score accumulation entirely.
    """
    rounds_list = event.get("RoundsList") or {}
    ids = sorted(int(k) for k in rounds_list if str(k).isdigit())
    if not ids:  # older/degraded payloads: fall back to a contiguous range
        n = event.get("Rounds") or latest
        ids = list(range(1, max(int(n), int(latest)) + 1))
    else:
        final = event.get("FinalRound")
        final = int(final) if final else None
        entry = lambda i: rounds_list.get(str(i)) or rounds_list.get(i) or {}  # noqa: E731
        ids = [
            i for i in ids
            if not _is_playoff(entry(i), i, final) and not _is_advantage(entry(i))
        ]
    span = _day_span(event)
    if span and len(ids) > span:
        ids = ids[:span]
    return [i for i in ids if i <= latest], len(ids)


def event_rounds(tournament_id: int) -> int | None:
    """How many rounds the field plays, per PDGA, or None if it cannot say.

    The per-class constant in simulate.ROUNDS is an assumption; this is the
    event's own answer, derived from the same round plan live_field already
    uses for `rem`. They disagreed at Pro Worlds — RoundsList {1,2,3,4,12}
    over five days is five rounds (four numbered plus a Finals, the shape
    Ledgestone established), while ROUNDS["major"] said four — which meant the
    remaining-holes model and the pre-event projection were measuring the same
    event against different lengths.

    None for an event PDGA has not staged, which is most of the calendar most
    of the time; the caller keeps its constant then.
    """
    try:
        n = len(_real_rounds(fetch_event(tournament_id)))
    except Exception:  # noqa: BLE001 - an unstaged event is not an error
        return None
    return n or None


def event_complete(tournament_id: int, divisions: tuple[str, ...] = ("MPO", "FPO")) -> bool:
    """True once every (non-withdrawn) player in each relevant division has a
    final-round score — so the event can be banked into the standings the
    moment it finishes rather than waiting for the date to pass. Conservative:
    if it can't confirm, returns False and the date-based fallback applies.

    The event-level "HighestCompletedRound" is unreliable here (it advances
    when the fastest division finishes, while another may still be on course),
    so we check each division's final round directly.

    "Final round" means the last round the field plays, from the round plan —
    NOT raw FinalRound, which can point at a sudden-death playoff. Reading a
    playoff sheet here confirms completion off one or two rows.
    """
    event = fetch_event(tournament_id)
    rounds = _real_rounds(event)
    final = rounds[-1] if rounds else None
    if not final:
        return False
    present = {d["Division"] for d in (event.get("Divisions") or [])}
    # Skipping a division PDGA doesn't carry is right for USWDGC (no MPO), but
    # if NONE of them are there we have confirmed nothing at all and the loop
    # below would fall through to "complete" — banking an event off an empty
    # payload, which is how the Discmania Challenge banked zero finishers.
    if not present & set(divisions):
        return False
    for div in divisions:
        if div not in present:
            continue
        d = _division(event, div)
        if (d.get("LatestRound") or 0) < final:
            return False  # not on the final round yet
        scores = fetch_round(tournament_id, div, final).get("scores") or []
        if not scores:
            return False
        for s in scores:
            if s.get("HasRoundScore") or _wd_total(s.get("GrandTotal")):
                continue  # finished, or withdrawn
            if (s.get("Played") or 0) > 0:
                return False  # mid-round — still on the course
            # No score and no holes played is two different situations, and
            # they were being conflated: a player who is not in this round
            # (a finals non-qualifier — USWDGC's finals sheet lists 33 of them
            # with TeeTime "" and HasGroupAssignment 0), or a player whose
            # round simply has not started yet. PDGA publishes the final
            # round's sheet with tee times assigned the night before, so
            # treating both as "ignore" declared the event finished hours
            # before anyone teed off — which banked the Discmania Challenge
            # with zero finishers and made it vanish (2026-08-09).
            #
            # An upcoming tee time means the tournament is not done.
            if s.get("TeeTime") or s.get("HasGroupAssignment"):
                return False
        # A tie for first is not a result: a playoff settles it, and the
        # sheet's RunningPlace moves once it has. Usually that is minutes
        # after the last putt, but the 2026 MVP Open pre-authorized a MONDAY
        # playoff — and banking the tie on Sunday night would pay both
        # players the averaged 1st/2nd points and freeze that into the
        # results cache before the playoff was thrown. The calendar is still
        # the backstop for a tie that is never broken on the sheet.
        leaders = [s for s in scores
                   if s.get("RunningPlace") == 1 and not _wd_total(s.get("GrandTotal"))]
        if len(leaders) > 1:
            return False
    return True


def doubles_teams(tournament_id: int, division: str) -> dict[int, dict]:
    """Team pairings for the doubles championship: {pdga: {partner, partner_name}}.

    Prefers PDGA Live's team fields (authoritative once the event is staged
    for live scoring); until those populate, parses the Disc Golf Scene
    registration page, which lists teams as they register. Both sources are
    fetched fresh on every refresh, so new teams appear automatically.
    Players registered without a listed partner are omitted (the sim pairs
    them with a field-average partner).
    """
    import re

    out: dict[int, dict] = {}

    # 1) PDGA Live (empty until event week, then authoritative)
    try:
        scores = fetch_round(tournament_id, division, 1).get("scores") or []
        for s in scores:
            mates = s.get("Teammates") or []
            me = s.get("PDGANum")
            for m in mates:
                mp = m.get("PDGANum") if isinstance(m, dict) else None
                if me and mp and mp != me:
                    out[me] = {"partner": mp, "partner_name": m.get("Name")}
        if out:
            return out
    except Exception:
        pass

    # 2) DGS registration page fallback — only where the season spec knows
    # this season's page (2027: not yet). Reading 2026's page for a 2027
    # event would pay 2026's partners (audit #7).
    if not config.DOUBLES_REG_URL:
        return out
    try:
        req = urllib.request.Request(config.DOUBLES_REG_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode("utf-8", "replace")
    except Exception:
        return out
    i = raw.find(f'id="tournament-registration-players-{division}"')
    if i < 0:
        return out
    j = raw.find('id="tournament-registration-players-', i + 10)
    seg = raw[i: j if j > 0 else len(raw)]

    team: list[tuple[int, str]] = []
    for row in re.findall(r"<tr[^>]*>.*?</tr>", seg, re.S):
        if 'class="team-name"' in row:  # first member row starts a team
            team = []
        m = re.search(r'profile/\d+">([^<]+)</a>.*?pdga\.com/player/(\d+)', row, re.S)
        if not m:
            m = re.search(r"<td>([^<]+?)\s*</td>\s*<td><a[^>]*pdga\.com/player/(\d+)", row, re.S)
        if m:
            team.append((int(m.group(2)), m.group(1).strip()))
        if len(team) == 2:
            (a, an), (b, bn) = team
            out[a] = {"partner": b, "partner_name": bn}
            out[b] = {"partner": a, "partner_name": an}
            team = []
    return out


def registered_roster(tournament_id: int, division: str) -> dict[int, dict]:
    """Name + rating for everyone on an event's registration list (PDGA Live
    preloads rosters well before play). Used to give first-start players a
    row before their debut event.

    Falls back to the public event page when live scoring carries no roster,
    the same two-source order registration_list already uses for the playoffs.
    Pro Worlds needed it: the round-1 sheet held 208 MPO / 92 FPO entrants for
    a week, then went empty when the TD re-staged the event for live scoring
    (2026-08-26). Reading that as "no field" put the whole roster back on
    participation rates on the morning of the event — a 114-player smear where
    nobody was excluded and nobody was certain — and dropped the 71 entrants
    with no standings row off the site entirely.

    Page entries carry no name or rating, and no division: callers already
    scope by division (play_probabilities iterates a division roster,
    _build_roster requires a division rating), so an entrant from the other
    division simply never matches.
    """
    return (_live_roster(tournament_id, division)
            or {p: {"name": None, "rating": None}
                for p in page_registrants(tournament_id)}
            or known_field(tournament_id, division))


KNOWN_FIELDS = config.DATA_DIR / "known_fields.json"
_known_memo: dict | None = None


def known_field(tournament_id: int, division: str) -> dict[int, dict]:
    """Last-known-good roster for an event, when both live sources are dark.

    Pro Worlds 2026 lost its staged roster on the morning of the tournament and
    the event page carries no signup list once play has started, so the model
    fell back to participation rates for the biggest event of the season: a
    114-player smear with nobody excluded and nobody certain, and the 71
    entrants with no standings row dropped off the site entirely.

    Deliberately the LAST tier, not an override. A manual entry in
    data/overrides/fields.csv outranks the published list on purpose — the
    reason to write one is that the list is wrong — but this file exists for
    the opposite case, where the list is merely missing. Ranking it below both
    live sources is what makes it safe to leave in place: PDGA republishing
    the roster silently retires it, with no stale pin to remember to delete.

    Carries name and rating so _build_roster can rebuild the rows of entrants
    who have no standings line of their own.
    """
    global _known_memo
    if _known_memo is None:
        try:
            _known_memo = json.loads(KNOWN_FIELDS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _known_memo = {}
    entries = (_known_memo.get(str(tournament_id)) or {}).get(division) or []
    return {int(e["pdga"]): {"name": e.get("name"), "rating": e.get("rating")}
            for e in entries}


def _live_roster(tournament_id: int, division: str) -> dict[int, dict]:
    """PDGA Live's own roster: empty until a TD stages the event, and empty
    again if they re-stage it. Kept separate from registered_roster because
    registration_list reads THIS one — a page list is explicitly not the final
    field ("real but still growing"), and letting the fallback reach
    registration_list would return one as staged=True and close a playoff
    field the moment its waves opened.
    """
    try:
        scores = fetch_round(tournament_id, division, 1).get("scores") or []
    except (urllib.error.HTTPError, KeyError):
        return {}
    return {
        s["PDGANum"]: {"name": s.get("Name"), "rating": s.get("Rating")}
        for s in scores
        if s.get("PDGANum")
    }


# --------------------------------------------------- public signup lists

EVENT_PAGE = "https://www.pdga.com/tour/event/{tid}"
# A page with a signup list says so; without this marker a parse would be
# reading some other page (a 404 shell, a redirect, a markup rewrite).
PAGE_MARKERS = ("Registered Players", "registered-players", "Registration is")
MIN_PAGE_REGISTRANTS = 8
_page_memo: dict[int, frozenset[int]] = {}


def _fetch_page(url: str) -> str:
    """Seam for the one non-API fetch: PDGA's public event page."""
    req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def page_registrants(tournament_id: int) -> frozenset[int]:
    """PDGA numbers linked from an event page's public signup list.

    Division-blind on purpose. The page lists every division at once, and
    every caller intersects the result with a division roster, which is
    already division-exclusive — an FPO entrant simply has no MPO row to
    match against. Splitting the page by division would mean guessing at
    per-division markup for no gain.

    Guarded twice, because a silent mis-parse here would invent a field: the
    page must carry a registration marker, and must yield at least
    MIN_PAGE_REGISTRANTS players. A page that links only its TD, or whose
    markup moved, reads as "no list" and the caller falls back.

    This is the source for the qualification-gated events (the playoffs and
    the Worlds play-in), whose signups are public months before a TD stages
    them for live scoring — which is the only thing PDGA Live knows about.
    """
    import re

    if tournament_id in _page_memo:
        return _page_memo[tournament_id]
    found: frozenset[int] = frozenset()
    if config.is_placeholder(tournament_id):   # no PDGA page to read
        _page_memo[tournament_id] = found
        return found
    try:
        raw = _fetch_page(EVENT_PAGE.format(tid=tournament_id))
        if any(m in raw for m in PAGE_MARKERS):
            nums = {int(m) for m in re.findall(r'href="[^"]*/player/(\d+)', raw)}
            if len(nums) >= MIN_PAGE_REGISTRANTS:
                found = frozenset(nums)
    except Exception:  # noqa: BLE001 - a signup list is never worth a failed refresh
        pass
    _page_memo[tournament_id] = found
    return found


def registration_list(tournament_id: int, division: str) -> tuple[dict[int, dict], bool] | None:
    """Everyone signed up for an event, and whether that list is the final field.

    Returns ({pdga_number: {name, rating}}, staged). PDGA Live first —
    structured, cached, division-scoped, and what every other field read in
    the pipeline uses; a TD only stages an event there once the field is set,
    so staged=True means "this IS the field", the same trust the rest of the
    pipeline already places in it.

    Until then, a qualification-gated event (the playoffs, the Worlds play-in)
    publishes its signups on the PDGA event page months ahead. That list is
    real but still growing, so staged=False: callers keep whatever other route
    into the field they were modelling. Page entries carry no name or rating —
    and no division, so callers must scope them themselves.

    None means neither source published a list, which is distinct from an
    empty one: it is the signal to keep the pre-signup assumption entirely.
    """
    roster = _live_roster(tournament_id, division)
    if roster:
        return roster, True
    nums = page_registrants(tournament_id)
    return ({p: {"name": None, "rating": None} for p in nums}, False) if nums else None


def live_field(tournament_id: int, division: str) -> dict[int, dict] | None:
    """Current standing of an in-progress event, for the remaining-holes model.

    Returns {pdga_number: {name, rating, cur (to-par), rem (rounds left)}} for
    every player in the field (excluding withdrawals), or None if the round
    isn't loaded yet (fall back to the from-scratch simulation).

    Registered players who have not teed off in round 1 yet carry a null ToPar
    in PDGA Live but are still in the field — they must be seeded from scratch
    (even par, all rounds remaining). Dropping them would collapse an early-
    morning field to the handful already on the course and hand those few the
    whole win-probability mass. The DGPT has no cut in regular rounds, so a
    null total in a later round means not-in-round (withdrawn) rather than
    not-started, and we leave those out.
    """
    from . import lies   # reads the archive's modules, which read this one

    event = fetch_event(tournament_id)
    div = _division(event, division)
    if div is None:
        return None
    latest = div.get("LatestRound")
    if not latest:
        return None
    sheet_ids, total_rounds = _round_plan(event, latest)
    if not total_rounds:
        return None

    # Accumulate each player's state across ALL round sheets 1..latest rather
    # than reading the latest sheet alone. Weather suspensions leave players
    # mid-round or a full round behind while the event's sheet pointer
    # advances (USWDGC 2026: 38 players suspended mid-R1 — the co-leader
    # among them — while LatestRound moved to 2); judging by the latest sheet
    # dropped them all as withdrawn. A player leaves the field only on the
    # explicit withdrawal marker (GrandTotal 999) or by never having played
    # once the event is past its first round.
    #
    # Score source: SUM the per-round "RoundtoPar" across sheets. The
    # round-total "ToPar" cannot be summed and is not comparable between
    # sheets — at multi-layout events each round's sheet reports it against
    # that round's par, so the same player reads differently on each sheet
    # (Jomez Champions Landing 2026: Buhr's sheets said -16 / -11 / -10 while
    # his actual rounds were -6 / -1 / -3). Preferring ToPar therefore latched
    # a value from the wrong layout and inverted the leaderboard — the model
    # had the runner-up winning. RoundtoPar is per-round and layout-local, so
    # summing it reconstructs the true total exactly (Buhr -10 = 1st,
    # Orum -8 = 2nd, matching the field's RunningPlace), and it is live
    # mid-round (it counts only holes played so far).
    #
    # ToPar is used only as a fallback for a round that reports no
    # RoundtoPar at all, and only for the current round, where it is the
    # running total on the sheet being played.
    #
    # Round LENGTH comes from the sheet too. A weather-shortened round is
    # played on a shorter layout (the 2026 MVP Open had 13- and 9-hole final
    # rounds on standby), and measuring what is left against a fixed 18 hands
    # every chaser golf that will never be played: the leader's odds read low
    # until the last putt. A published sheet's rows carry their layout's
    # `Holes`; a round with no sheet yet is assumed to be a full 18.
    state: dict[int, dict] = {}
    sheet_len: dict[int, int] = {}      # sheet id -> the round's usual hole count
    for played_rounds, rnd, sheet in _fetch_sheets(tournament_id, division, sheet_ids, latest):
        scores = sheet.get("scores") or []
        sheet_len[rnd] = _round_length(scores)
        for s in scores:
            pdga = s.get("PDGANum")
            if not pdga:
                continue
            rec = state.setdefault(pdga, {"name": None, "rating": None, "cur": None,
                                          "holes": 0, "wd": False, "place": None,
                                          "len": {}, "lie": None})
            rec["len"][rnd] = _row_length(s, sheet_len[rnd])
            rec["name"] = s.get("Name") or rec["name"]
            rec["rating"] = s.get("Rating") or rec["rating"]
            # Withdrawal, from any of the three fields that can carry it.
            # `continue` so the marker never reaches the place or the score:
            # a withdrawn player's row on the sheet they left describes a
            # withdrawal, not a standing.
            if _withdrawn(s, played_rounds):
                rec["wd"] = True
                continue
            # the latest sheet carrying a RunningPlace is the current standing.
            # It is the sheet's own authoritative ordering (the same field the
            # invariants check against), so it beats re-deriving a place by
            # sorting on cur — which would tie players who are mid-round with
            # different holes played.
            if s.get("RunningPlace"):
                rec["place"] = int(s["RunningPlace"])
            played = s.get("Played") or (rec["len"][rnd] if s.get("HasRoundScore") else 0)
            active = bool(s.get("HasRoundScore")) or played > 0
            if not active:
                # Not started this round: carry what's accumulated. Their
                # opening tee shot may be on the sheet before any hole is.
                rec["lie"] = lies.read(s, sheet) or rec["lie"]
                continue
            rec["lie"] = lies.read(s, sheet)
            rtp, topar = s.get("RoundtoPar"), s.get("ToPar")
            if rtp is not None:
                rec["cur"] = (rec["cur"] or 0.0) + float(rtp)
                rec["holes"] += played
            elif topar is not None:
                # no per-round score published: fall back to the sheet's total
                rec["cur"] = float(topar)
                rec["holes"] = sum(rec["len"].get(r, sheet_len.get(r, 18))
                                   for r in sheet_ids if r < rnd) + played

    adv = _advantage(tournament_id, division, event)

    out: dict[int, dict] = {}
    for pdga, r in state.items():
        if r["wd"]:
            continue
        cur, holes = r["cur"], r["holes"]
        if cur is None:  # no activity on any sheet
            # Past the first REAL round, not past round id 1: at the Powerball
            # Cup the "* adv" pseudo-round is id 1 and round 1 is id 2, so
            # `latest > 1` read the whole of day one as mid-event and dropped
            # everyone yet to tee off — the top seeds, who go out last, among
            # them (2026-10-15: 20 of 32 MPO in the odds, the leaders absent).
            if len(sheet_ids) > 1:
                continue  # mid-event never-started: not playing (DNS)
            cur, holes = 0.0, 0  # round 1 loaded, not yet teed off: seed from scratch
        # the player's own layout length for every published round, the
        # sheet's for one they have no row on, 18 for a round not yet published
        planned = (sum(r["len"].get(rnd, sheet_len.get(rnd, 18)) for rnd in sheet_ids)
                   + 18 * max(total_rounds - len(sheet_ids), 0))
        out[pdga] = {
            "name": r["name"],
            "rating": r["rating"],
            "cur": float(cur),
            # in rounds of 18 holes: the unit the score model's variance is in
            "rem": max(planned - holes, 0) / 18.0,
            # Holes played, carried explicitly. It cannot be recovered from
            # `rem` downstream: `rem` is measured against this event's real
            # round list, while every consumer's round count is the per-class
            # constant (3, or 4 for a major). Ledgestone plays four rounds as
            # an elite_plus event, so there the two differ by a whole round.
            "thru": int(holes),
            "place": r["place"],   # current standing per the sheet (None pre-tee)
            # Starting strokes from the "* adv" pseudo-round (the Powerball
            # Cup's seed advantage), NOT included in `cur`: cur stays the score
            # over holes actually played, as at every other event. The sheet's
            # own total and RunningPlace are cur + adv.
            "adv": adv.get(pdga, 0.0),
            # Where their disc lies on a hole not scored yet, only when the
            # sheet says so in terms lies.read recognises. No part of `cur` or
            # `thru`; only the projection may use it (ScoreModel.lies).
            **({"lie": r["lie"]} if r["lie"] and planned > holes else {}),
        }
    return out or None


def _advantage(tournament_id: int, division: str, event: dict) -> dict[int, float]:
    """{pdga: starting strokes} from the event's "* adv" sheet(s); {} if none.

    Read off the row's per-round score, falling back to its total — the sheet
    has no holes, so the two can only differ by layout par, which it has none
    of. A sheet that fails to load is skipped rather than fatal: the Cup path
    (sideodds.cup_stats) has its own way of telling whether the strokes are in.
    """
    out: dict[int, float] = {}
    for rid in _adv_rounds(event):
        try:
            scores = fetch_round(tournament_id, division, rid).get("scores") or []
        except Exception:  # noqa: BLE001 - see docstring
            continue
        for s in scores:
            pdga = s.get("PDGANum")
            val = next((_num(s.get(k)) for k in ("RoundtoPar", "ToPar")
                        if _num(s.get(k)) is not None), None)
            if pdga and val is not None:
                out[pdga] = out.get(pdga, 0.0) + val
    return out


def _hole_list(s: dict) -> list:
    """A row's per-hole strokes, one entry per hole ("" = not played yet).

    `HoleScores` is the list form; `Scores` the comma string it mirrors,
    padded out to the widest layout on the sheet.
    """
    hs = s.get("HoleScores")
    if isinstance(hs, list):
        return hs
    raw = s.get("Scores")
    return raw.split(",") if isinstance(raw, str) else []


def _par_list(s: dict, sheet: dict) -> list[float | None]:
    """Par per hole for the layout this row was played on.

    The row's own `Pars` string is layout-local, which matters at an event
    that plays more than one course; the sheet's `holes` table is the
    fallback.
    """
    raw = s.get("Pars")
    if isinstance(raw, str) and raw.strip(","):
        return [_num(v) for v in raw.split(",")]
    holes = sheet.get("holes") or []
    return [_num(h.get("Par")) for h in holes if isinstance(h, dict)]


def _started(s: dict) -> bool:
    return bool(s.get("HasRoundScore")) or (s.get("Played") or 0) > 0


def _done(s: dict) -> bool:
    return bool(s.get("Completed")) or (s.get("Played") or 0) >= (s.get("Holes") or 18)


def _scheduled(s: dict) -> bool:
    """Has a tee time or group for this round (see event_complete)."""
    return bool(s.get("TeeTime") or s.get("HasGroupAssignment") or s.get("TeeStart"))


def counted_standing(tournament_id: int, division: str) -> dict | None:
    """The event's result if it were called off right now.

    When weather ends an event early, the result is not the live leaderboard.
    A round in progress counts only on the holes EVERY player in it has
    completed: a lightning stop that leaves the early cards through 18 and the
    late ones through 9 banks holes 1-9 for everyone and throws the rest away
    (a 2026 DGPT event was scored exactly this way). Taking the intersection
    per round, rather than assuming holes 1..min(played), is what makes it
    right for a shotgun start too, where the cards have played different
    holes and the common set can be empty — in which case the round counts
    for nothing, which is the all-or-nothing case as a special case.

    Complete rounds are scored from `RoundtoPar`, exactly as live_field sums
    them. Partial rounds are scored hole by hole against par from
    `HoleScores`; where a sheet has no per-hole data the partial round
    cannot be scored and is dropped (reported in `basis.unreadable`) rather
    than guessed.

    Returns {"basis": {...}, "players": {pdga: {"cur", "place"}}}, or None
    before anyone has a counted hole. `place` is tied: equal counted
    scores share the better place, which is the input assign_points expects
    for tie-averaged points. A tie for first would really be settled by a
    playoff; the averaged points are the honest answer until it is.
    """
    event = fetch_event(tournament_id)
    div = _division(event, division)
    if div is None or not div.get("LatestRound"):
        return None
    latest = div["LatestRound"]
    sheet_ids, total_rounds = _round_plan(event, latest)
    if not total_rounds:
        return None

    sheets = [(rnd, body) for _, rnd, body in
              _fetch_sheets(tournament_id, division, sheet_ids, latest)]

    # Who is in the event at all: the same rule live_field applies — out on
    # an explicit withdrawal marker, and out if they never played once the
    # event is past its first round.
    wd: set[int] = set()
    active: set[int] = set()
    for played_rounds, (_, sheet) in enumerate(sheets, 1):
        for s in sheet.get("scores") or []:
            pdga = s.get("PDGANum")
            if not pdga:
                continue
            # counted over the sheets actually read, unlike live_field's
            # position in the round plan — kept as it was
            if _withdrawn(s, played_rounds):
                wd.add(pdga)
            elif _started(s):
                active.add(pdga)
    # Round 1 still being played: everyone on its sheet is in the event,
    # teed off or not (live_field seeds them from scratch for the same
    # reason). Leaving the late cards out would let the early ones' holes
    # count, which is exactly what the holes-everyone-completed rule forbids.
    if sheets:
        first = [s for s in sheets[0][1].get("scores") or [] if s.get("PDGANum")]
        if any(_scheduled(s) for s in first):   # a listed no-show is not in it
            first = [s for s in first if _scheduled(s) or _started(s)]
        if not all(_done(s) for s in first if s["PDGANum"] not in wd):
            active |= {s["PDGANum"] for s in first}
    field_ids = active - wd
    if not field_ids:
        return None

    total = {p: 0.0 for p in field_ids}
    made = {p: 0 for p in field_ids}   # counted rounds each player was in
    rounds_complete, partial = 0, None
    unreadable: list[int] = []
    for rnd, sheet in sheets:
        listed = [s for s in sheet.get("scores") or [] if s.get("PDGANum") in field_ids]
        # Only the players scheduled into this round are in it. A finals
        # sheet lists the whole field, the non-qualifiers with no tee time
        # (USWDGC 2026: 33 of 77) — they never play it, so their empty cards
        # must not decide which holes count. A sheet carrying no scheduling
        # marker at all is read as everyone listed being in the round.
        marked = any(_scheduled(s) for s in listed)
        rows = {s["PDGANum"]: s for s in listed
                if not marked or _scheduled(s) or _started(s)}
        if not rows:
            continue
        done = all(_done(s) for s in rows.values())
        if done and all(s.get("RoundtoPar") is not None for s in rows.values()):
            for p, s in rows.items():
                total[p] += float(s["RoundtoPar"])
                made[p] += 1
            rounds_complete += 1
            continue
        # a round in progress: only the holes every player has completed
        holes = {p: _hole_list(s) for p, s in rows.items()}
        if not all(holes.values()):
            if any(_started(s) for s in rows.values()):
                unreadable.append(rnd)
            continue
        width = min(len(h) for h in holes.values())
        common = [i for i in range(width)
                  if all(_num(h[i]) is not None and _num(h[i]) > 0 for h in holes.values())]
        par_ok = True
        add: dict[int, float] = {}
        for p, s in rows.items():
            pars = _par_list(s, sheet)
            if any(i >= len(pars) or pars[i] is None for i in common):
                par_ok = False
                break
            add[p] = sum(_num(holes[p][i]) - pars[i] for i in common)
        if not par_ok:
            unreadable.append(rnd)
            continue
        if common:
            for p, v in add.items():
                total[p] += v
                made[p] += 1
            partial = {"round": rnd, "holes": [i + 1 for i in common]}
    if rounds_complete == 0 and partial is None:
        return None

    # Players who made a cut finish ahead of those who did not, whatever the
    # scores; with no cut (every DGPT regular event) this is plain to-par.
    key = {p: (-made[p], total[p]) for p in field_ids}
    ordered = sorted(field_ids, key=lambda p: key[p])
    players: dict[int, dict] = {}
    for i, p in enumerate(ordered):
        prev = ordered[i - 1] if i else None
        place = players[prev]["place"] if prev is not None and key[prev] == key[p] else i + 1
        players[p] = {"cur": total[p], "place": place}
    return {
        "basis": {
            "total_rounds": total_rounds,
            "rounds_complete": rounds_complete,
            # the round in progress and which of its holes count (1-based)
            "partial_round": partial["round"] if partial else None,
            "partial_holes": partial["holes"] if partial else [],
            "unreadable": unreadable,
        },
        "players": players,
    }


def _row_length(s: dict, default: int = 18) -> int:
    """Holes on the layout this row is playing: `Holes`, else `default`."""
    n = _num(s.get("Holes"))
    return int(n) if n and 0 < n <= 36 else default


def _round_length(scores: list[dict]) -> int:
    """A sheet's usual layout length (most rows'), 18 if none say."""
    from collections import Counter
    counts = Counter(_row_length(s, 0) for s in scores)
    counts.pop(0, None)
    return counts.most_common(1)[0][0] if counts else 18


def final_results(tournament_id: int, division: str, *, use_cache: bool = True) -> list[dict]:
    """Finishing order for a completed event.

    Returns [{pdga_number, name, rating, place, round_played}] sorted by
    place. DNF/WD players (no posted score in some regular round) are
    excluded — DGPT awards standings points to finishers only.
    """
    RESULTS_CACHE.mkdir(parents=True, exist_ok=True)
    cache_file = RESULTS_CACHE / f"{tournament_id}_{division}.json"
    if use_cache and cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))

    event = fetch_event(tournament_id)
    end = event.get("EndDate")
    # PDGA leaves EndDate alone when an event runs into an authorized Monday,
    # so the extension has to be applied here too — this date decides what
    # gets frozen into the cache for good.
    ext = config.END_DATE_EXTENSIONS.get(tournament_id)
    if end and ext:
        end = max(end[:10], ext)
    completed = bool(end) and date.fromisoformat(end[:10]) < date.today()

    div = _division(event, division)
    if div is None:
        return []
    # The finishing order lives on the last round the field PLAYED. A
    # sudden-death playoff is a separate sheet carrying only the tied players,
    # so LatestRound can point past the real final round; reading it as the
    # results sheet returns one or two rows, or none once the DNF filter below
    # is applied (DGPT Discmania Challenge banked zero finishers this way,
    # 2026-08-09 — the event vanished from the site entirely).
    rounds = _real_rounds(event, div.get("LatestRound") or event.get("FinalRound"))
    if not rounds:
        return []
    final_round = rounds[-1]
    scores = fetch_round(tournament_id, division, final_round, cache=completed).get("scores") or []

    # DNF detection: DGPT events have no cut in the regular rounds (ids 1..10),
    # so a finisher must post a score in every one of them. Withdrawn players
    # keep a RunningPlace in the live data but earn no standings points.
    #
    # Only regular rounds are intersected. A finals round (ids 11+) is played
    # by qualifiers alone — USWDGC's finals sheet carries 44 of 77 — so
    # requiring it would disqualify every non-finalist. And the round list is
    # already playoff-free: a playoff sheet posts no round scores, so
    # intersecting one in empties the set and disqualifies the whole field,
    # which is precisely how the Discmania Challenge banked nobody.
    finished: set[int] | None = None
    for rnum in (r for r in rounds if r <= 10):
        try:
            rd_scores = (scores if rnum == final_round
                         else fetch_round(tournament_id, division, rnum, cache=completed).get("scores") or [])
        except urllib.error.HTTPError as e:
            if e.code == 404:  # sheet never published (restructured schedule)
                continue
            raise
        if not rd_scores:
            continue
        posted = {s["PDGANum"] for s in rd_scores if s.get("HasRoundScore")}
        if not posted:
            continue  # sheet published but the round hasn't been played yet
        finished = posted if finished is None else finished & posted

    out = []
    for s in scores:
        if not s.get("RunningPlace"):
            continue
        if finished is not None and s.get("PDGANum") not in finished:
            continue
        # 999 = withdrew after qualifying for the finals (still "placed" in
        # live data, but a DNF officially)
        if _wd_total(s.get("GrandTotal")):
            continue
        out.append(
            {
                "pdga_number": s.get("PDGANum"),
                "name": s.get("Name"),
                "rating": s.get("Rating"),
                "place": s.get("RunningPlace"),
                "round_played": final_round,
            }
        )
    out.sort(key=lambda x: x["place"])

    if completed:  # in-progress results still change; don't freeze them
        cache_file.write_text(json.dumps(out), encoding="utf-8")
    return out
