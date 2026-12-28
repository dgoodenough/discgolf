"""What only a look at the hole map can tell: trees, bend, how OB squeezes it.

Two ways in, one strict check on both:

    ask()      sends the picture to the Claude API and gets the ratings back
    read_csv() takes readings made some other way (by a person, or by Claude
               in a session), one row a hole

The scales are the ones the ratings already in the table were made on, so new
readings can sit beside them. Asking costs money, so the command line needs
the model named and says how many pictures it will send first.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import math
from pathlib import Path

SHAPES = ("straight", "dogleg_left", "dogleg_right", "s_curve", "island")
CONFIDENCE = ("low", "medium", "high")
# {attribute: (allowed values, what they mean)}
SCALES = {
    "wooded": ((0, 1, 2, 3), "0 open flight; 1 scattered trees, or trees along one side only; "
               "2 trees lining both sides, or a wooded landing area or green; "
               "3 continuous, tight woods from tee to basket"),
    "ob_tight": ((0, 1, 2, 3), "how much the OB lines squeeze the normal line of play. 0 no OB, or "
                 "nowhere near the throw; 1 one side only, or well wide; 2 both sides with room, or "
                 "one side hugging the line; 3 a narrow strip, an island or a small target"),
    "green_ob": ((0, 1, 2, 3), "OB near the basket, judged by the circles drawn round it. 0 none "
                 "inside the circles; 1 clips the outer circle; 2 near the basket on one side; "
                 "3 all or nearly all the way round"),
    "turn_right": ((-2, -1, 0, 1, 2), "where the basket sits compared with straight off the tee, as "
                   "the thrower sees it. -2 a dogleg or hard finish left; -1 bends or finishes left; "
                   "0 straight, or bends that cancel out; 1 right; 2 a dogleg or hard finish right"),
    "carry": ((0, 1, 2), "OB or water a throw must fly over to stay in play. 0 nothing to clear; "
              "1 on a later throw, or avoidable; 2 the drive has to clear it"),
    "elevated_basket": ((0, 1), "1 only if the map shows the basket raised on a mound, wall or stand"),
}
# readings the table may hold; the rest of a reading is description
ATTRIBUTES = tuple(SCALES)
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["hole", "divisions_shown", *SCALES, "hole_shape", "confidence", "notes"],
    "properties": {
        "hole": {"type": "integer", "description": "the hole number printed on the page"},
        "divisions_shown": {"type": "array", "items": {"type": "string", "enum": ["MPO", "FPO"]}},
        **{k: {"type": "integer", "enum": list(v), "description": d} for k, (v, d) in SCALES.items()},
        "hole_shape": {"type": "string", "enum": list(SHAPES)},
        "confidence": {"type": "string", "enum": list(CONFIDENCE)},
        "notes": {"type": "string", "description": "one short sentence on anything unusual, or empty"},
    },
}
MAX_TOKENS = 16000
LONG_EDGE = 1568        # larger pictures are shrunk on arrival anyway


class Unusable(ValueError):
    """A reading that must not reach the table."""


def prompt(division: str) -> str:
    return ("This is a disc golf hole map from a tournament caddie book. T marks a tee, a white, blue "
            "or red basket the target, white lines and dotted areas out of bounds (OB), and the pale "
            "band the usual line of play. Where MPO (blue) and FPO (red) have their own tee or basket, "
            f"rate the hole as {division} plays it. Rate only what the picture shows, by the scale in "
            "each field. Trees behind the tee or far from the line of play do not count.")


def check(reading, hole: int) -> dict:
    """The reading if every field is allowed and it is about this hole."""
    if not isinstance(reading, dict):
        raise Unusable("not an object")
    if reading.get("hole") != hole:
        raise Unusable(f"read hole {reading.get('hole')!r} off the map of hole {hole}")
    for k, (allowed, _) in SCALES.items():
        v = reading.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or v not in allowed:
            raise Unusable(f"{k} is {v!r}, not one of {allowed}")
    if reading.get("hole_shape") not in SHAPES:
        raise Unusable(f"hole_shape is {reading.get('hole_shape')!r}")
    if reading.get("confidence") not in CONFIDENCE:
        raise Unusable(f"confidence is {reading.get('confidence')!r}")
    return reading


def _picture(path: Path) -> str:
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((LONG_EDGE, LONG_EDGE))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
    return base64.standard_b64encode(buf.getvalue()).decode("ascii")


def ask(client, model: str, path: Path, hole: int, division: str, effort: str = "medium") -> dict:
    """One hole's reading from the Claude API, checked. Raises Unusable when
    the answer was refused, cut short or outside the scales."""
    with client.messages.stream(
        model=model, max_tokens=MAX_TOKENS,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": _picture(path)}},
            {"type": "text", "text": prompt(division)}]}],
    ) as stream:
        answer = stream.get_final_message()
    if answer.stop_reason != "end_turn":
        raise Unusable(f"stopped early: {answer.stop_reason}")
    text = "".join(b.text for b in answer.content if b.type == "text")
    try:
        return check(json.loads(text), hole)
    except json.JSONDecodeError as e:
        raise Unusable(f"not JSON: {e}") from e


def client():
    """The API client, which finds its own credentials."""
    import anthropic
    return anthropic.Anthropic()


def read_csv(path: Path) -> dict[tuple[int, int], dict]:
    """{(layout_id, hole): {attribute: value}} from a file with the columns
    layout_id, hole and any of the scales. Blank cells are left out."""
    out = {}
    with open(path, newline="", encoding="utf-8") as f:
        for n, r in enumerate(csv.DictReader(f), 2):
            got = {}
            for k, (allowed, _) in SCALES.items():
                if (r.get(k) or "").strip():
                    v = float(r[k])
                    if math.isnan(v) or v not in allowed:
                        raise Unusable(f"{path} line {n}: {k} is {r[k]}, not one of {allowed}")
                    got[k] = int(v)
            out[int(r["layout_id"]), int(r["hole"])] = got
    return out
