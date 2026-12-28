"""What is printed about a hole: its rules, its distance, its elevation.

A rule can be in any of three places, and in only one of them:

    the rules box      in a bottom corner of the hole's page, left or right
    a label            on the drawing itself ("FENCE LEFT & BEYOND IS OB")
    the summary        the book's HOLE-SPECIFIC NOTES page

OCR reads each and `reconcile` takes the union. The one mistake to avoid is
reading a failure as "no rules", since an unread box would say there is no OB.
So a page is `none` only when looks at both corners and the whole page all
find no rules box, and `unread` (no facts at all) when a box is there but its
words did not come out.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import manifest

TESSDATA_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{ref}/eng.traineddata"
TESSDATA_REF = "4.1.0"
FLAGS = ("ob", "water", "island", "mando", "hazard")
PANEL = 0.44           # a panel's share of the page's width
SMALL = 700            # a picture narrower than this is too blurred to say "none"
VERSION = 3            # bump when the looks change, so cached text is read again

# ---------------------------------------------------------------- the words

_HEAD = re.compile(
    r"(?P<kind>\bOB\b|\bOut[ -]?of[ -]?Boun\w*|\bHAZARDS?\b|\bHazards?\b"
    r"|\b(?:(?:DOUBLE|TRIPLE|Double|Triple) )?(?:MANDATOR(?:Y|IES)|Mandator(?:y|ies))\b"
    r"|\bDROP (?:ZONES?|SPOTS?)(?: \d)?\b|\bDrop (?:Zones?|Spots?)(?: \d)?\b|\bDZ(?: ?\d)?\b"
    r"|\bNOTES?\b|\bNotes?\b|\bREMINDER\b|\bReminder\b|\bREQUIRED ?RELIEF(?: AREAS?)?\b"
    r"|\bAdditional Relief from the Director\b|\bCASUAL(?: WATER)?\b)"
    r"\s*(?:(?P<div>\((?:MPO|FPO)[^)]*\))\s*[:;]|[:;]\s*(?P<div2>\((?:MPO|FPO)(?: only)?\))?"
    r"|(?:\S{1,3}\s+)?\((?:Rule )?80\d\.\d[^)]*\)?)"
    # Pro Worlds 2025 wrote sentences: "OB all the way on the right (road)."
    r"|(?P<plain>(?-i:(?:(?<=^)|(?<=[.!)] )|(?<=LAYOUT ))OB)) (?=(?:on|all|around|in|at|left|right|long|behind)\b)", re.I)
_BOX = re.compile(r"RULES?\s*(?:&|8|and|-)?\s*(?:NOTES|MPO|FPO)|Hole (?:Rules|Notes)|\b80[46]\.\d\d"
                  r"|penalty throw|\brestricted (?:space|plane|area)|\bin-?bounds\b", re.I)
_TITLE = re.compile(r"RULES?\s*(?:&|8|and)?\s*NOTES|Hole (?:Rules|Notes):?|\b[MF]PO LAYOUT", re.I)
_WATER = re.compile(r"\b(water|ponds?|creek\w*|lakes?|river|stream|canal|lagoon|brook)\b", re.I)
# a target you must land on; an OB patch in the middle of a fairway is not one
_ISLAND = re.compile(r"\bisland (?:green|fairway)|\bdouble island|\boutside\b[^.]*\bislands?\b", re.I)
_LABEL = re.compile(r"\b(?:is|are) (?:all )?OB\b(?!\s*[:;])", re.I)
_PLANE = re.compile(r"\brestricted (?:space|plane)", re.I)        # only a mandatory has one
_DRY = re.compile(r"casual(?:\s+water)?", re.I)
_KIND = (("ob", ("OB", "OUT")), ("hazard", ("HAZARD",)), ("mando", ("MANDATOR", "DOUBLE", "TRIPLE")),
         ("dz", ("DROP", "DZ")), ("relief", ("REQUIRED", "ADDITIONAL", "CASUAL")),
         ("note", ("NOTE", "REMINDER")))


def tidy(text: str) -> str:
    """OCR text on one line: soft line breaks undone, usual slips put right."""
    text = text.replace("’", "'").replace("‘", "'").replace("—", "-").replace("–", "-")
    lines = [ln.strip() for ln in text.splitlines()]
    text = " ".join(ln for ln in lines if re.search(r"\w{2}|\d", ln))
    text = re.sub(r"\+\s*[\]\[|lI](?=\s|$)", "+1", text)
    text = re.sub(r"(?<![A-Za-z])[\dO0Q]?[O0Q][B8]\s*[:;][_\s-]*(?=[A-Z(])", "OB: ", text)
    return re.sub(r"\s+", " ", text).strip()


def sections(text: str) -> list[tuple[str, str, str]]:
    """[(kind, "MPO" / "FPO" / "", words)] of a rules box, in the order printed."""
    text = tidy(text)
    heads = list(_HEAD.finditer(text))
    out = []
    for m, nxt in zip(heads, heads[1:] + [None]):
        word = (m["kind"] or m["plain"]).upper()
        kind = next(k for k, starts in _KIND if word.startswith(starts))
        words = text[m.end():nxt.start() if nxt else len(text)].strip(" -:|")
        div = (m["div"] or m["div2"] or "").upper()
        if not div:
            lead = re.match(r"\(?(MPO|FPO) only\)?[:\s]*", words, re.I)
            div = lead[0].upper() if lead else ""
        both = "MPO" in div and "FPO" in div
        out.append((kind, "" if both else next((d for d in ("MPO", "FPO") if d in div), ""), words))
    return out


def flags(secs, division: str = "MPO") -> dict[str, int]:
    """The five 0/1 flags for a division, from the rules box's sections."""
    mine = [(k, w) for k, d, w in secs if d in ("", division)]

    def words(kind):
        return " ".join(w for k, w in mine if k == kind)
    ob = words("ob")
    return {"ob": int(any(k == "ob" for k, _ in mine)),
            "water": int(any(k == "ob" for k, _ in mine)
                         and bool(_WATER.search(_DRY.sub("", f"{ob} {words('dz')}")))),
            "island": int(bool(_ISLAND.search(f"{ob} {words('hazard')}"))),
            "mando": int(any(k == "mando" or _PLANE.search(w) for k, w in mine)),
            "hazard": int(any(k == "hazard" for k, _ in mine))}


