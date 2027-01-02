"""Disc sponsors: the hand-kept file, the site's field, and the lab study on made-up players."""
from __future__ import annotations

import csv
import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from dgpt import config, sponsors
from dgpt.lab import home
from dgpt.lab import sponsor as S

REAL = config.DATA_DIR / "sponsors.csv"
D = dt.date


def _write(tmp_path, monkeypatch, rows):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    with open(tmp_path / "sponsors.csv", "w", encoding="utf-8") as f:
        f.write("pdga_number,name,season,sponsor,bag,since,source\n" + "".join(r + "\n" for r in rows))


def test_the_file_is_whole():
    rows = list(csv.DictReader(open(REAL, encoding="utf-8")))
    keys = [(r["pdga_number"], r["season"], r["since"]) for r in rows]
    assert len(set(keys)) == len(keys) > 900
    assert all(r["name"] and r["sponsor"] and r["source"] and r["bag"] in ("", "mixed") for r in rows)
    assert all(not r["since"] or r["since"][:4] == r["season"] for r in rows)
    assert len({r["sponsor"].lower() for r in rows}) == len({r["sponsor"] for r in rows})      # one spelling each


def test_the_deal_in_force_on_a_day(tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, ["7,A,2024,Prodigy,,,x", "7,A,2024,Innova,,2024-06-21,x", "7,A,2026,DGA,mixed,,x"])
    held = sponsors.load()[7]
    assert sponsors.at(held, D(2024, 6, 20)) == ("Prodigy", False)
    assert sponsors.at(held, D(2024, 6, 21)) == ("Innova", False)
    assert sponsors.at(held, D(2025, 5, 1)) is None          # a season nobody reported is not the last one's
    assert sponsors.at(held, D(2026, 5, 1)) == ("DGA", True)


def test_what_the_site_is_told(tmp_path, monkeypatch, capsys):
    _write(tmp_path, monkeypatch, ["1,A,2027,Innova,,,x", "2,B,2026,DGA,mixed,,x", "3,C,2025,MVP,,,x",
                                   "4,D,2026,MVP,,,x", "4,D,2027,Free agent,,,x", "5,E,2026,Free agent,,,x"])
    assert sponsors.current(2027) == {1: {"name": "Innova"}, 2: {"name": "DGA", "mixed": 1, "season": 2026},
                                      4: {"name": "Free agent"}}
    (tmp_path / "sponsors.csv").unlink()
    assert sponsors.current(2027) == {} and "no sponsors" in capsys.readouterr().out


def test_what_counts_as_a_switch():
    jan = lambda y: D(y, 1, 1)
    table = {1: [(jan(2022), "Innova", False), (jan(2023), "MVP", False), (jan(2024), "MVP", False)],
             2: [(jan(2022), "Innova", False), (jan(2024), "MVP", False)],                 # 2023 is not known
             3: [(jan(2022), "Innova", False), (jan(2023), "Free agent", False), (jan(2024), "DGA", False)],
             4: [(jan(2022), "Innova", False), (jan(2023), "Infinite Discs", True)]}
    assert S.switches(table) == {1: [jan(2023)], 4: [jan(2023)]}
    assert S.switches(table, full=True) == {1: [jan(2023)]}


def _events(n=90, field=60, seed=0):
    rng = np.random.default_rng(seed)
    for k in range(n):
        start = D(2022 + k // 18, 3, 1) + dt.timedelta(days=7 * (k % 18))
        yield SimpleNamespace(tid=k, division="MPO", cls="elite", rounds=3, start=start, end=start + dt.timedelta(days=2),
                              pdga=np.sort(rng.choice(100, field, replace=False)))


def _rows(events, moved, cost=0.0, brand=None, seed=1):
    rng, k, out = np.random.default_rng(seed), S.since_switch(events, moved), []
    for e in events:
        X = np.array([S.measure(k.get((p, e.tid))) for p in e.pdga.tolist()])
        name = np.array(["ABCDEFGH"[p % 8] for p in e.pdga.tolist()], dtype=object)
        y = rng.normal(0, 2.6, len(X)) + cost * X[:, 0] + (brand or 0) * (name == "A")
        out.append(S.Row(e, e.pdga, X, np.zeros(len(X)), y - y.mean(), np.full(len(X), 1000.0), y == y.min(), name))
    return out


def test_starts_are_counted_from_the_switch_and_only_that_season():
    ev = [SimpleNamespace(tid=t, start=d, pdga=np.array([5])) for t, d in
          ((1, D(2024, 3, 1)), (2, D(2024, 6, 25)), (3, D(2024, 7, 5)), (4, D(2025, 3, 1)))]
    assert S.since_switch(ev, {5: [D(2024, 6, 21)]}) == {(5, 2): 1, (5, 3): 2}
    assert S.measure(None) == [0] * 5 and S.measure(5)[:3] == [1, 0, 0] and S.measure(6)[:3] == [0, 1, 0]


@pytest.mark.parametrize("cost", [0.0, 1.5])
def test_a_cost_of_switching_is_found_at_its_size(cost):
    events = list(_events())
    moved = {p: [D(2022 + p % 5, 1, 1)] for p in range(0, 100, 2)}
    rows = _rows(events, moved, cost)
    X = np.vstack([r.X for r in rows])
    v, lo, hi = home.spread_of(X[:, 0], rows, same=True, boot=100)
    assert lo < cost < hi and v == pytest.approx(cost, abs=0.5)
    assert (lo > 0) == (cost > 0)


def test_a_better_brand_is_told_from_chance():
    events = list(_events())
    plain, good = S.brands(_rows(events, {}), times=200), S.brands(_rows(events, {}, brand=-1.0), times=200)
    assert plain["p"] > 0.05 > good["p"]
    assert min(good["table"], key=lambda b: good["table"][b][2]) == "A"
