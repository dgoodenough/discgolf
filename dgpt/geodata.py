"""The planners' maps, home finder and airports, vendored.

Usage:
    python -m dgpt.geodata        # fetch the pinned packages, rebuild docs/geo/*.json

A one-shot builder, like dgpt/tourplan.py's network half: run by hand, its
output tracked. Nothing in the refresh calls it, because none of this changes
between seasons. It writes five static files the site fetches on demand:

  docs/geo/outline.json  US states, Canadian provinces, Mexico and the large
                         lakes as SVG paths, already projected (Albers equal-
                         area conic, kilometres) and simplified; the
                         projection's parameters travel with them, so the
                         page projects its pins with exactly the same numbers
  docs/geo/world.json    every other country's outline, unprojected: the page
                         centres a projection on wherever a trip flies to
  docs/geo/airports.json the world's airports with scheduled flights, for the
                         planners' Fly + rental estimates
  docs/geo/towns.json    every GeoNames town in the US, Canada and Mexico
                         (~29,000), with population to rank look-ups
  docs/geo/zips.json     every US ZIP code's centroid (~33,000), each with the
                         nearest town for its label

Why vendored rather than asked for: a home is someone's address. Shipping the
gazetteer means the page looks a home up on the reader's own device and sends
what they type nowhere; a live geocoder (Nominatim, Photon) would see every
query, and Nominatim's usage policy forbids type-ahead anyway. And a map drawn
from outlines needs no tile server, so it works offline through the service
worker and takes the site's own colours in both themes.

Sources, each fetched from the npm registry at a pinned version and checked
against the registry's own sha512 before anything is read:

  sane-topojson 4.0.0     Natural Earth 1:50m (public domain), as TopoJSON
  airports-json 1.0.0     OurAirports' medium and large airports, April 2023
                          (public domain)
  us-zip-centroids 1.2.0  the 2025 US Census ZCTA Gazetteer's internal points
                          (public domain)
  cities.json 1.1.67      GeoNames towns (CC-BY 4.0: credited on the page)
  all-the-cities 3.1.0    GeoNames cities1000, only for population

Canadian postal codes are not here: no openly licensed table of them was
reachable (the npm one does not say where its 900,000 codes come from, and
Canada Post licenses that data). A Canadian reader types a town.
"""
from __future__ import annotations

import base64
import collections
import csv
import hashlib
import io
import json
import math
import sys
import tarfile
import unicodedata
import urllib.request

from . import config, lands

OUT = config.REPO_ROOT / "docs" / "geo"
REGISTRY = "https://registry.npmjs.org"
UA = {"User-Agent": "dgpt-forecast-geodata/1.0 (+https://github.com/dgoodenough/discgolf)"}

PACKAGES = {
    "sane-topojson": ("4.0.0", "sha512-bJILrpBboQfabG3BNnHI2hZl52pbt80BE09u4WhnrmzuF2JbMKZdl62G5glXskJ46p+gxE2IzOwGj/awR4g8AA=="),
    "airports-json": ("1.0.0", "sha512-6RDODz+U6ehr+flO52OcIRaxSkjzcd7W7KTAMTgdvWTGP5TgY1ESzZ6RBPBsE29UR+vqlQejzbVR1dslAYdo+Q=="),
    "us-zip-centroids": ("1.2.0", "sha512-FBhjPmYqpMfBDP3EuRJZFSSDyKjKby/+JcRkWh2vj2F6XCVQjPJiXdfXqWAs9FISH03oK5Kzd0XkHrBLDp0Mtg=="),
    "cities.json": ("1.1.67", "sha512-OuaA9qvTo80d9uTvNAKNQKnXQSIxMHvzoBoxNC3uL+Lu49s5/y/rupm7bcNTEdw/KFCDvNL0eFeny+JJTudIqw=="),
    "all-the-cities": ("3.1.0", "sha512-Jx+mZR7lUVSX+qk785T3MRkAJYMvUpOmeNQSCbUl1WcCNpBUKJsQJ6uZzOl3/bWXVIUx1UhDFs8ASDHSI3rvzg=="),
}