def distrust_silence(pages: list[dict]) -> bool:
    """A course where not one hole shows a rule was not read, whatever each
    page said: every "none" becomes `unread`, in place. True if that happened."""
    if len(pages) < 9 or any(p["status"] == "rules" for p in pages):
        return False
    for p in pages:
        p["status"] = "unread"
    return True


def lost_heading(text: str) -> bool:
    """Whether a rules box opens with words under no heading: the first rule's
    heading did not come out, so its kind is unknown."""
    text = tidy(text)
    head = _HEAD.search(text)
    titles = [m.end() for m in _TITLE.finditer(text) if head and m.end() <= head.start()]
    return bool(titles) and len(re.findall(r"[A-Za-z]{3,}", text[titles[-1]:head.start()])) >= 4


def drop_zone(secs, division: str = "MPO") -> str:
    """'must' where a missed throw has to go to it, 'may' where it is a choice."""
    w = " ".join(w for k, d, w in secs if k in ("dz", "mando") and d in ("", division))
    if not re.search(r"\bDZ|drop (zone|spot)", w, re.I) and not any(k == "dz" for k, _, _ in secs):
        return ""
    return "may" if re.search(r"\bmay\b|optional", w, re.I) else "must"


def elevation(text: str) -> int | None:
    """Tee to basket in feet, when the profile prints one change and its axis
    bears it out (the axis runs to the next round number past it). Profiles
    with several changes need a look: OCR cannot tell which is the basket's."""
    m = re.search(r"ELEVATION PROFILE(.*?)(RULES|HOLE RULES|$)", tidy(text), re.I)
    if not m:
        return None
    printed = re.findall(r"(?<![\d.,])([+-])\s?(\d{1,3})\s?['/\"`]", m[1])
    if len(printed) != 1:
        return None
    size = int(printed[0][1])
    axis = [int(x) for x in re.findall(r"(?<![\d.,])-?(\d{1,3})(?![\d'/\"`.,])", m[1])]
    if not any(size <= a <= size + 10 for a in axis):
        return None
    return size if printed[0][0] == "+" else -size


