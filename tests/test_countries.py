"""dgpt.countries: the Nat. column's backfill from the PDGA player search."""
from __future__ import annotations

import datetime as dt

from dgpt import countries, fields

TODAY = dt.date(2026, 12, 20)


class FakeClient:
    def __init__(self, records):
        self.records = records
        self.calls = []

    def players(self, nums):
        self.calls.append(list(nums))
        return [r for r in self.records if int(r["pdga_number"]) in nums]


def _seed(path, rows):
    path.write_text("pdga_number,country\n" + "".join(f"{p},{c}\n" for p, c in rows), encoding="utf-8")


def test_asks_only_for_the_unknown_and_records_private_as_blank(tmp_path):
    path = tmp_path / "pc.csv"
    _seed(path, [(1, "US"), (2, "FI")])
    client = FakeClient([{"pdga_number": "3", "country": "se"},
                         {"pdga_number": "4"}])          # private: no country
    msg = countries.backfill([1, 2, 3, 4, 5], client=client, path=path, today=TODAY)
    assert client.calls == [[3, 4, 5]]
    assert msg == "countries: asked 3, 1 found"
    rows = countries.load(path)
    assert rows[3] == {"country": "SE", "checked": "2026-12-20"}
    assert rows[4] == {"country": "", "checked": "2026-12-20"}   # asked, none given
    assert rows[5]["country"] == ""                               # not returned at all
    assert rows[1]["country"] == "US"                             # untouched


def test_blanks_wait_before_being_asked_again(tmp_path):
    path = tmp_path / "pc.csv"
    path.write_text("pdga_number,country,checked\n7,,2026-12-01\n8,,2026-08-01\n", encoding="utf-8")
    client = FakeClient([])
    countries.backfill([7, 8], client=client, path=path, today=TODAY)
    assert client.calls == [[8]]     # 7 was asked 19 days ago; 8 is past RETRY_DAYS


def test_batches_at_the_api_limit(tmp_path):
    path = tmp_path / "pc.csv"
    client = FakeClient([])
    countries.backfill(range(1, 451), client=client, path=path, today=TODAY)
    assert [len(c) for c in client.calls] == [200, 200, 50]


def test_never_raises_and_leaves_the_file_alone(tmp_path):
    path = tmp_path / "pc.csv"
    _seed(path, [(1, "US")])
    before = path.read_text(encoding="utf-8")

    class Down:
        def players(self, nums):
            raise OSError("api down")
    assert countries.backfill([1, 2], client=Down(), path=path, today=TODAY).startswith("countries: skipped")
    assert path.read_text(encoding="utf-8") == before


def test_nothing_to_ask_makes_no_request(tmp_path):
    path = tmp_path / "pc.csv"
    _seed(path, [(1, "US")])
    client = FakeClient([])
    assert "nothing to ask" in countries.backfill([1], client=client, path=path, today=TODAY)
    assert client.calls == []


def test_load_countries_skips_blanks(tmp_path, monkeypatch):
    (tmp_path / "player_countries.csv").write_text(
        "pdga_number,country,checked\n1,US,\n2,,2026-12-20\n", encoding="utf-8")
    monkeypatch.setattr(fields.config, "DATA_DIR", tmp_path)
    assert fields.load_countries() == {1: "US"}
