"""The hole-map reader (dgpt/media): words to facts, and the merge. The words
are real ones off 2026 pages, OCR slips included; nothing here needs OCR."""
import subprocess
import sys
from types import SimpleNamespace

import pytest

from dgpt.media import caddie_discover as discover
from dgpt.media import caddie_parse_text as text
from dgpt.media import caddie_parse_vision as vision
from dgpt.media import cli, manifest, reconcile


def page(words, status="rules", whole=""):
    return {"status": status, "text": words, "whole": whole, "all": words}


def flags(words, division="MPO"):
    return [k for k, v in text.flags(text.sections(words), division).items() if v]


@pytest.mark.parametrize("words, want", [
    # Harvey Penick 1: the note about the creek is not a second rule
    ("RULES & NOTES\nOB: Marked lines defining creek\nbed and beyond basket.\nNOTE: Do not attempt to\n"
     "retrieve discs coming to rest in the\ncreek.", ["ob", "water"]),
    ("RULES & NOTES\nOB: All area outside of marked\nISLAND GREEN.\nDROP ZONE: After any tee throw\n"
     "coming to rest OB, player must\nproceed to DZ +1 penalty throw.", ["ob", "island"]),
    ("RULES & NOTES\nOB: Marked line right and\nbeyond.\nMANDATORY: Discs must not\nenter restricted plane right of\n"
     "marked tree. If MANDO is\nmissed, re-tee +] penalty throw.", ["ob", "mando"]),
    ("OB: Marked line left; Traditional\ngolf green.\nHAZARD: Traditional golf bunker.", ["ob", "hazard"]),
    # Bad Rock Creek 1: an OB patch called an island is not one to land on
    ("OB: inside marked tall grass area left (island); marked line long.", ["ob"]),
    ("HAZARD: DOUBLE ISLAND. All area outside of marked islands (806.05).", ["island", "hazard"]),
    # Winthrop's wording
    ("RULES - MPO\nOut of Bounds (Rule 806.02) - Marked by WHITE line\nleft of fairway and beyond.\n"
     "Mandatory (Rule 804.01) - Discs may not enter the\nrestricted space.", ["ob", "mando"]),
    ("CASUAL: Any water on the fairway.\nOB: Fence long.", ["ob"]),
    ("RULES & NOTES 2 ~=6OB:_- Marked line; inside marked pond area.", ["ob", "water"]),
    ("Hole rules: Out of Bounck (Rule 806.02) Marked by\nWHITE tine left", ["ob"]),
    ("Out of Bounds\nca (Rule 806.02) fo Over fence", ["ob"]),
    # Brighton leaves out the word "Rule", and names no box
    ("Out of Bounds (806.02) marked by\nwhite line left of fairway.\nRequired Relief Area (806.04) marked\n"
     "by red line in middle of the fairway.", ["ob"]),
    ("RequiredRelief Area (Rule 806.04) Marked by RED stakes", []),
    ("NOKIA DISCGOLFPARK\nMPO LAYOUT\nOB all the way on the right (road). OB in the\nwater (lake).", ["ob", "water"]),
    ("PAR 3\nFEET\n103.6 m", []),
])
def test_flags_from_the_rules_box(words, want):
    assert sorted(flags(words)) == sorted(want)


def test_a_rule_for_one_division_is_only_that_division_s():
    words = "OB: Fence long.\nMANDATORY: (MPO ONLY) Discs must not pass right of the tree."
    assert "mando" in flags(words, "MPO") and "mando" not in flags(words, "FPO")
    words = "OB (FPO): ISLAND GREEN.\nOB (MPO): Marked line right."
    assert "island" in flags(words, "FPO") and "island" not in flags(words, "MPO")


def test_a_label_on_the_drawing_decides_whose_mandatory_it_is():
    p = page("OB: Pond.\nMANDATORY: Discs must not enter the plane.", whole="(MPO ONLY)")
    assert reconcile.hole_facts(p, division="MPO")[0]["mando"] == 1
    assert reconcile.hole_facts(p, division="FPO")[0]["mando"] == 0


def test_rules_are_joined_from_box_label_and_summary():
    # Jonesboro 11: only on the drawing.  Parc des Familles 2: only in the summary.
    bare = page("PAR 3 FEET", "none", whole="FENCE LEFT &\nBEYOND IS OB")
    assert reconcile.hole_facts(bare)[0]["ob"] == 1
    assert reconcile.hole_facts(page("PAR 4 FEET", "none"))[0]["ob"] == 0
    assert reconcile.hole_facts(page("PAR 4", "none"), "OB: Marked property line right.")[0]["ob"] == 1