def lengths(text: str) -> list[float]:
    """Every distance printed, in feet: '650', '198.1 m', '1,020', '804 ft'."""
    out = []
    for num, unit in re.findall(r"(?<![\d.,+'-])(\d{1,2},\d{3}|\d{2,4}(?:\.\d)?)\s*(m\b|™)?", text):
        v = float(num.replace(",", ""))
        out.append(v * 3.28084 if unit else v)
    return out


def length_seen(text: str, feet: float) -> bool:
    return any(abs(x - feet) <= 2.5 for x in lengths(text))


# ----------------------------------------------------------------- the looks

def tessdata() -> str:
    """The folder with Tesseract's English data, downloaded once."""
    path = manifest.local() / "tessdata" / "eng.traineddata"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(TESSDATA_URL.format(ref=TESSDATA_REF), timeout=60) as r:
            path.write_bytes(r.read())
    return str(path.parent)


def _ocr(image, data: str) -> str:
    import pymupdf
    buf = io.BytesIO()
    image.save(buf, "PNG", icc_profile=None)
    pdf = pymupdf.Pixmap(buf.getvalue()).pdfocr_tobytes(language="eng", tessdata=data)
    with pymupdf.open("pdf", pdf) as doc:
        return doc[0].get_text()


def _look(image, data: str, side: str, top: float, width: int) -> str:
    """OCR of a panel at the page's left or right edge, or of the whole page."""
    from PIL import Image
    w, h = image.size
    x0, x1 = {"left": (0, PANEL), "right": (1 - PANEL, 1), "whole": (0, 1)}[side]
    part = image.crop((int(w * x0), int(h * top), int(w * x1), h))
    return _ocr(part.resize((width, int(part.height * width / part.width)), Image.LANCZOS), data)


def _white_ink(image, data: str) -> str:
    """OCR of the whole page's white lettering only: the small labels on the
    drawing, which are lost against the trees otherwise."""
    from PIL import Image, ImageChops
    r, g, b = image.resize((2600, int(image.height * 2600 / image.width)), Image.LANCZOS).split()
    low = ImageChops.darker(ImageChops.darker(r, g), b)
    return _ocr(low.point(lambda v: 0 if v > 205 else 255).convert("RGB"), data)


def judge(corners: list[str], whole: str = "") -> tuple[str, str]:
    """(status, text) from the looks at one page: `rules` with the look that
    found the most sections, `none`, or `unread`."""
    best = max(corners, key=lambda t: (len(sections(t)), len(tidy(t))))
    if sections(best):
        return "rules", best
    return ("unread" if any(_BOX.search(t) for t in [*corners, whole]) else "none"), best


def label(whole: str) -> bool:
    """Whether the drawing itself says something is OB."""
    return bool(_LABEL.search(tidy(whole)))


def one_division(whole: str) -> str:
    """The division named on the drawing ("(MPO ONLY)"), if just one is."""
    named = {d.upper() for d in re.findall(r"\(?\b(MPO|FPO) only\b", whole, re.I)}
    return named.pop() if len(named) == 1 else ""


