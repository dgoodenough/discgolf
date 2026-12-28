"""Hole facts read off the tour's own hole maps (`python -m dgpt.media`).

    manifest.py              the archived layouts: what a map or book must match
    caddie_discover.py       finds and downloads hole maps and caddie books
    caddie_parse_text.py     their printed rules, distance and elevation, by OCR
    caddie_parse_vision.py   what only a look can tell: trees, bend, OB squeeze
    reconcile.py             merges it all into the attribute table

PDGA Live serves each hole's page of the caddie book as an image, filed under
its layout and hole, so that is the main source: nothing has to be matched up.
The PDFs linked from dgpt.com's schedule fill in layouts with no maps. Nearly
all of them since 2025 are pictures with no text, so they are read by OCR too
and matched to a layout by the distances printed on their pages.

Run by hand, never by the unattended pipeline. Needs requirements-media.txt,
imported only when used. Downloads and OCR text go in local_media/ (ignored by
git); the tracked results are data/media/*.csv and the attribute table.
"""
