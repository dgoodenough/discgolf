"""Prize money by place (dgpt/prizes.py): the PDGA page read, and the averages."""
from __future__ import annotations

import pytest

from dgpt import config, prizes

ROW = '<tr class="odd"><td class="place">{0}</td><td class="total">200</td><td class="prize">{1}</td></tr>'


def _page(**divisions) -> str:
    return "".join(
        f'<h3 class="division" id="{d}">{d}</h3><table class="results sticky-enabled"><thead><tr>'
        f'<th class="prize">Prize</th></tr></thead>'
        + "".join(ROW.format(i + 1, p) for i, p in enumerate(rows)) + "</table>"
        for d, rows in divisions.items())


def test_each_division_reads_its_own_prizes():
    page = _page(MPO=["$14,000", "$3,951", "$3,951", ""], FPO=["$10,000", "$5,000.50"])
    assert prizes.parse(page, "MPO") == [14000, 3951, 3951, 0]
    assert prizes.parse(page, "FPO") == [10000, 5000]
    assert prizes.parse(page, "MP40") == []
    assert prizes.parse(_page(MPO=["", ""]), "MPO") == []


def test_money_in_another_currency_is_refused():
    with pytest.raises(ValueError):
        prizes.parse(_page(MPO=["\u20ac500"]), "MPO")


def test_the_curve_is_the_class_average_down_to_the_last_place_paid(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert prizes.curve("MPO", "elite", 10) == []
    (tmp_path / "prizes_2026.csv").write_text(
        "tournament_id,division,cls,name,prizes\n1,MPO,elite,A,100 50 0\n"
        "2,MPO,elite,B,300 0 0 0\n3,FPO,elite,C,7\n")
    assert prizes.curve("MPO", "elite", 10) == [200, 25]
    assert prizes.curve("MPO", "elite", 1) == [200]


def test_what_is_on_file_covers_every_class_the_what_if_plays():
    for div in ("MPO", "FPO"):
        for cls in ("elite", "elite_plus", "major", "jomez", "playoff", "championship"):
            pay = prizes.curve(div, cls, 200)
            assert pay and pay == sorted(pay, reverse=True), (div, cls)
