"""The run context (dgpt/context.py): one read of the schedule per refresh."""
from __future__ import annotations

import collections

from dgpt import context, export, points, schedule, simulate, snapshot, standings


def _count(monkeypatch, module, name, counts):
    real = getattr(module, name)

    def counted(*a, **k):
        counts[name] += 1
        return real(*a, **k)

    monkeypatch.setattr(module, name, counted)


def test_stages_sharing_a_context_read_nothing_again(tiny_world, fake_api, monkeypatch):
    ctx = context.Context.from_disk()
    points.refresh_classes(ctx.schedule)       # as refresh does, right after the build
    counts: collections.Counter = collections.Counter()
    _count(monkeypatch, schedule, "load", counts)
    _count(monkeypatch, standings, "compute", counts)

    table = ctx.standings("MPO")
    res = simulate.run("MPO", n_sims=200, ctx=ctx)
    export.export(res, ctx=ctx)
    snapshot.record(res, "MPO", ctx=ctx)

    assert counts["load"] == 0                 # the context's one read was enough
    assert counts["compute"] == 1              # refresh's table, reused by simulate
    assert ctx.standings("MPO") is table
    assert res.n_sims == 200 and len(res.pdga_numbers) == tiny_world.expected_players


def test_a_stage_without_a_context_reads_the_files_itself(tiny_world, fake_api):
    """Tests and command-line tools call stages on their own, as before."""
    with_ctx = simulate.run("MPO", n_sims=200, ctx=context.Context.from_disk())
    alone = simulate.run("MPO", n_sims=200)
    assert with_ctx.pdga_numbers == alone.pdga_numbers
    assert (with_ctx.p_cut == alone.p_cut).all() and (with_ctx.cutline == alone.cutline).all()


def test_live_and_roles_come_from_the_schedule_it_holds(tiny_world):
    ctx = context.Context.from_disk()
    assert ctx.live_tids == {r["tournament_id"] for r in schedule.live_events(ctx.schedule)}
    assert tiny_world.live_tid in ctx.live_tids
    assert ctx.roles.championship is not None
