"""Find and download the hole maps and caddie books.

    hole maps      https://assets.pdga.com/{tournament}/hole-maps/{layout}/hole{N}.jpg
                   (403 where PDGA has none)
    caddie books   the PDFs linked from dgpt.com's schedule, mostly on Google Drive
"""
from __future__ import annotations

import csv
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

from .. import config
from . import manifest

MAP_URL = "https://assets.pdga.com/{tid}/hole-maps/{lid}/hole{hole}.jpg"
SCHEDULE_URL = ("https://www.dgpt.com/schedule/?eventCriteria=full_schedule"
                "&eventYear={year}&eventType=all")
DRIVE_URL = "https://drive.usercontent.google.com/download?id={id}&export=download&confirm=t"
BOOK_FIELDS = ["season", "tournament_id", "course_id", "course_name", "title", "source_url",
               "local_pdf", "pages", "layout_ids", "status"]
UA = {"User-Agent": "dgpt-forecast/1.0"}
WORKERS = 6


def books_csv() -> Path:
    return config.DATA_DIR / "media" / "caddie_books.csv"


def fetch(url: str, timeout: float = 90) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def _save(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + ".part")
    part.write_bytes(data)
    part.replace(path)          # never leaves half a file under the real name


# ------------------------------------------------------------------- maps

def download_maps(layouts) -> dict[int, int]:
    """{layout_id: how many of its holes have a map}. Skips what is on disk."""
    def get(job):
        lay, hole = job
        path = lay.map_path(hole)
        if path.exists():
            return True
        try:
            data = fetch(MAP_URL.format(tid=lay.tournament_id, lid=lay.layout_id, hole=hole))
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):        # no map; anything else is a failure to report
                return False
            raise
        if not data.startswith((b"\xff\xd8", b"\x89PNG")):
            raise ValueError(f"layout {lay.layout_id} hole {hole}: not an image")
        _save(path, data)
        return True

    with ThreadPoolExecutor(WORKERS) as pool:
        first = list(pool.map(get, [(lay, 1) for lay in layouts]))
        jobs = [(lay, h) for lay, ok in zip(layouts, first) if ok for h in lay.holes if h > 1]
        rest = list(pool.map(get, jobs))
    out = {lay.layout_id: int(ok) for lay, ok in zip(layouts, first)}
    for (lay, _), ok in zip(jobs, rest):
        out[lay.layout_id] += ok
    return out


# ------------------------------------------------------------------ books

class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self._href, self._text = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href, self._text = dict(attrs).get("href"), []

    def handle_data(self, data):
        if self._href:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


def book_links(html: str, season: int) -> list[dict]:
    """The schedule's caddie books, once each. The tour writes Caddie and Caddy."""
    page = _Links()
    page.feed(html)
    out = {}
    for url, text in page.links:
        if re.search(r"cadd(ie|y)[\s-]*(book|guide)", text, re.I):
            course = re.sub(r"^.*?book\s*[-–—]?\s*", "", text, flags=re.I)
            out.setdefault(url, {"season": season, "title": text, "source_url": url,
                                 "course_name": course})
    return list(out.values())


def pdf_url(url: str) -> str | None:
    """Where the PDF itself is, or None for a page that only links to one."""
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?.*?id=)([\w-]+)", url)
    if m:
        return DRIVE_URL.format(id=m[1])
    return url if url.lower().split("?")[0].endswith(".pdf") else None


def _pdf_name(book: dict) -> str:
    m = re.search(r"/d/([\w-]+)", book["source_url"])
    key = m[1] if m else re.sub(r"\W+", "_", book["source_url"].rsplit("/", 1)[-1])[:60]
    return f"{book['season']}_{key}.pdf"


def download_books(seasons) -> list[dict]:
    """Every book the schedule lists, with a status for each: ok, missing (the
    link is dead), not_pdf, page (a web page, not a file) or the error."""
    books = [b for y in seasons
             for b in book_links(fetch(SCHEDULE_URL.format(year=y)).decode("utf-8", "replace"), y)]

    def get(b):
        path = manifest.local() / "caddie_books" / _pdf_name(b)
        b = {**b, "local_pdf": path.name}
        url = pdf_url(b["source_url"])
        if url is None:
            return {**b, "local_pdf": "", "status": "page"}
        if not path.exists():
            try:
                data = fetch(url)
            except urllib.error.HTTPError as e:
                return {**b, "local_pdf": "", "status": "missing" if e.code == 404 else f"http {e.code}"}
            except (urllib.error.URLError, TimeoutError) as e:
                return {**b, "local_pdf": "", "status": f"failed: {getattr(e, 'reason', e)}"}
            if not data.startswith(b"%PDF-"):
                return {**b, "local_pdf": "", "status": "not_pdf"}
            _save(path, data)
        return {**b, "status": "ok"}

    with ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(get, books))


def write_books(books: list[dict]) -> None:
    path = books_csv()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, BOOK_FIELDS, restval="", lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(books, key=lambda b: (int(b["season"]), b["title"], b["source_url"])))


def read_books() -> list[dict]:
    with open(books_csv(), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))
