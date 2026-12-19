"""The division bundle split into a first-paint core and an on-demand detail.

The page paints from `<div>.core.json` and fetches `<div>.detail.json` only
when a reader opens a row or the "What's left" tab (docs/js/core.js,
`loadDiv` / `loadDetail`). The contract these tests hold: nothing is lost in
the split — core + detail, merged the way the client merges them, is the full
bundle exactly — and the full `<div>.json` keeps being written unchanged for
the Python readers (movers, feed) and for a page running the previous script.
"""
from __future__ import annotations

import copy
import json

import pytest

from dgpt import export, simulate, standings

N_SIMS = 300


def merge(core: dict, detail: dict) -> dict:
    """The client's merge (core.js `rehydrate` + `mergeDetail`), in Python."""
    out = copy.deepcopy(core)
    names = out.pop("event_names")
    out.pop("detail")
    for p in out["players"]:
        for b in p["banked"]:
            b["event"], b["cls"] = names[str(b["tid"])]
        for key in export.DETAIL_PLAYER_FIELDS:
            if str(p["pdga"]) in detail.get(key, {}):
                p[key] = detail[key][str(p["pdga"])]
    out["cutline"], out["cutline2"] = detail["cutline"], detail["cutline2"]
    return out


def canonical(bundle: dict) -> str:
    """Key order is not part of the contract; content is."""
    return json.dumps(bundle, sort_keys=True)


@pytest.fixture
def written(tiny_world):
    standings.write_csv("MPO", standings.compute("MPO"))
    export.export(simulate.run("MPO", n_sims=N_SIMS, chunk=150))
    read = lambda name: json.loads((export.DOCS_DATA / name).read_text(encoding="utf-8"))
    return read("mpo.json"), read("mpo.core.json"), read("mpo.detail.json")


def test_export_writes_all_three_files(written):
    full, core, detail = written
    assert core["detail"] == "mpo.detail.json"
    assert len(full["cutline"]) == N_SIMS     # the full bundle is unchanged


def test_core_and_detail_merge_back_to_the_full_bundle(written):
    full, core, detail = written
    assert canonical(merge(core, detail)) == canonical(full)


def test_core_carries_none_of_the_heavy_blocks(written):
    _, core, _ = written
    assert "cutline" not in core and "cutline2" not in core
    for p in core["players"]:
        assert "hist" not in p and "strokes" not in p
        for b in p["banked"]:
            assert "event" not in b and "cls" not in b
    # ...but everything the table paints from is there
    assert core["meta"]["n_sims"] == N_SIMS
    assert all("p_champ" in p and "att" in p for p in core["players"])


def test_detail_is_stamped_with_the_core_it_belongs_to(written):
    """The edge caches each file on its own, so a core and a detail can come
    from two refreshes. The stamp is how the client notices."""
    _, core, detail = written
    assert detail["generated"] == core["meta"]["generated"]
    assert detail["division"] == core["meta"]["division"] == "MPO"


def test_split_files_are_valid_browser_json(written, tiny_world):
    for name in ("mpo.core.json", "mpo.detail.json"):
        json.loads((export.DOCS_DATA / name).read_text(encoding="utf-8"),
                   parse_constant=lambda c: pytest.fail(f"{c!r} in {name}"))


def test_first_paint_sheds_everything_detail_carries(written):
    """The tiny world is too small for real proportions (the published MPO
    core is ~40% of the whole), so this holds the shape: core alone is
    smaller than the full bundle by at least the detail's cutlines."""
    full, _, detail = written
    size = lambda n: (export.DOCS_DATA / n).stat().st_size
    cutlines = len(json.dumps(detail["cutline"])) + len(json.dumps(detail["cutline2"]))
    assert size("mpo.core.json") < size("mpo.json") - cutlines


def test_split_of_a_hand_built_bundle():
    """Shape-level, independent of the simulation: a player with no banked
    results, a player missing an optional distribution, an event id kept as
    the event name when the schedule did not know it."""
    bundle = {
        "meta": {"division": "FPO", "generated": "2026-12-08T00:00:00+00:00"},
        "schedule": [], "events": [],
        "cutline": [1.0, 2.0], "cutline2": [0.5, 1.5],
        "players": [
            {"pdga": 1, "banked": [{"tid": 9, "pts": 10.0, "event": "9", "cls": ""}],
             "hist": [1.0], "strokes": [0.5, 0.5]},
            {"pdga": 2, "banked": [], "hist": [0.0]},
        ],
    }
    core, detail = export.split_bundle(bundle, "fpo")
    assert core["event_names"] == {"9": ["9", ""]}
    assert detail["strokes"] == {"1": [0.5, 0.5]}
    assert canonical(merge(core, detail)) == canonical(bundle)
    assert bundle["players"][0]["banked"][0]["event"] == "9"   # input untouched