def test_an_unread_box_says_nothing_rather_than_no_rules():
    assert text.judge(["RULES & NOTES\n~~ xx"])[0] == "unread"
    assert text.judge(["PAR 3"], "Rules and Notes")[0] == "unread"
    assert text.judge(["the player receives one penalty throw"])[0] == "unread"
    assert text.judge(["PAR 3"], "PAR 3")[0] == "none"
    assert reconcile.hole_facts(page("RULES & NOTES", "unread"))[0] == {}
    assert reconcile.hole_facts(page("x", "unread"), "OB: Fence long.")[0] == {"ob": 1}


def test_a_first_rule_with_no_heading_leaves_the_rest_unknown():
    p = page("RULES & NOTES\nMarked line right; inside marked pond area.\nMANDATORY: Discs must not pass.")
    assert reconcile.hole_facts(p)[0] == {"mando": 1}


def test_a_course_with_no_rules_at_all_was_not_read():
    silent = [page("PAR 3", "none") for _ in range(18)]
    assert text.distrust_silence(silent) and {p["status"] for p in silent} == {"unread"}
    silent = [page("PAR 3", "none") for _ in range(17)] + [page("OB: Fence.")]
    assert not text.distrust_silence(silent) and silent[0]["status"] == "none"


def test_text_read_before_is_judged_by_today_s_rules():
    old = {"status": "none", "text": "PAR 3", "whole": "W", "all": "PAR 3\nOB: Fence long.\nW"}
    assert text._judged(old)["status"] == "rules"


def test_elevation_needs_one_change_that_its_axis_bears_out():
    assert text.elevation("ELEVATION PROFILE\n-53'\n-55\n0\n460\nRULES & NOTES") == -53
    assert text.elevation("ELEVATION PROFILE\n-53'\n0\n460\nRULES & NOTES") is None
    assert text.elevation("ELEVATION PROFILE\n+20'\n-15'\n25\n0\n400\nRULES") is None
    assert text.elevation("RULES & NOTES\nOB: 20' past the fence") is None


def layout(feet, **kw):
    return manifest.Layout(**{"season": 2026, "tournament_id": 9, "layout_id": 1, "course_id": 5,
                              "course_name": "C", "name": "L", "pars": (3,) * len(feet),
                              "feet": tuple(feet), "divisions": ("MPO",), **kw})


def test_a_book_is_matched_to_a_layout_by_the_distances_in_order():
    feet = [300.0 + 17 * i for i in range(18)]
    card = " ".join(f"{f:.0f}" for f in feet)
    pages = [card] + [f"PAR 3 {f:.0f} FEET" for f in feet] + ["sponsor"]
    pages[5] = "PAR 3 unreadable"
    assert text.bind(pages, layout(feet)) == {h: h for h in range(1, 19) if h != 5}
    assert text.bind(pages, layout(feet[::-1])) is None
    stray = ["PAR 300 FEET", *[""] * 7, *pages[2:]]         # hole 1's length on an early page
    assert text.bind(stray, layout(feet)) == {h: h + 6 for h in range(2, 19) if h != 5}
    metres = [f"{f / 3.28084:.1f} m" for f in feet]
    assert text.bind(metres, layout(feet)) == {h: h - 1 for h in range(1, 19)}


def test_summary_notes_by_hole_and_division():
    got = text.notes(["GENERAL\nOB: lines are white.\nHOLE-SPECIFIC NOTES\nHOLE 1 MPO\nOB: Pond.\n"
                      "HOLE 1 FPO\nOB: Fence.\nHOLE 2\nOB: Road.", "HOLE 17\nMANDATORY: Tree."])
    assert set(got) == {(1, "MPO"), (1, "FPO"), (2, ""), (17, "")}
    assert "Road" in got[2, ""] and "white" not in "".join(got.values())


def test_a_garbled_summary_heading_does_not_spill_into_the_hole_before():
    got = text.notes(["HOLE-SPECIFIC NOTES\nHOLE 5\nOB: Road.\nHOLE 6G\nOB: Creek.\nMANDATORY: Tree.\n"
                      "HOLE 12A\nHAZARD: Bunker.\nHOLES\nOB: Pond."])
    assert got == {(5, ""): "OB: Road.", (12, ""): "HAZARD: Bunker."}


def test_the_summary_can_say_whose_mandatory_it_is():
    p, also = page("MANDATORY: Discs must not pass."), "MANDATORY: (MPO ONLY) Discs must not pass."
    assert reconcile.hole_facts(p, also, "FPO")[0]["mando"] == 0
    assert reconcile.hole_facts(p, also, "MPO")[0]["mando"] == 1


def row(value, src, attribute="ob", hole=1):
    return {"course_id": "5", "layout_id": "1", "hole": str(hole), "attribute": attribute,
            "value": str(value), "source": src}


def test_merge_never_touches_a_row_entered_by_hand():
    rows, n = reconcile.merge([row(0, "manual:review")], [row(1, "caddie:dgpt_2026_text")])
    assert rows == [row(0, "manual:review")] and n["kept_by_hand"] == 1


