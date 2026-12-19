"""What one live-loop iteration fetches from PDGA, request by request.

The tiny world is run through the two processes a live iteration starts —
`dgpt.livecheck`, then `dgpt.refresh --skip-projection` — with the REAL
`live_api._get` (memo, throttle, flight recorder) in place and only
`urllib.request.urlopen` faked. Every network request is logged, so these
tests pin the exact request multiset, not just the results.

Two jobs:

- Refactors of the fetch layer must not change what is fetched. A test that
  only checks outputs cannot see a duplicated or dropped request; this can.
- Changes that DO alter the fetch pattern have to say so here. The repeated
  404s pinned below are the within-process negative-memo gap described in
  notes/PDGA_API_REVIEW.md (finding 2); fixing it should shrink these counts
  and update this file in the same commit.
"""
from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from collections import Counter

import pytest

from dgpt import (config, export, invariants, live_api, livecheck, liveodds, movers,
                  pdga_api, points, schedule, sideodds, simulate, snapshot, standings)

_REAL_GET = live_api._get
EV = "live_results_fetch_event?TournID="
RD = "live_results_fetch_round?TournID="


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeClient:
    """Stands in for PDGAClient: serves tier listings, logs each query."""

    def __init__(self, listings):
        self.listings = listings
        self.calls: list[str] = []

    def events(self, *, tier, start_date, end_date, **extra):
        self.calls.append(tier)
        return [dict(tournament_id=t, tournament_name=n, start_date=s, end_date=e)
                for t, n, s, e in self.listings.get(tier, [])]


