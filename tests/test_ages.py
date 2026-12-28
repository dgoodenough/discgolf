"""Player ages (dgpt/ages.py): a published list, matched by exact name."""
from __future__ import annotations

import datetime as dt

from dgpt import ages, archive, config

ARTICLE = """
Julia Fors
Age: 14
Paul McBeth (6x)
Age: 36
Anniken Steen
Age: 30
"""
WORLDS = 97344   # the 2026 spec's Pro Worlds


def _archive_rounds(rows):
    archive._append(archive.season_dir(2026) / "rounds.csv", archive.ROUND_FIELDS,
                    [{"season": 2026, "division": "MPO", "round": 1, **r} for r in rows])


def test_parse_list_reads_the_article_layout():
    assert ages.parse_list(ARTICLE) == [
        {"name": "Julia Fors", "age": 14, "world_titles": 0},
        {"name": "Paul McBeth", "age": 36, "world_titles": 6},
        {"name": "Anniken Steen", "age": 30, "world_titles": 0},
    ]


def test_age_on_is_the_middle_of_the_known_year_and_none_when_unknown():
    table = {7: {"age": 30, "as_of": dt.date(2026, 8, 25), "world_titles": 0}}
    assert ages.age_on(7, dt.date(2026, 8, 25), table) == 30.5
    assert abs(ages.age_on(7, dt.date(2027, 8, 25), table) - 31.5) < 0.01
    assert ages.age_on(8, dt.date(2027, 3, 1), table) is None   # not on the list


def test_match_fills_exact_names_and_only_flags_the_rest():
    _archive_rounds([
        {"tournament_id": WORLDS, "pdga_number": 1, "name": "Julia Fors"},
        {"tournament_id": WORLDS, "pdga_number": 2, "name": "Anniken Kristiansen Steen"},
        {"tournament_id": WORLDS, "pdga_number": 3, "name": "Paul McBeth"},
        {"tournament_id": 900001, "pdga_number": 4, "name": "Ola Nordmann"},   # not at Worlds
        {"tournament_id": 900001, "pdga_number": 5, "name": "Same Name"},
        {"tournament_id": 900002, "pdga_number": 6, "name": "Same Name"},
    ])
    rows = ages.match([{"name": "Julia Fors"}, {"name": "Paul Mcbeth"}, {"name": "Anniken Steen"},
                       {"name": "Ola Nordmann"}, {"name": "Same Name"}, {"name": "Nobody Atall"}],
                      2026)
    got = {r["name"]: (r.get("pdga_number"), r.get("note", "")) for r in rows}
    assert got["Julia Fors"] == (1, "")
    assert got["Paul Mcbeth"] == (3, "")                       # case is not a mismatch
    assert got["Anniken Steen"][0] is None and "(2)" in got["Anniken Steen"][1]   # suggested, not filled
    assert got["Ola Nordmann"][0] == 4 and "not in the 2026 Worlds field" in got["Ola Nordmann"][1]
    assert got["Same Name"][0] is None and "several players" in got["Same Name"][1]
    assert got["Nobody Atall"] == (None, "no match in the 2026 archive")


def test_the_tracked_table_is_well_formed():
    rows = ages._read_rows()
    assert rows, "data/player_ages.csv is missing"
    matched = [int(r["pdga_number"]) for r in rows if r["pdga_number"]]
    assert len(matched) == len(set(matched))
    assert all(10 <= int(r["age"]) <= 80 and dt.date.fromisoformat(r["as_of"]) for r in rows)
    assert all(r["note"] for r in rows if not r["pdga_number"])   # every gap says why
    assert ages.load(config.DATA_DIR / "player_ages.csv")
