"""Which events are for women only, read off their names.

The PDGA's event feed says Am, Pro or Pro-Am and nothing about divisions, so a
women's event looks like any other to the Am planner. Their names nearly always
say it, so this goes by that: a women's word, or the Women's Global Event's
initials, with nothing that says men play too. It will miss an oddly named one,
and the page says so. When it is unsure it says no: an event wrongly hidden is
one a reader never learns of.
"""
from __future__ import annotations

import re

# The words an event uses for the women it is for.
FOR_WOMEN = re.compile(
    r"\b(?:women|womens|women's|woman's|ladies|ladies'|girls|gals|divas?|goddess(?:es)?|queens|lady|females?|femmes?|f[eé]minin|"
    r"throw pink|birdies (?:and|&) blossoms|queen of the northeast|sisters in|wge|cwe|damen|damer|kvinner|kvinder|naiset|naisten)\b", re.I)
# A women's event run beside an open one ("Spring Runoff + WGE") leaves it open.
BESIDE = re.compile(r"(?:\+|&|\band\b|\bwith\b)\s*(?:the\s+|a\s+)?(?:wge|cwe|women'?s global event|throw pink)\b", re.I)
# Men's divisions, or a list of divisions women's is only one of.
MEN_TOO = re.compile(
    r"\b(?:mpo|mp\d\d|ma\d\d?|men|men's|mens|mixed|coed|co-ed|kings?|knights?|king's|knight's|age[- ]protected|"
    r"(?:am|advanced|amateur|all),? women|masters?|juniors?|jr'?s?|doubles|triples|father'?s|dudes|gentlemen|lads)\b"
    r"|\bpro,|,\s*(?:am |all )?women\b", re.I)
# Played for women, or by a women's club, rather than only by women.
IN_AID = re.compile(r"\b(?:support(?:s|ing)?|benefit(?:s|t?ing)?|fundraiser|in honou?r of|international women's day)\b", re.I)
# "... presented by Lady Luck Discs" is the sponsor's name, not the event's.
SPONSOR = re.compile(r"[\s,(–-]*\b(?:presented|powered|sponsored|hosted|driven|brought to you|fueled|supported) by\b.*$", re.I)


def only(name: str) -> bool:
    """Whether an event of this name is for women only."""
    full = name.replace("’", "'").replace("`", "'")
    core = SPONSOR.sub("", full) or full
    said = FOR_WOMEN.search(core) or re.search(r"\b(?:WGE|CWE)\b", full)
    if not said:
        return False
    if MEN_TOO.search(core) or IN_AID.search(core):
        return False
    beside = BESIDE.search(full)
    if beside:
        # the initials are an addition; is there another women's word without them?
        return bool(FOR_WOMEN.search(BESIDE.sub(" ", core)))
    return True
