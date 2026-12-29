"""The planners' map outlines and offline look-up (dgpt/geodata.py, docs/geo/)."""
import base64
import hashlib
import io
import json
import re
import tarfile

import pytest

from dgpt import geodata, lands

GEO = geodata.OUT


@pytest.mark.parametrize("lat,lon", [(38.4039, -96.18166), (49.28, -123.12), (25.77, -80.19),
                                     (64.84, -147.72), (19.43, -99.13), (45.5, -73.57)])
def test_projection_round_trips(lat, lon):
    x, y = geodata.project(lat, lon)
    assert geodata.unproject(x, y) == pytest.approx((lat, lon), abs=1e-9)


def test_projection_orientation():
    """North is up (SVG y grows south), east is right, the centre is near 0."""
    cx, cy = geodata.project(40, -96)
    assert abs(cx) < 1e-9 and abs(cy) < 1e-9
    assert geodata.project(48, -96)[1] < 0 < geodata.project(30, -96)[1]
    assert geodata.project(40, -80)[0] > 0 > geodata.project(40, -110)[0]
    # an equal-area map in km: Kansas City to St. Louis is ~380 km on the ground
    a, b = geodata.project(39.10, -94.58), geodata.project(38.63, -90.20)
    assert 360 < ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 < 400


def test_simplify_keeps_ends_and_corners():
    line = [(0, 0), (1, 0.01), (2, 0), (3, 0.02), (4, 0), (4, 4)]
    assert geodata.simplify(line, 0.5) == [(0, 0), (4, 0), (4, 4)]
    assert geodata.simplify([(0, 0), (1, 1)], 5) == [(0, 0), (1, 1)]


def _points(d: str) -> list[tuple[float, float]]:
    """Read back geodata.path's 'M x y l dx dy ... z' rings."""
    out = []
    for ring in re.findall(r"M([^l]+)l([^z]*)z", d):
        x, y = map(float, ring[0].split())
        out.append((x, y))
        nums = list(map(float, ring[1].split()))
        for dx, dy in zip(nums[::2], nums[1::2]):
            x, y = x + dx, y + dy
            out.append((x, y))
    return out


def test_path_is_exact_at_its_precision():
    ring = [(100.04, -20.06), (150.12, -20.0), (150.0, 30.33), (99.96, 30.0)]
    got = [v for p in _points(geodata.path([ring])) for v in p]
    assert got == pytest.approx([100.0, -20.1, 150.1, -20.0, 150.0, 30.3, 100.0, 30.0], abs=1e-6)


def test_pack_round_trips():
    towns = [["Emporia", "KS", 38.40, -96.18, 246], ["Topeka", "KS", 39.05, -95.69, 1260],
             ["Milton", "ON", 43.52, -79.88, 1100], ["Monterrey", "NLE", 25.67, -100.31, 11000]]
    back = geodata.unpack_towns(geodata.pack_towns(towns))
    assert sorted(back) == sorted(towns)
    zips = [["01001", 42.06, -72.63], ["01002", 42.38, -72.52], ["99950", 55.54, -131.43]]
    assert geodata.unpack_zips(geodata.pack_zips(zips)) == zips


def _pbf_city(name, country, admin, pop, lat, lon, prev=(0, 0)):
    def varint(n):
        out = b""
        while True:
            b = n & 0x7F
            n >>= 7
            out += bytes([b | (0x80 if n else 0)])
            if not n:
                return out
    zz = lambda n: (n << 1) ^ (n >> 63)
    field = lambda tag, wire: varint(tag << 3 | wire)
    s = lambda tag, v: field(tag, 2) + varint(len(v.encode())) + v.encode()
    body = (field(1, 0) + varint(zz(7)) + s(2, name) + s(3, country) + s(8, admin) + field(9, 0) + varint(pop)
            + field(10, 0) + varint(zz(round(lon * 1e5) - prev[1])) + field(11, 0) + varint(zz(round(lat * 1e5) - prev[0])))
    return varint(len(body)) + body


def test_read_all_the_cities():
    blob = (_pbf_city("Emporia", "US", "KS", 24649, 38.4039, -96.18166)
            + _pbf_city("Topeka", "US", "KS", 126587, 39.04833, -95.67804, prev=(3840390, -9618166)))
    got = geodata.read_all_the_cities(blob)
    assert [(c["name"], c["population"]) for c in got] == [("Emporia", 24649), ("Topeka", 126587)]
    assert (got[1]["lat"], got[1]["lon"]) == pytest.approx((39.04833, -95.67804))


def test_towns_regions_population_and_mexico_floor():
    admin1 = [{"code": f"MX.{i:02d}", "name": f"S{i}"} for i in range(1, 33)]
    cities = [
        {"name": "Emporia", "lat": "38.4039", "lng": "-96.18166", "country": "US", "admin1": "KS"},
        {"name": "Milton", "lat": "43.51681", "lng": "-79.88294", "country": "CA", "admin1": "08"},
        {"name": "Monterrey", "lat": "25.67507", "lng": "-100.31847", "country": "MX", "admin1": "19"},
        {"name": "Aldea", "lat": "25.1", "lng": "-100.1", "country": "MX", "admin1": "19"},       # too small
        {"name": "Paris", "lat": "48.85", "lng": "2.35", "country": "FR", "admin1": "11"},
    ]
    populous = [{"name": "Emporia", "country": "US", "adminCode": "KS", "population": 24649, "lat": 38.40, "lon": -96.18},
                {"name": "Monterrey", "country": "MX", "adminCode": "19", "population": 1135512,
                 "lat": 25.67, "lon": -100.31},
                {"name": "Aldea", "country": "MX", "adminCode": "19", "population": 1200, "lat": 25.1, "lon": -100.1}]
    rows = geodata.towns(cities, admin1, populous)
    assert {(r[0], r[1], r[4]) for r in rows} == {("Emporia", "KS", 246), ("Milton", "ON", 0),
                                                 ("Monterrey", "NLE", 11355)}