@pytest.fixture
def network(tiny_world, fake_api, monkeypatch):
    """Real live_api._get over a fake urlopen; returns the request log."""
    log: list[str] = []
    monkeypatch.setattr(live_api, "_get", _REAL_GET)
    monkeypatch.setattr(live_api, "_MIN_INTERVAL", 0.0)

    def urlopen(req, timeout=None):
        url = req.full_url
        log.append(url.split("live-api/")[-1])
        if url not in fake_api.envelopes:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        return _Resp(json.dumps(fake_api.envelopes[url]).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    rows = schedule.load()
    monkeypatch.setattr(config, "MAJOR_TIDS_MPO", config.MAJOR_TIDS_MPO | {900004})
    # PDGA's 2026 naming, which the 2026 listing build classifies by:
    # "DGPT+ " for an Elite+ event, "DGPT Playoffs - " for a playoff
    listing = lambda r: (r["tournament_id"],  # noqa: E731
                         r["name"].replace("Test Plus", "DGPT+ Test Plus")
                         .replace("Test GMC", "DGPT Playoffs - Test GMC")
                         .replace("Test MVP", "DGPT Playoffs - Test MVP"),
                         r["start_date"], r["end_date"])
    client = _FakeClient({
        "ES": [listing(r) for r in rows if r["cls"] != "major"],
        "M": [listing(r) for r in rows if r["cls"] == "major"],
    })
    monkeypatch.setattr(schedule, "PDGAClient", lambda: client)
    return log, client


def _new_process():
    live_api._memo.clear()
    live_api._page_memo.clear()


def _refresh():
    """refresh.main() as the live loop runs it (--skip-projection)."""
    schedule.build()
    points.refresh_classes()
    for division in ("MPO", "FPO"):
        standings.compute(division)
        try:
            res = simulate.run(division, n_sims=200, chunk=100)
        except ValueError as e:  # the tiny world has no FPO field to simulate
            assert "no players with a known rating" in str(e), e
            continue
        export.export(res)
        snapshot.record(res, division)
        liveodds.record(res, division)
        sideodds.record(division, n_sims=200)
    movers.write_movers()
    liveodds.write_json()
    invariants.run_checks()


def test_livecheck_reads_each_live_sheet_once(network):
    log, client = network
    livecheck.signature()
    assert Counter(log) == Counter([
        f"{EV}900003",
        f"{RD}900003&Division=MPO&Round=1",
        f"{RD}900003&Division=MPO&Round=2",
    ])
    assert client.calls == []          # livecheck never touches the REST API


def test_refresh_fetch_inventory(network):
    log, client = network
    _new_process()
    _refresh()
    assert client.calls == ["ES", "M", "A"]
    assert Counter(log) == Counter({
        # schedule.build: the live event's completion check
        f"{EV}900003": 1,
        # standings: the two completed events, banked and permanently cached
        f"{EV}900001": 1,
        f"{RD}900001&Division=MPO&Round=1": 1,
        f"{RD}900001&Division=MPO&Round=2": 1,
        f"{RD}900001&Division=MPO&Round=3": 1,
        f"{EV}900002": 1,
        f"{RD}900002&Division=MPO&Round=1": 1,
        f"{RD}900002&Division=MPO&Round=2": 1,
        f"{RD}900002&Division=MPO&Round=3": 1,
        # simulate: the live event's sheets (memoized for asis + invariants)
        f"{RD}900003&Division=MPO&Round=1": 1,
        f"{RD}900003&Division=MPO&Round=2": 1,
        # simulate: rosters and round counts of every remaining event
        f"{EV}900004": 1,
        f"{RD}900004&Division=MPO&Round=1": 1,
        f"{EV}{config.TID_DOUBLES}": 1,
        f"{RD}{config.TID_DOUBLES}&Division=MPO&Round=1": 1,
        f"{EV}{config.TID_GMC}": 1,
        f"{EV}{config.TID_MVP}": 1,
        # FPO: standings/roster reads for a division the tiny world lacks
        f"{RD}900004&Division=FPO&Round=1": 1,
        f"{RD}{config.TID_DOUBLES}&Division=FPO&Round=1": 1,
        # Repeated 404s: a failed fetch is not memoized, so every caller that
        # asks for an unstaged sheet asks the network again (review finding 2).
        # (The playoffs are classified `playoff` from their PDGA names, so the
        # roster-add pass skips them, as it did in production all season.)
        f"{RD}{config.TID_GMC}&Division=MPO&Round=1": 2,
        f"{RD}{config.TID_MVP}&Division=MPO&Round=1": 2,
        f"{RD}900003&Division=FPO&Round=1": 2,
    })


def test_no_successful_response_is_fetched_twice_in_one_process(network, fake_api):
    """The memo's contract: within one process, a URL that answered is never
    requested again. Only failures (404) may repeat — see above."""
    log, _ = network
    _new_process()
    _refresh()
    served = {u.split("live-api/")[-1] for u in fake_api.envelopes}
    repeats = {u: n for u, n in Counter(log).items() if n > 1}
    assert repeats and not (set(repeats) & served)


def test_rest_pagination_walks_until_a_short_page(monkeypatch):
    """PDGAClient's listings page by 200 until a short page, for every caller."""
    monkeypatch.setattr(config, "load_env",
                        lambda: {"PDGA_USERNAME": "u", "PDGA_PASSWORD": "p"})
    client = pdga_api.PDGAClient()
    seen: list[tuple[str, dict]] = []
    sizes = {0: 200, 200: 200, 400: 7}

    def fake_get(path, **params):
        seen.append((path, params))
        key = "players" if path == "player-statistics" else "events"
        return {key: [{"i": params["offset"] + k} for k in range(sizes[params["offset"]])]}

    monkeypatch.setattr(client, "_get", fake_get)

    got = client.events(tier="ES", start_date="2026-01-01", end_date="2026-12-31")
    assert [g["i"] for g in got] == list(range(407))
    assert seen == [("event", {"tier": "ES", "start_date": "2026-01-01",
                               "end_date": "2026-12-31", "limit": 200, "offset": o})
                    for o in (0, 200, 400)]

    seen.clear()
    assert len(client.player_statistics(year=2026, division_code="FPO")) == 407
    assert seen == [("player-statistics", {"year": 2026, "division_code": "FPO",
                                           "limit": 200, "offset": o})
                    for o in (0, 200, 400)]


def test_tourscan_sweep_pages_each_month_and_pauses_per_page(monkeypatch):
    """The amplan/tourscan all-tier sweep: month by month, every page, one
    pause per page, de-duplicated on tournament_id."""
    from dgpt import tourscan

    monkeypatch.setattr(config, "load_env",
                        lambda: {"PDGA_USERNAME": "u", "PDGA_PASSWORD": "p"})
    client = pdga_api.PDGAClient()
    seen: list[dict] = []

    def fake_get(path, **params):
        assert path == "event"
        seen.append(params)
        n = 200 if params["start_date"] == "2027-03-01" and params["offset"] == 0 else 3
        # tid 0 recurs on every page: the sweep keeps one copy
        return {"events": [{"tournament_id": f"{params['start_date']}-{params['offset']}-{k}"
                            if k else 0} for k in range(n)]}

    sleeps: list[float] = []
    monkeypatch.setattr(client, "_get", fake_get)
    monkeypatch.setattr(pdga_api.time, "sleep", sleeps.append)
    got = tourscan.pull([2027], client=client, pause=0.2)

    assert len(seen) == 13                               # 12 months + March's 2nd page
    assert all(set(p) == {"start_date", "end_date", "limit", "offset"} for p in seen)
    assert seen[2] == {"start_date": "2027-03-01", "end_date": "2027-03-31",
                       "limit": 200, "offset": 0}
    assert seen[3]["offset"] == 200
    assert sleeps == [0.2] * 13
    assert len(got) == 1 + 13 * 2 + 197