def read_image(image, data: str) -> dict:
    """OCR of one hole's page, more looks being taken until its rules come out.
    `all` keeps every look: the distance can be in a different panel."""
    corners, whole = [], ""
    # a box of one line sits at the very bottom, and only a close look finds it
    for side, top, width in (("left", 0.30, 1100), ("right", 0.60, 1300),
                             ("left", 0.80, 1300), ("right", 0.80, 1300)):
        corners.append(_look(image, data, side, top, width))
        if sections(corners[-1]):
            break
    status, text = judge(corners)
    kinds = sections(text)
    # the drawing's own labels matter where the box gives no OB, or a
    # mandatory that may be one division's only
    if not any(k == "ob" for k, _, _ in kinds) or any(k == "mando" and not d for k, d, _ in kinds):
        whole = _white_ink(image, data)
    if status != "rules":
        whole += "\n" + _look(image, data, "whole", 0, 1800)
        status, text = judge(corners, whole)
    if status == "unread":
        corners += [_look(image, data, side, top, 1700) for side in ("left", "right")
                    for top in (0.62, 0.85)]
        status, text = judge(corners, whole)
    return {"status": status, "text": text, "whole": whole, "all": "\n".join([*corners, whole])}


def _one_thread() -> None:
    """Set up an OCR worker: one process per core beats Tesseract's threads,
    and its chatter about specks goes to a log (errors still reach the caller)."""
    os.environ["OMP_THREAD_LIMIT"] = "1"
    log = os.open(manifest.local() / "ocr.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    os.dup2(log, 2)


def _judged(page: dict) -> dict:
    """A page read before, judged again, so better word rules reach old text."""
    corners = page["all"][:len(page["all"]) - len(page["whole"])]
    looks = [page["text"]] if sections(page["text"]) else [page["text"], corners]
    status, best = judge(looks, page["whole"])
    return {**page, "status": status, "text": best}


def _read_map(job) -> dict:
    path, data = job
    from PIL import Image
    raw = Path(path).read_bytes()
    key = hashlib.sha256(raw + bytes([VERSION])).hexdigest()[:24]
    cache = manifest.local() / "text" / f"{key}.json"
    with Image.open(io.BytesIO(raw)) as im:
        if cache.exists():
            out = _judged(json.loads(cache.read_text(encoding="utf-8")))
        else:
            out = read_image(im.convert("RGB"), data)
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(out), encoding="utf-8")
        if out["status"] == "none" and im.width < SMALL:
            out["status"] = "unread"
    return out


def read_maps(layouts, workers: int = 4) -> dict[tuple[int, int], dict]:
    """{(layout_id, hole): {status, text, whole, all}} for every map on disk."""
    keys = [(lay.layout_id, h, lay.map_path(h)) for lay in layouts for h in lay.holes]
    keys = [k for k in keys if k[2].exists()]
    same = {}                       # MPO's and FPO's maps are often one picture
    for _, _, p in keys:
        same.setdefault(hashlib.sha256(p.read_bytes()).hexdigest(), p)
    data = tessdata()
    with ProcessPoolExecutor(workers, initializer=_one_thread) as pool:
        read = dict(zip(same, pool.map(_read_map, [(str(p), data) for p in same.values()],
                                       chunksize=8)))
    return {(lid, h): read[hashlib.sha256(p.read_bytes()).hexdigest()] for lid, h, p in keys}


# ------------------------------------------------------------------- books

def notes(pages: list[str]) -> dict[tuple[int, str], str]:
    """{(hole, "MPO" / "FPO" / ""): words} from the book's HOLE-SPECIFIC NOTES,
    which start under that heading and can run on to the next page."""
    out: dict[tuple[int, str], str] = {}
    text = "\n".join(pages)
    m = re.search(r"HOLE[- ]SPECIFIC (?:RULES|NOTES)", text, re.I)
    if not m:
        return out
    # every HOLE line ends the hole before it, even one whose number is garbled
    # ("HOLE 6G" for 6 is; that one's words are dropped, not given to a guess)
    parts = re.split(r"(?m)^\W*HOLE[ \t]*(\S[^\n:;.]{0,14}?)?[ \t]*[:.]?[ \t]*$", text[m.end():])
    for head, words in zip(parts[1::2], parts[2::2]):
        n = re.fullmatch(r"(\d{1,2})[AB]?\W*(?:(MPO|FPO)(?: ONLY)?\W*)?", head or "")
        if n and 1 <= int(n[1]) <= 18 and sections(words):
            k = int(n[1]), n[2] or ""
            out[k] = f"{out.get(k, '')}\n{words}".strip()
    return out