def test_zips_drop_territories():
    table = "zip,lat,lng\n00601,18.18,-66.75\n96799,-14.3,-170.7\n96910,13.46,144.75\n66801,38.4207,-96.1863\n"
    assert geodata.zips(table) == [["66801", 38.42, -96.19]]


def test_fetch_refuses_a_tarball_that_does_not_match(monkeypatch):
    blob = io.BytesIO()
    with tarfile.open(fileobj=blob, mode="w:gz") as t:
        data = b"hello"
        info = tarfile.TarInfo("package/x.txt")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    tgz = blob.getvalue()

    class R:
        def __init__(self, b): self.b = b
        def read(self): return self.b
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake(req, timeout=0):
        url = req.full_url
        return R(json.dumps({"dist": {"tarball": "https://registry.example/x.tgz"}}).encode()
                 if not url.endswith(".tgz") else tgz)
    monkeypatch.setattr(geodata.urllib.request, "urlopen", fake)
    good = "sha512-" + base64.b64encode(hashlib.sha512(tgz).digest()).decode()
    monkeypatch.setitem(geodata.PACKAGES, "x", ("1.0.0", good))
    assert geodata.member(geodata.fetch("x"), "x.txt") == b"hello"
    monkeypatch.setitem(geodata.PACKAGES, "x", ("1.0.0", "sha512-AAAA"))
    with pytest.raises(ValueError):
        geodata.fetch("x")


# ---------------------------------------------------- the tracked files

def test_outline_file():
    o = json.loads((GEO / "outline.json").read_text())
    assert o["meta"]["projection"] == geodata.PROJ        # the page projects pins with these
    ids = {f["id"] for f in o["land"]}
    assert len(ids) == 64 and {"KS", "TX", "AK", "HI", "DC", "ON", "BC", "QC"} <= ids
    assert {f["id"] for f in o["other"]} >= {"MEX"}
    assert len(o["lakes"]) > 20
    kansas = next(f for f in o["land"] if f["id"] == "KS")
    x, y = geodata.project(38.5, -98.4)                  # middle of Kansas
    assert abs(kansas["l"][0] - x) < 60 and abs(kansas["l"][1] - y) < 60
    vx, vy, vw, vh = o["view"]
    for lat, lon in [(47.6, -122.3), (25.8, -80.2), (43.7, -79.4)]:   # Seattle, Miami, Toronto in view
        px, py = geodata.project(lat, lon)
        assert vx <= px <= vx + vw and vy <= py <= vy + vh


def test_place_files():
    towns = geodata.unpack_towns(json.loads((GEO / "towns.json").read_text())["regions"])
    by = {(r[0], r[1]): r for r in towns}
    assert by[("Emporia", "KS")][4] > 200 and by[("Toronto", "ON")][4] > 20000
    assert ("Monterrey", "NLE") in by and ("Milton", "ON") in by
    assert len(towns) > 20000
    zips = {r[0]: r for r in geodata.unpack_zips(json.loads((GEO / "zips.json").read_text())["rows"])}
    assert len(zips) > 33000 and not any(z[:3] in geodata.TERRITORY_ZIP3 for z in zips)
    e = zips["66801"]
    assert geodata._km((e[1], e[2]), (38.40, -96.18)) < 10


def test_files_stay_small():
    """What a phone fetches: the outline with the first map, the towns on the
    first use of a home box, the ZIPs only once digits are typed."""
    limits = {"outline.json": 260_000, "towns.json": 500_000, "zips.json": 330_000, "world.json": 200_000,
              "airports.json": 100_000}
    for name, limit in limits.items():
        assert (GEO / name).stat().st_size < limit, name


def test_world_and_airports_files():
    """Every country the DGPT visits is outlined, and every land with events can be flown to."""
    world = json.loads((GEO / "world.json").read_text())
    assert {"Norway", "Sweden", "Finland", "Estonia", "Latvia", "Australia", "Japan"} <= {c.get("n") for c in world["countries"]}
    for c in world["countries"]:
        for ring in c["r"]:
            v = [int(x) for x in ring.split()]
            lon, lat = sum(v[::2]) - v[-2], sum(v[1::2]) - v[-1]
            assert len(v) >= 8 and -18100 <= lon <= 18100 and -9000 <= lat <= 9000
    air = json.loads((GEO / "airports.json").read_text())["airports"]
    codes = {a[0] for rows in air.values() for a in rows}
    assert geodata.HUBS <= codes and {"MHK", "TLL", "TKU", "GOT"} <= codes
    assert {a[0] for a in air["BALTIC"]} >= {"TLL", "RIX", "VNO"} and "HNL" in {a[0] for a in air["HI"]}
    assert set(lands.ISO.values()) - {iso for iso in lands.ISO.values() if lands.land_iso(iso) in air} <= {"GL"}