# Albers equal-area conic for North America: standard parallels 30 and 55,
# centred on 96 W, 40 N; a sphere of the mean Earth radius, in kilometres.
PROJ = {"type": "albers", "lat1": 30.0, "lat2": 55.0, "lat0": 40.0, "lon0": -96.0, "R": 6371.0}
# Douglas-Peucker tolerance on the projected outlines: well under a pixel at
# the zoom a trip is drawn at (a few hundred km across 600 px).
TOLERANCE_KM = 1.5
MIN_RING_KM2 = 40          # islands smaller than this are dropped
MIN_LAKE_KM2 = 400
# Land drawn for context beyond the US and Canada (whose states and provinces
# come from `subunits`): Mexico, Central America and the nearer Caribbean.
OTHER_LAND = {"MEX", "GTM", "BLZ", "HND", "SLV", "NIC", "CUB", "BHS", "JAM", "HTI", "DOM", "PRI"}
# The default view: the lower 48 and the Canadian south, where the events are.
DEFAULT_VIEW = {"lat": (24.5, 50.5), "lon": (-125.0, -66.5)}

# The rest of the world, in hundredths of a degree: for a map a few hundred km
# across, with the coastline smoothed to ~5 km. Names go on the countries with
# enough events for a reader to be looking at one.
WORLD_TOLERANCE_DEG = 0.05
WORLD_MIN_RING_DEG2 = 0.02
WORLD_SKIP = {"USA", "CAN", "ATA"}         # outline.json has the first two
WORLD_NAMES = {
    "NOR": "Norway", "SWE": "Sweden", "FIN": "Finland", "DNK": "Denmark", "ISL": "Iceland", "EST": "Estonia",
    "LVA": "Latvia", "LTU": "Lithuania", "DEU": "Germany", "POL": "Poland", "CZE": "Czechia", "AUT": "Austria",
    "CHE": "Switzerland", "FRA": "France", "BEL": "Belgium", "NLD": "Netherlands", "ESP": "Spain",
    "PRT": "Portugal", "ITA": "Italy", "SVN": "Slovenia", "HRV": "Croatia", "HUN": "Hungary", "SVK": "Slovakia",
    "GBR": "United Kingdom", "IRL": "Ireland", "AUS": "Australia", "NZL": "New Zealand", "JPN": "Japan",
    "KOR": "South Korea", "TWN": "Taiwan", "THA": "Thailand", "MYS": "Malaysia", "PHL": "Philippines",
    "ZAF": "South Africa", "COL": "Colombia", "BRA": "Brazil", "ARG": "Argentina", "CRI": "Costa Rica"}

# The airports with nonstops to most of their part of the world: the FAA's large
# hubs, Canada's big four and the big ones abroad. Everywhere else, the page
# counts a connection (docs/js/tourplan-fly.js).
HUBS = set("""
    ATL AUS BNA BOS BWI CLT DCA DEN DFW DTW EWR FLL HNL IAD IAH JFK LAS LAX LGA MCO MDW MIA MSP ORD PDX PHL PHX SAN SEA
    SFO SLC TPA YUL YVR YYC YYZ MEX PTY BOG GRU EZE SCL
    ARN CPH HEL OSL KEF LHR LGW MAN DUB AMS BRU FRA MUC CDG ZRH VIE MAD BCN LIS FCO MXP WAW PRG BUD ATH IST
    DXB DOH SIN KUL BKK HKG TPE NRT HND ICN MNL DEL SYD MEL BNE PER AKL JNB CPT NBO ADD CAI""".split())

CA_PROVINCE = {"01": "AB", "02": "BC", "03": "MB", "04": "NB", "05": "NL", "07": "NS", "08": "ON",
               "09": "PE", "10": "QC", "11": "SK", "12": "YT", "13": "NT", "14": "NU"}
# GeoNames' Mexican state codes (INEGI's numbering) -> the ISO 3166-2 codes
# the PDGA files Mexican events under (NLE, JAL, GUA, ...).
MX_STATE = dict(zip([f"{i:02d}" for i in range(1, 33)], [
    "AGU", "BCN", "BCS", "CAM", "CHP", "CHH", "COA", "COL", "CMX", "DUR", "GUA", "GRO", "HID", "JAL",
    "MEX", "MIC", "MOR", "NAY", "NLE", "OAX", "PUE", "QUE", "ROO", "SLP", "SIN", "SON", "TAB", "TAM",
    "TLA", "VER", "YUC", "ZAC"]))
# Few planner events are in Mexico; its smaller towns would be a third of
# the file for almost no reader.
MX_MIN_POP = 5000
# Puerto Rico, the Virgin Islands and the Pacific territories: no planner
# event is there, and their ZIPs would only clutter a look-up.
TERRITORY_ZIP3 = {"006", "007", "008", "009", "969"}


# ------------------------------------------------------------------ fetch