def _pages(path: Path):
    """[(text or None, image maker)] for each page of a PDF."""
    import pymupdf
    from PIL import Image
    with pymupdf.open(path) as doc:
        for page in doc:
            def image(page=page, width=1700):
                zoom = width / page.rect.width
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
                return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            text = page.get_text()
            yield (text if len(text.strip()) > 40 else None), image


def _columns(image, data: str) -> str:
    """A page of notes, set in two columns: each read down in turn."""
    w, h = image.size
    return "\n".join(_ocr(image.crop(box), data)
                     for box in ((0, 0, w // 2, h), (w // 2, 0, w, h)))


def _read_book(job) -> list[dict]:
    """[{text, columns}] a page: the whole page's words, and for a page of
    notes the words column by column."""
    path, data = Path(job[0]), job[1]
    cache = manifest.local() / "text" / f"book_{path.stem}_{VERSION}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    out = []
    for text, image in _pages(path):
        real = text is not None
        if not real:
            text = _ocr(image(width=1500), data)
        many = len(re.findall(r"\bHOLE\s*\d", text)) > 1 or "SPECIFIC" in text.upper()
        out.append({"text": text, "real": real,
                    "columns": (text if real else _columns(image(), data)) if many else ""})
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


def read_books(paths, workers: int = 4) -> list[list[dict]]:
    """Each book's pages. Text is used where the PDF has it, OCR where a page
    is a picture (nearly all of them since 2025)."""
    data = tessdata()
    with ProcessPoolExecutor(workers, initializer=_one_thread) as pool:
        return list(pool.map(_read_book, [(str(p), data) for p in paths]))


def _read_page(job) -> dict:
    path, number, data = Path(job[0]), job[1], job[2]
    cache = manifest.local() / "text" / f"page_{path.stem}_{number}_{VERSION}.json"
    if cache.exists():
        return _judged(json.loads(cache.read_text(encoding="utf-8")))
    for i, (text, image) in enumerate(_pages(path)):
        if i == number:
            if text is not None:
                status, best = judge([text])
                out = {"status": status, "text": best, "whole": "", "all": text}
            else:
                out = read_image(image(), data)
            break
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


def read_book_holes(jobs, workers: int = 4) -> list[dict]:
    """The hole pages [(pdf, page number)], read like hole maps."""
    data = tessdata()
    with ProcessPoolExecutor(workers, initializer=_one_thread) as pool:
        return list(pool.map(_read_page, [(str(p), n, data) for p, n in jobs], chunksize=4))


def bind(text: list[str], layout, need: float = 0.7) -> dict[int, int] | None:
    """{hole: page number} when a book is this layout's: its hole pages come in
    order, and the layout's own length is printed on at least `need` of them.
    Holes whose length OCR missed are left out: books mix MPO's pages with
    FPO's, so a page's place in the book does not say whose it is."""
    n, holes = len(text), list(layout.holes)
    best = [[0] * (n + 1) for _ in range(len(holes) + 1)]       # longest run in order
    hit = [[length_seen(t, layout.feet[h - 1]) for t in text] for h in holes]
    for j in range(n):                  # a scorecard has every hole's distance
        if sum(row[j] for row in hit) > 4:
            for row in hit:
                row[j] = False
    for i in range(len(holes) - 1, -1, -1):
        for j in range(n - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1],
                             1 + best[i + 1][j + 1] if hit[i][j] else 0)
    if best[0][0] < need * len(holes):
        return None
    out, i, j = {}, 0, 0
    while i < len(holes) and j < n:
        if hit[i][j] and best[i][j] == 1 + best[i + 1][j + 1]:
            out[holes[i]] = j
            i, j = i + 1, j + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    # hole pages sit together: a match far from the rest is a chance number
    # on a map or a sponsor's page near the front
    runs, last = [[]], None
    for h, page in out.items():
        if last and page - last[1] > 4 * (h - last[0]):
            runs.append([])
        runs[-1].append(h)
        last = h, page
    return {h: out[h] for h in max(runs, key=len)}
