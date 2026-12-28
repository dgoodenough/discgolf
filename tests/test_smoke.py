"""End-to-end smoke: the real pipeline over the tiny world, network mocked.

Runs everything a production refresh runs below schedule.build() — standings,
simulate.run (the c287e19 shadowing crash lived at its entry), export,
snapshot, movers, invariants — and asserts structural truths of the output
rather than exact odds.
"""
from __future__ import annotations

import csv
import json

import numpy as np
import pytest

from dgpt import (config, export, invariants, liveodds, movers, oddslog, points, schedule, scorecard, simulate,
                  snapshot, standings, swings)
from tests.conftest import event_payload, round_payload, row

N_SIMS = 400


@pytest.fixture
def sim_result(tiny_world):
    table = standings.compute("MPO")
    standings.write_csv("MPO", table)
    res = simulate.run("MPO", n_sims=N_SIMS, chunk=200)
    return tiny_world, table, res


def test_standings_from_completed_events(tiny_world):
    table = standings.compute("MPO")
    by_pdga = {r["pdga_number"]: r for r in table}

    # star won the elite event (150) and the elite+ event (150 * 4/3)
    assert by_pdga[tiny_world.star]["points"] == pytest.approx(350.0)
    assert table[0]["pdga_number"] == tiny_world.star

    # the T2 pair split places 2+3 of the elite curve: (125 + 115) / 2 = 120
    assert by_pdga[5002]["events"][0][1] == pytest.approx(120.0)

    # the DNF player posted no round-2 score: no points, no standings row
    assert tiny_world.dnf not in by_pdga
    assert len(table) == 30


def test_simulation_probabilities_are_coherent(sim_result):
    world, table, res = sim_result
    n = len(res.names)
    assert n == world.expected_players

    for arr in (res.p_cut, res.p_field, res.p_first, res.p_champ,
                res.p_gmc, res.p_mvp, res.p_gmc_field, res.p_mvp_field,
                res.p_mvp_qual):
        assert np.all((arr >= 0.0) & (arr <= 1.0))
        assert np.all(np.isfinite(arr))

    # exactly one No. 1 seed per sim
    assert res.p_first.sum() == pytest.approx(1.0)
    # the championship field contains every auto-bid
    assert np.all(res.p_champ >= res.p_cut - 1e-12)
    # the star banked an event win: the Cup special invite is a lock
    star_ix = res.pdga_numbers.index(world.star)
    assert res.p_champ[star_ix] == pytest.approx(1.0)
    # mean final rank is a permutation average: within [1, n]
    assert np.all((res.mean_rank >= 1.0) & (res.mean_rank <= n))


def test_live_event_is_modeled_from_current_scores(sim_result):
    world, _, res = sim_result
    assert world.live_tid in res.live_stats
    per = res.live_stats[world.live_tid]
    assert len(per) == world.live_field_size
    star = per[world.star]
    assert star["cur"] == pytest.approx(world.live_leader_cur)
    assert 0.0 <= star["win"] <= 1.0
    # the leader must be likelier to win than the trailing player
    worst = max(per.values(), key=lambda s: s["cur"])
    assert star["win"] > worst["win"]


def test_live_event_decided_in_a_playoff_is_not_a_coin_flip(tiny_world, fake_api):
    """A playoff is scored on its own sheet and its strokes never reach anyone's
    total, so the players who went to it stay level on score with no holes
    left. Ranked on score alone the winner and the runner-up split the win
    50/50 after the event has been decided; the sheet's RunningPlace resolves
    it, and the ranking has to follow it (see simulate.TIE_EPS)."""
    world = tiny_world
    players = world.players[:20]
    # two players tie the tournament on score; the sheet ranks them 1 and 2
    totals = {p: (-30.0 if i < 2 else -25.0 + i) for i, (p, _, _) in enumerate(players)}
    order = sorted(totals, key=lambda p: totals[p])
    place = {p: i for i, p in enumerate(order, 1)}
    winner, runner_up = order[0], order[1]

    fake_api.event(900003, event_payload("Test Live Open", 3, [("MPO", 3)]))
    for rnd in (1, 2, 3):
        fake_api.round(900003, "MPO", rnd, round_payload([
            row(p, n, r, round_to_par=totals[p] / 3, played=18, has_score=True,
                running_place=place[p])
            for p, n, r in players
        ]))

    per = simulate.run("MPO", n_sims=N_SIMS, chunk=200).live_stats[world.live_tid]
    assert per[winner]["cur"] == per[runner_up]["cur"]   # level on score
    assert per[winner]["rem"] == 0.0
    assert per[winner]["win"] == 1.0
    assert per[runner_up]["win"] == 0.0