def fetch(name: str) -> bytes:
    """The package's tarball, refused unless it matches the pinned sha512."""
    version, integrity = PACKAGES[name]
    meta = json.load(urllib.request.urlopen(urllib.request.Request(f"{REGISTRY}/{name}/{version}", headers=UA),
                                            timeout=60))
    blob = urllib.request.urlopen(urllib.request.Request(meta["dist"]["tarball"], headers=UA), timeout=120).read()
    got = "sha512-" + base64.b64encode(hashlib.sha512(blob).digest()).decode()
    if got != integrity:
        raise ValueError(f"{name}@{version}: tarball does not match its pinned sha512")
    return blob


def member(tarball: bytes, path: str) -> bytes:
    """One file out of an npm tarball, read in memory (nothing is extracted)."""
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as t:
        f = t.extractfile(f"package/{path}")
        if f is None:
            raise FileNotFoundError(path)
        return f.read()


# ------------------------------------------------------------- projection

def _albers_consts(p=PROJ):
    r = math.radians
    n = (math.sin(r(p["lat1"])) + math.sin(r(p["lat2"]))) / 2
    c = math.cos(r(p["lat1"])) ** 2 + 2 * n * math.sin(r(p["lat1"]))
    rho0 = p["R"] * math.sqrt(c - 2 * n * math.sin(r(p["lat0"]))) / n
    return n, c, rho0


def project(lat: float, lon: float, p=PROJ) -> tuple[float, float]:
    """(lat, lon) -> SVG (x, y) in km: x east, y south (SVG's y grows downward)."""
    n, c, rho0 = _albers_consts(p)
    rho = p["R"] * math.sqrt(max(0.0, c - 2 * n * math.sin(math.radians(lat)))) / n
    theta = n * math.radians(lon - p["lon0"])
    return rho * math.sin(theta), -(rho0 - rho * math.cos(theta))


def unproject(x: float, y: float, p=PROJ) -> tuple[float, float]:
    """The inverse of `project` (the page's tap-to-place-home)."""
    n, c, rho0 = _albers_consts(p)
    yy = -y
    rho = math.hypot(x, rho0 - yy)
    theta = math.atan2(x, rho0 - yy)
    lat = math.degrees(math.asin(max(-1.0, min(1.0, (c - (rho * n / p["R"]) ** 2) / (2 * n)))))
    return lat, p["lon0"] + math.degrees(theta / n)


# --------------------------------------------------------------- outlines

def decode_arcs(topo: dict) -> list[list[tuple[float, float]]]:
    """TopoJSON's quantised, delta-encoded arcs as (lon, lat) lists."""
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    out = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        out.append(pts)
    return out