def test_merge_prefers_this_season_s_page_and_keeps_a_rule_once_found():
    new = row(0, "caddie:dgpt_2026_text")
    assert reconcile.merge([row(1, "caddie:dgpt_2022_text")], [new])[0] == [new]
    assert reconcile.merge([row(1, "caddie:dgpt_2026_text")], [new])[0][0]["value"] == "1"


def test_merge_refuses_what_the_table_must_not_hold():
    for bad in (row(1, "caddie:x", "par4"), row("tall grass", "caddie:x"), row(1, "manual:x")):
        with pytest.raises(ValueError):
            reconcile.merge([], [bad])


def test_merge_sorts_courses_and_holes_as_numbers(tmp_path):
    new = [{**row(1, "caddie:x", hole=h), "course_id": c} for c, h in ((10, 1), (9, 10), (9, 2))]
    rows, _ = reconcile.merge([], new)
    reconcile.write(tmp_path / "t.csv", rows)
    assert [(int(r["course_id"]), int(r["hole"])) for r in reconcile.read_table(tmp_path / "t.csv")] \
        == [(9, 2), (9, 10), (10, 1)]


def test_schedule_links_both_spellings_and_drive_downloads():
    html = ('<a href="https://drive.google.com/file/d/AB-1/view?usp=x"><b>2026 Caddie Book</b> - Olympus</a>'
            '<a href="/x.pdf">2026 Caddy Book – Idlewild</a><a href="/t">Tickets</a>')
    got = discover.book_links(html, 2026)
    assert [b["course_name"] for b in got] == ["Olympus", "Idlewild"]
    assert "id=AB-1" in discover.pdf_url(got[0]["source_url"])
    assert discover.pdf_url("https://usdgc.com/usdgc-caddie-book/") is None


# ----------------------------------------------------------------- the looks

GOOD = {"hole": 4, "divisions_shown": ["MPO"], "wooded": 2, "ob_tight": 1, "green_ob": 0,
        "turn_right": -2, "carry": 0, "elevated_basket": 0, "hole_shape": "dogleg_left",
        "confidence": "high", "notes": ""}


def test_a_reading_outside_the_scales_is_refused():
    assert vision.check(GOOD, 4) == GOOD
    for bad in ({"hole": 5}, {"wooded": 4}, {"wooded": 1.5}, {"carry": True}, {"ob_tight": None},
                {"confidence": "sure"}, {"hole_shape": "bent"}):
        with pytest.raises(vision.Unusable):
            vision.check({**GOOD, **bad}, 4)
    assert set(vision.SCHEMA["required"]) == set(vision.SCHEMA["properties"]) == set(GOOD)


class FakeClient:
    def __init__(self, words, stop="end_turn"):
        self.answer = SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=words)])
        self.messages = self

    def stream(self, **request):
        self.request = request
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def get_final_message(self):
        return self.answer


def test_an_answer_cut_short_or_refused_is_not_a_reading(monkeypatch):
    import json
    monkeypatch.setattr(vision, "_picture", lambda path: "AAAA")
    fine = FakeClient(json.dumps(GOOD))
    assert vision.ask(fine, "m", None, 4, "FPO") == GOOD
    assert fine.request["output_config"]["format"]["schema"] is vision.SCHEMA
    assert "as FPO plays it" in fine.request["messages"][0]["content"][1]["text"]
    for stop in ("max_tokens", "refusal", "schema_enforcement_failed"):
        with pytest.raises(vision.Unusable):
            vision.ask(FakeClient(json.dumps(GOOD), stop), "m", None, 4, "MPO")
    with pytest.raises(vision.Unusable):
        vision.ask(FakeClient("{"), "m", None, 4, "MPO")


def test_asking_needs_a_model_named_and_a_yes(monkeypatch, tmp_path):
    monkeypatch.setattr(vision, "client", lambda: pytest.fail("asked without a yes"))
    monkeypatch.setattr(manifest, "local", lambda: tmp_path)
    with pytest.raises(SystemExit):
        cli.main(["vision", "--seasons", "2026"])
    f = tmp_path / "maps" / "746207" / "h01.jpg"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    with pytest.raises(SystemExit, match="costs money"):
        cli.main(["vision", "--seasons", "2026", "--layouts", "746207", "--model", "m",
                  "--table", str(tmp_path / "none.csv")])


def test_readings_from_a_csv_are_held_to_the_scales(tmp_path):
    f = tmp_path / "r.csv"
    f.write_text("layout_id,hole,wooded,carry\n7,1,2,\n")
    assert vision.read_csv(f) == {(7, 1): {"wooded": 2}}
    f.write_text("layout_id,hole,wooded\n7,1,5\n")
    with pytest.raises(vision.Unusable):
        vision.read_csv(f)


def test_nothing_optional_is_imported_until_used():
    code = ("import sys, dgpt.media.cli\n"
            "print([m for m in ('pymupdf', 'PIL', 'anthropic') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