def test_roster_added_first_timer_gets_a_row(sim_result):
    world, _, res = sim_result
    assert world.newcomer in res.pdga_numbers
    ix = res.pdga_numbers.index(world.newcomer)
    assert res.current_points[ix] == 0.0


def test_export_bundle_is_well_formed(sim_result, tmp_path):
    world, _, res = sim_result
    export.export(res)
    raw = (export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8")
    # Strict grammar: json.loads accepts bare NaN/Infinity but JSON.parse
    # rejects them, and one anywhere in the bundle costs the browser the page.
    bundle = json.loads(raw, parse_constant=lambda c: pytest.fail(
        f"non-standard JSON constant {c!r} in the exported bundle"
    ))

    assert bundle["meta"]["division"] == "MPO"
    assert bundle["meta"]["cut"] == simulate.STANDINGS_CUT["MPO"]
    assert len(bundle["players"]) == world.expected_players
    assert len(bundle["cutline"]) == N_SIMS

    for p in bundle["players"]:
        for key in ("p_cut", "p_champ", "p_first", "p_gmc", "p_mvp"):
            assert 0.0 <= p[key] <= 1.0, f"{p['name']} {key}={p[key]}"
        assert len(p["hist"]) == simulate.MAX_HIST_RANK
        assert len(p["att"]) == len(bundle["events"])
        # one bucket per starting score, plus the trailing "missed the field"
        assert len(p["strokes"]) == len(bundle["meta"]["start_strokes"]["values"]) + 1
        assert sum(p["strokes"]) == pytest.approx(1.0, abs=5e-4)  # 4dp rounding

    # buckets are the distinct scores on the ladder, best first
    assert bundle["meta"]["start_strokes"]["values"] == sorted(set(config.cup_start_strokes("MPO")))

    # every schedule row carries the backend's own "in progress" answer, so the
    # page never re-derives that window from a UTC date (which has no grace day
    # and reads a US Sunday finish as over while scores are still moving)
    live_tids = {r["tournament_id"] for r in schedule.live_events()}
    assert {s["tid"] for s in bundle["schedule"] if s["live"]} == live_tids
    assert world.live_tid in live_tids

    # remaining events: live + major + doubles + both playoffs (no Cup)
    assert len(bundle["events"]) == 5
    for ev in bundle["events"]:
        assert len(ev["curve"]) == export.CURVE_DEPTH

    star_row = next(p for p in bundle["players"] if p["pdga"] == world.star)
    assert star_row["p_champ"] == 1.0
    assert star_row["live"]  # projected finish for the live event is attached


def test_export_carries_the_as_is_standings(sim_result):
    """The live event frozen where it stands. Its round 2 is mid-play with no
    hole-by-hole data on the sheet, so only round 1 can be counted — and the
    bundle says so rather than guessing."""
    world, table, res = sim_result
    export.export(res)
    bundle = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    meta = bundle["meta"]["as_is"]
    assert meta["decides_cup"] is False          # a major and the playoffs still to come
    (ev,) = meta["events"]
    assert ev["tid"] == world.live_tid
    assert ev["rounds_complete"] == 1 and ev["unreadable"] == [2]

    rows = {p["pdga"]: p for p in bundle["players"]}
    ranks = sorted(p["as_is"]["rank"] for p in rows.values() if "as_is" in p)
    assert ranks == list(range(1, len(ranks) + 1))
    for p in rows.values():
        # points only go up: freezing an event can only add to a total
        assert p["as_is"]["points"] >= p["points"] - 1e-9
    # round-1 leader wins the frozen event
    assert rows[world.star]["as_is"]["event"][str(world.live_tid)]["place"] == 1


def test_snapshot_and_movers_run_clean(sim_result):
    world, _, res = sim_result
    export.export(res)
    msg = snapshot.record(res, "MPO")
    assert "recorded snapshot" in msg
    assert (snapshot.SNAP_DIR / "history_mpo.csv").exists()

    # a second record on the same day is a no-op, not a duplicate
    assert "already taken today" in snapshot.record(res, "MPO")

    # with a single snapshot neither snapshot-diff window has anything to
    # compare against; the season window is calendar-dependent (it replays
    # banked results as of the previous month's end, no snapshots needed),
    # so it may or may not materialize depending on where today falls
    # relative to the fixture's event dates
    movers.write_movers()
    out = json.loads(movers.OUT.read_text(encoding="utf-8"))
    for div in ("mpo", "fpo"):
        assert out[div]["day"] is None
        assert out[div]["week"] is None
        season = out[div]["season"]
        assert season is None or season["metric"] == "rank"


def test_live_projection_log_covers_the_simulated_field(sim_result):
    """The real simulation's live event: everyone in it, places in order, and
    quantiles that agree with the means the bundle publishes."""
    _, _, res = sim_result
    assert "1 event(s) updated" in oddslog.record(res, "MPO")
    (path,), (stats,) = (oddslog.LOG_DIR.glob("*/*.csv"), res.live_stats.values())
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert {int(r["pdga_number"]) for r in rows} == set(stats)
    for r in rows:
        q = [int(r[k]) for k in oddslog.QUANTILES]
        assert q == sorted(q) and 1 <= q[0] and q[-1] <= len(rows)
        assert q[0] <= float(r["mean_place"]) <= len(rows)
        assert q[0] == 1 or float(r["win"]) < 0.1   # winning 10% of sims puts 1st at q10
    assert "0 event(s) updated" in oddslog.record(res, "MPO")


def test_live_odds_recorded_and_exported(sim_result):
    """The live event's win probabilities become a series the app can draw."""
    world, _, res = sim_result
    assert "recorded live odds" in liveodds.record(res, "MPO")
    assert "unchanged" in liveodds.record(res, "MPO")   # deterministic sim, one observation

    liveodds.write_json()
    out = json.loads(liveodds.OUT.read_text(encoding="utf-8"))
    assert out["mpo"]["tid"] == world.live_tid
    assert out["mpo"]["live"] is True
    assert out["mpo"]["series"], "the live event has contenders"
    assert all(len(s["y"]) == len(out["mpo"]["x"]) for s in out["mpo"]["series"])
    # FPO has no live field in this world, so it has nothing to draw
    assert out["fpo"] is None


def test_invariants_clean_on_tiny_world(sim_result):
    world, _, res = sim_result
    assert invariants.run_checks() == []
    assert invariants.MARKER.exists()
    assert invariants.MARKER.read_text(encoding="utf-8") == ""


def test_full_refresh_sequence(tiny_world):
    """The exact call sequence refresh.main() performs below schedule.build().
    This is the test that would have caught the module-shadowing crash: it
    enters simulate.run for real."""
    points.refresh_classes()
    table = standings.compute("MPO")
    standings.write_csv("MPO", table)
    res = simulate.run("MPO", n_sims=200, chunk=100)
    simulate.write_csv(res)
    export.export(res)
    snapshot.record(res, "MPO")
    liveodds.record(res, "MPO")
    movers.write_movers()
    liveodds.write_json()
    # the two read-side panels refresh.main adds after the live odds
    assert swings.write().startswith("hole swings:")
    assert not scorecard.write_json().startswith("scorecard: skipped")
    for win in json.loads(movers.OUT.read_text(encoding="utf-8"))["mpo"].values():
        for m in (win or {}).get("movers", []):
            assert m["driver"] in movers.DRIVERS
    invariants.run_checks()


def test_live_stats_carry_current_place_and_pre_event_baseline(sim_result):
    """The day tracker's columns: current standing from the sheet's own
    RunningPlace, and the pre-event expectation the live projection is
    compared against."""
    world, _, res = sim_result
    live = res.live_stats.get(world.live_tid) or {}
    assert live, "tiny world should have a live event"
    row = next(iter(live.values()))
    for key in ("cur", "rem", "thru", "place", "mean_pts", "pre_pts", "pre_place"):
        assert key in row, f"live stats missing {key}"
    assert row["pre_place"] >= 1
    assert row["pre_pts"] >= 0
    # tiny world: R1 complete, R2 nine holes in for everyone still playing
    assert {s["thru"] for s in live.values()} == {18, 27}


def test_the_round_count_comes_from_the_event_not_the_class(tiny_world, fake_api):
    """Pro Worlds lists {1, 2, 3, 4, 12} — four numbered rounds plus a Finals,
    the shape Ledgestone established — over five days, while ROUNDS["major"]
    says four. live_field already derived `rem` from the event's own round
    plan, so the constant left the remaining-holes model and the projection
    beside it measuring the same event against different lengths."""
    fake_api.event(900004, event_payload(
        "Test Major", 12, [("MPO", None)],
        round_ids=[1, 2, 3, 4, 12], round_labels={12: "Finals"}))

    res = simulate.run("MPO", n_sims=200, chunk=100)
    ev = next(e for e in res.events_meta if e["tid"] == 900004)
    assert ev["rounds"] == 5
    assert simulate.ROUNDS["major"] == 4      # the constant is only the fallback now


def test_an_unstaged_event_keeps_the_class_constant(tiny_world, fake_api):
    """Most of the calendar most of the time: PDGA has no payload to ask, so
    the per-class assumption still stands in."""
    res = simulate.run("MPO", n_sims=200, chunk=100)
    gmc = next(e for e in res.events_meta if e["tid"] == config.TID_GMC)
    assert gmc["rounds"] == simulate.ROUNDS.get("playoff", 3) == 3


def test_banked_mvp_open_still_awards_its_cup_spots(tiny_world, fake_api):
    """Once the MVP Open is played and banked it is no longer drawn, and the
    MVP-performance Cup spots used to be read only off the draw — so the
    moment it banked, every one of them vanished. They come from the banked
    result instead: the best MVP finishers outside the standings cut."""
    # GMC played and banked too (an empty sheet: nobody banks points from it),
    # since the season spec's ladder needs both playoff rows to be there
    rows = schedule.load()
    for r in rows:
        if r["tournament_id"] in (config.TID_GMC, config.TID_MVP):
            r["completed"] = True
    import csv
    with open(schedule.SCHEDULE_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=schedule.FIELDS)
        w.writeheader()
        w.writerows(rows)
    points.refresh_classes()

    # the MVP Open's finishers: the top ten, then three players at the foot of
    # the standings, far enough down the sheet that they stay there
    deep = [p for p in tiny_world.players if p[0] in (5026, 5027, 5028)]
    sheet = [row(p, n, r, played=18, has_score=True, running_place=i, grand_total=200)
             for i, (p, n, r) in enumerate(tiny_world.players[:10], 1)]
    sheet += [row(p, n, r, played=18, has_score=True, running_place=140 + i, grand_total=200)
              for i, (p, n, r) in enumerate(deep)]
    gmc_sheet = [row(p, n, r, played=18, has_score=True, running_place=i, grand_total=200)
                 for i, (p, n, r) in enumerate(tiny_world.players[:20], 1)]
    fake_api.event(config.TID_GMC, event_payload("Test GMC", 3, [("MPO", 3)], end_date="2000-01-01"))
    for rnd in (1, 2, 3):
        fake_api.round(config.TID_GMC, "MPO", rnd, round_payload(gmc_sheet))
    fake_api.event(config.TID_MVP, event_payload("Test MVP", 3, [("MPO", 3)], end_date="2000-01-01"))
    for rnd in (1, 2, 3):
        fake_api.round(config.TID_MVP, "MPO", rnd, round_payload(sheet))

    res = simulate.run("MPO", n_sims=N_SIMS, chunk=200)
    ix = {p: i for i, p in enumerate(res.pdga_numbers)}
    # 5026-5028 finished the MVP Open deep enough (a point or so each) to
    # stay at the foot of the standings, and there are more MVP-performance
    # spots than such finishers: all three are in the Cup through that door
    # in every season where the standings leave them out
    for p in (5026, 5027, 5028):
        i = ix[p]
        assert res.p_champ[i] == 1.0
        assert res.p_mvp_qual[i] == pytest.approx(1.0 - res.p_cut[i])
    assert res.p_mvp_qual.sum() > 0
    # nobody gets an MVP bid for an event they did not play
    played = {r["PDGANum"] for r in sheet}
    for p, i in ix.items():
        if p not in played:
            assert res.p_mvp_qual[i] == 0.0