def simplify(pts: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Douglas-Peucker, endpoints kept (so arcs shared by two states still meet)."""
    if len(pts) < 3:
        return list(pts)
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = pts[i], pts[j]
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy)
        best, at = -1.0, -1
        for k in range(i + 1, j):
            px, py = pts[k]
            d = (abs(dy * px - dx * py + x2 * y1 - y2 * x1) / L) if L else math.hypot(px - x1, py - y1)
            if d > best:
                best, at = d, k
        if best > tol:
            keep[at] = True
            stack += [(i, at), (at, j)]
    return [p for p, k in zip(pts, keep) if k]


def _area(ring) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]))) / 2


def _ring(idx: list[int], arcs: list[list[tuple[float, float]]]) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for a in idx:
        seg = arcs[a] if a >= 0 else arcs[~a][::-1]
        pts += seg if not pts else seg[1:]
    return pts


def _view(p: dict, lats, lons) -> list[int]:
    """The projected box [x, y, w, h] around a lat/lon one."""
    corners = [project(lat, lons[0] + i * (lons[1] - lons[0]) / 8, p) for lat in lats for i in range(9)]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    return [round(min(xs)), round(min(ys)), round(max(xs) - min(xs)), round(max(ys) - min(ys))]


def world(topo: dict) -> list[dict]:
    """Each country's rings as "dlon dlat dlon dlat ..." in 0.01 degrees, every
    pair a step from the last point (the first from 0,0)."""
    arcs = [simplify(a, WORLD_TOLERANCE_DEG) for a in decode_arcs(topo)]
    out = []
    for g in topo["objects"]["countries"]["geometries"]:
        if g.get("id") in WORLD_SKIP:
            continue
        rings = []
        for poly in _polygons(g):
            for idx in poly:
                ring = _ring(idx, arcs)
                if len(ring) < 4 or _area(ring) * math.cos(math.radians(ring[0][1])) < WORLD_MIN_RING_DEG2:
                    continue
                pts = [(round(x * 100), round(y * 100)) for x, y in ring]
                rings.append(" ".join(f"{b[0] - a[0]} {b[1] - a[1]}" for a, b in zip([(0, 0)] + pts, pts)))
        if rings:
            f = {"r": rings}
            if g.get("id") in WORLD_NAMES:
                f["n"] = WORLD_NAMES[g["id"]]
            out.append(f)
    return out


def airports(rows: list[dict]) -> dict[str, list[list]]:
    """land -> [code, lat, lon, size: 2 a hub, 1 large, 0 not], for every airport with scheduled
    service. By land (dgpt/lands.py), since nobody drives to one over water."""
    out = collections.defaultdict(list)
    for r in rows:
        code = r["iata_code"].strip()
        if r["scheduled_service"] != "yes" or len(code) != 3:
            continue
        land = lands.land_iso(r["iso_country"], r["iso_region"].split("-")[-1])
        out[land].append([code, round(float(r["latitude_deg"]), 2), round(float(r["longitude_deg"]), 2),
                          2 if code in HUBS else int(r["type"] == "large_airport")])
    return {k: sorted(v) for k, v in sorted(out.items())}


def _polygons(geom: dict) -> list[list[list[int]]]:
    if geom.get("type") == "Polygon":
        return [geom["arcs"]]
    if geom.get("type") == "MultiPolygon":
        return geom["arcs"]
    return []


def centroid(ring) -> tuple[float, float]:
    """A ring's area centroid: where a state's label goes."""
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        f = x1 * y2 - x2 * y1
        a += f
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    if not a:
        return ring[0]
    return cx / (3 * a), cy / (3 * a)


def path(rings: list[list[tuple[float, float]]]) -> str:
    """SVG path data: an absolute first point per ring, then relative steps,
    all at 0.1 km (the deltas are of rounded points, so nothing drifts)."""
    out = []
    for ring in rings:
        q = [(round(x * 10), round(y * 10)) for x, y in ring]
        steps = [q[0]] + [b for a, b in zip(q, q[1:]) if b != a]
        if len(steps) < 3:
            continue
        f = lambda v: f"{v / 10:g}"
        d = [f"M{f(steps[0][0])} {f(steps[0][1])}l"]
        d.append(" ".join(f"{f(b[0] - a[0])} {f(b[1] - a[1])}" for a, b in zip(steps, steps[1:])))
        out.append("".join(d) + "z")
    return "".join(out)


def outline(topo: dict, tol: float = TOLERANCE_KM) -> dict:
    arcs = [simplify([project(lat, lon) for lon, lat in a], tol) for a in decode_arcs(topo)]

    def feature(geom, min_km2):
        rings = []
        for poly in _polygons(geom):
            for k, idx in enumerate(poly):
                ring = _ring(idx, arcs)
                if len(ring) >= 4 and (_area(ring) >= min_km2 or k == 0 and len(poly) == 1):
                    rings.append(ring)
        return rings

    land = []
    for g in topo["objects"]["subunits"]["geometries"]:
        rings = feature(g, MIN_RING_KM2)
        if rings:
            big = max(rings, key=_area)
            land.append({"id": g["id"], "c": "US" if g["properties"]["gu"] == "USA" else "CA", "d": path(rings),
                         "l": [round(v) for v in centroid(big)], "a": round(sum(map(_area, rings)))})
    other = []
    for g in topo["objects"]["countries"]["geometries"]:
        if g.get("id") in OTHER_LAND:
            rings = feature(g, MIN_RING_KM2)
            if rings:
                other.append({"id": g["id"], "d": path(rings)})
    lakes = []
    for g in topo["objects"]["lakes"]["geometries"]:
        rings = [r for r in feature(g, MIN_LAKE_KM2) if _area(r) >= MIN_LAKE_KM2]
        if rings:
            lakes.append(path(rings))
    return {
        "meta": {"source": "Natural Earth 1:50m (public domain), via sane-topojson "
                           f"{PACKAGES['sane-topojson'][0]}",
                 "projection": PROJ, "tolerance_km": tol, "units": "km"},
        "view": _view(PROJ, DEFAULT_VIEW["lat"], DEFAULT_VIEW["lon"]),
        "land": land, "other": other, "lakes": lakes,
    }


# ------------------------------------------------------------------ places

def _varint(b: bytes, i: int) -> tuple[int, int]:
    r = s = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 0x7F) << s
        if x < 0x80:
            return r, i
        s += 7


def read_all_the_cities(blob: bytes) -> list[dict]:
    """all-the-cities' cities.pbf: length-prefixed messages; coordinates are
    zig-zag deltas from the previous city, in 1e-5 degrees."""
    zz = lambda n: (n >> 1) ^ -(n & 1)
    strings = {2: "name", 3: "country", 8: "adminCode"}
    i, out, lat, lon = 0, [], 0, 0
    while i < len(blob):
        n, i = _varint(blob, i)
        end, c = i + n, {"population": 0}
        while i < end:
            key, i = _varint(blob, i)
            tag, wire = key >> 3, key & 7
            if wire == 2:
                ln, i = _varint(blob, i)
                if tag in strings:
                    c[strings[tag]] = blob[i:i + ln].decode("utf-8")
                i += ln
            elif wire == 0:
                v, i = _varint(blob, i)
                if tag == 9:
                    c["population"] = v
                elif tag == 10:
                    lon += zz(v)
                    c["lon"] = lon / 1e5
                elif tag == 11:
                    lat += zz(v)
                    c["lat"] = lat / 1e5
            else:
                raise ValueError(f"cities.pbf: unexpected wire type {wire}")
        out.append(c)
    return out


def norm(s: str) -> str:
    """Folded for matching: no accents, no case."""
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def _km(a, b) -> float:
    r = math.pi / 180
    h = (math.sin((b[0] - a[0]) * r / 2) ** 2
         + math.cos(a[0] * r) * math.cos(b[0] * r) * math.sin((b[1] - a[1]) * r / 2) ** 2)
    return 12742 * math.asin(math.sqrt(h))


def towns(cities: list[dict], admin1: list[dict], populous: list[dict]) -> list[list]:
    """[name, region, lat, lon, population/100] for the US, Canada and Mexico.
    Region is the state or province's postal abbreviation, or a Mexican
    state's ISO code (what the PDGA's event places use)."""
    mx_names = {a["code"][3:]: a["name"] for a in admin1 if a["code"].startswith("MX.")}
    if set(mx_names) != set(MX_STATE):
        raise ValueError("GeoNames' Mexican state codes are not INEGI's 01-32")
    pop = collections.defaultdict(list)
    for c in populous:
        if c.get("country") in ("US", "CA", "MX") and "lat" in c:
            pop[(c["country"], c.get("adminCode", ""), norm(c["name"]))].append(c)
    rows, seen = [], set()
    for c in cities:
        cc = c["country"]
        if cc not in ("US", "CA", "MX"):
            continue
        region = (c["admin1"] if cc == "US" else CA_PROVINCE.get(c["admin1"]) if cc == "CA"
                  else MX_STATE.get(c["admin1"]))
        if not region:
            continue
        lat, lon = round(float(c["lat"]), 3), round(float(c["lng"]), 3)
        key = (c["name"], region, round(lat, 1), round(lon, 1))
        if key in seen:
            continue
        seen.add(key)
        near = [p["population"] for p in pop.get((cc, c["admin1"], norm(c["name"])), ())
                if _km((lat, lon), (p["lat"], p["lon"])) <= 20]
        p100 = round(max(near, default=0) / 100)
        if cc == "MX" and p100 * 100 < MX_MIN_POP:
            continue
        rows.append([c["name"].replace("|", "/"), region, lat, lon, p100])
    rows.sort(key=lambda r: (r[1], r[2], r[3], r[0]))
    return rows


def pack_towns(rows: list[list]) -> dict:
    """{region: "name|dlat|dlon|pop100;..."}: rows sorted by latitude within a
    region, coordinates in hundredths of a degree as deltas from the row
    before (a few digits each), which is what gets the file to ~1/3 the size.
    docs/js/geo.js unpacks it."""
    out = collections.defaultdict(list)
    last = {}
    for name, region, lat, lon, p100 in rows:
        la, lo = round(lat * 100), round(lon * 100)
        pla, plo = last.get(region, (0, 0))
        out[region].append(f"{name}|{la - pla}|{lo - plo}|{p100 or ''}")
        last[region] = (la, lo)
    return {r: ";".join(v) for r, v in out.items()}


def unpack_towns(packed: dict) -> list[list]:
    """The inverse of pack_towns (the tests' check that the page can read it)."""
    rows = []
    for region, blob in packed.items():
        la = lo = 0
        for item in blob.split(";"):
            name, dla, dlo, p = item.split("|")
            la, lo = la + int(dla), lo + int(dlo)
            rows.append([name, region, la / 100, lo / 100, int(p or 0)])
    return rows


def zips(table: str) -> list[list]:
    """[zip, lat, lon] for the 50 states and DC, in ZIP order. (The page labels
    a ZIP with its nearest town when one is picked.)"""
    out = []
    for row in csv.DictReader(io.StringIO(table)):
        z = row["zip"].strip()
        if len(z) != 5 or not z.isdigit() or z[:3] in TERRITORY_ZIP3 or z == "96799":
            continue
        out.append([z, round(float(row["lat"]), 2), round(float(row["lng"]), 2)])
    out.sort()
    return out


def pack_zips(rows: list[list]) -> str:
    """"dzip|dlat|dlon;..." in ZIP order: neighbouring ZIPs are neighbours on
    the ground, so the coordinate deltas (hundredths of a degree) are short."""
    out, pz, pla, plo = [], 0, 0, 0
    for z, lat, lon in rows:
        iz, la, lo = int(z), round(lat * 100), round(lon * 100)
        out.append(f"{iz - pz}|{la - pla}|{lo - plo}")
        pz, pla, plo = iz, la, lo
    return ";".join(out)


def unpack_zips(blob: str) -> list[list]:
    rows, z, la, lo = [], 0, 0, 0
    for item in blob.split(";"):
        dz, dla, dlo = item.split("|")
        z, la, lo = z + int(dz), la + int(dla), lo + int(dlo)
        rows.append([f"{z:05d}", la / 100, lo / 100])
    return rows


# ------------------------------------------------------------------- write

def _dump(name: str, obj) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    (OUT / name).write_text(text + "\n", encoding="utf-8")
    return len(text.encode())


def build() -> str:
    maps = fetch("sane-topojson")
    topo = json.loads(member(maps, "dist/north-america_50m.json"))
    cj = fetch("cities.json")
    town_rows = towns(json.loads(member(cj, "cities.json")), json.loads(member(cj, "admin1.json")),
                      read_all_the_cities(member(fetch("all-the-cities"), "cities.pbf")))
    zip_rows = zips(member(fetch("us-zip-centroids"), "data/zip_centroids.csv").decode())
    o = outline(topo)
    n1 = _dump("outline.json", o)
    n4 = _dump("world.json", {
        "meta": {"source": "Natural Earth 1:50m (public domain), via sane-topojson "
                           f"{PACKAGES['sane-topojson'][0]}",
                 "format": "rings as 'dlon dlat ...' steps in 0.01 degrees (dgpt/geodata.py world)"},
        "countries": world(json.loads(member(maps, "dist/world_50m.json")))})
    air = airports(json.loads(member(fetch("airports-json"), "data/airports.json")))
    n5 = _dump("airports.json", {
        "meta": {"source": "OurAirports (public domain), via airports-json "
                           f"{PACKAGES['airports-json'][0]}: scheduled service, April 2023",
                 "format": "land (dgpt/lands.py) -> [code, lat, lon, 2 for a hub (dgpt/geodata.py HUBS), 1 for a large airport]"},
        "airports": air})
    n2 = _dump("towns.json", {
        "meta": {"source": f"GeoNames (CC-BY 4.0), via cities.json {PACKAGES['cities.json'][0]}; "
                           f"population from all-the-cities {PACKAGES['all-the-cities'][0]}",
                 "format": "region -> 'name|dlat|dlon|pop100;...', coordinates in 0.01 degree deltas "
                           "down each region's rows (dgpt/geodata.py pack_towns)"},
        "regions": pack_towns(town_rows)})
    n3 = _dump("zips.json", {
        "meta": {"source": "2025 US Census ZCTA Gazetteer internal points (public domain), via "
                           f"us-zip-centroids {PACKAGES['us-zip-centroids'][0]}",
                 "format": "'dzip|dlat|dlon;...' in ZIP order, 0.01 degree deltas (dgpt/geodata.py pack_zips)"},
        "rows": pack_zips(zip_rows)})
    return (f"geodata: outline {len(o['land'])} states/provinces + {len(o['other'])} countries + "
            f"{len(o['lakes'])} lakes ({n1 // 1024} KB), {len(town_rows)} towns ({n2 // 1024} KB), "
            f"{len(zip_rows)} ZIPs ({n3 // 1024} KB), world ({n4 // 1024} KB), "
            f"{sum(map(len, air.values()))} airports ({n5 // 1024} KB)")


if __name__ == "__main__":
    print(build())
    sys.exit(0)
