#!/usr/bin/env python3
"""Compile an offline address book from OpenStreetMap: streets, house numbers, cities, notable places.

    python3 -I pipeline/places.py data/osm/israel-and-palestine-latest.osm.pbf --gtfs data/gtfs.zip --out data/places.bin.gz

Streets get their city from the nearest transit stop (the GTFS stop_desc carries
the city), addresses from their own addr:city when present. Names are Hebrew, with
the English name beside it where OpenStreetMap has one (name:en; 90% of streets) and,
for cities, where the feed's translations.txt has one. A street is its ways: addresses
that spell its name another way are folded into it (variants.py). Output is the usual
container: u32 header length, JSON header (names), typed-array sections.
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict

import osmium

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import container
import english
import variants
from common import log, member, haversine

FORMAT_VERSION = 10  # 2: English names beside the Hebrew (streets, places, cities); 3: everyday places too (food, shops, hotels...);
                     # 4: an address joins a street of its name only in its city or nearby (street_for);
                     # 5: Overture's everyday places beside OpenStreetMap's (--overture);
                     # 6: public bodies' places too (--public), Overture from confidence 0.5. The number is what the
                     #    workflow's --check compares: a new number makes the next nightly build rebuild the book at once
                     #    instead of waiting out the weekly cache;
                     # 7: every street, place and city has an English name: the source's, else one made by english.py;
                     # 8: an entry takes the book's English for its Hebrew name before any is made (whole_names);
                     # 9: a spelling is learned only from an English word no other word of the name owns (רכבת is not Beit);
                     # 10: one street, one entry: a name's words in any order are one name (name_key), a street made by
                     #     addresses alone is folded into the street it stands along (variants.py), a street row may
                     #     carry a sixth field (other names it is found by), a building's address is listed once
STREET_TYPES = {"primary", "primary_link", "secondary", "secondary_link", "tertiary", "tertiary_link", "unclassified",
                "residential", "living_street", "pedestrian", "road", "service", "footway", "path", "cycleway", "track"}
POI_TAGS = {
    "amenity": {"hospital", "clinic", "university", "college", "library", "townhall", "cinema", "theatre", "courthouse",
                "police", "community_centre", "marketplace", "bus_station", "ferry_terminal", "conference_centre"},
    "shop": {"mall", "department_store", "supermarket"},
    "leisure": {"park", "stadium", "sports_centre", "beach_resort", "nature_reserve", "water_park"},
    "tourism": {"attraction", "museum", "zoo", "theme_park", "viewpoint", "aquarium"},
    "railway": {"station"},
    "aeroway": {"aerodrome", "terminal"},
    "natural": {"beach"},
    "historic": {"archaeological_site", "castle", "monument"},
    "office": {"government"},
    "healthcare": {"hospital"},
    "public_transport": {"station"},
}
# Everyday places a rider goes to by name: food and drink, hotels, shops, services, schools, synagogues, offices.
# The search ranks them below the landmarks above, level with streets, so a street search is not buried in shops.
# Left out: kinds that are rarely named or rarely a destination by transit (fuel, parking, playgrounds, benches).
EVERYDAY_TAGS = {
    "amenity": {"restaurant", "cafe", "fast_food", "bar", "pub", "ice_cream", "food_court", "nightclub", "pharmacy", "bank",
                "post_office", "school", "kindergarten", "place_of_worship", "arts_centre", "events_venue", "dentist", "doctors",
                "veterinary", "bicycle_rental", "car_rental"},
    "tourism": {"hotel", "hostel", "guest_house", "gallery"},
    "leisure": {"fitness_centre", "swimming_pool", "garden"},
    "shop": None,     # any named shop
    "office": None,   # any named office (people go to work there)
}
CITY_RE = re.compile(r"עיר:\s*(.*?)\s*רציף:")
PUNCT = re.compile(r"[.'\"״׳`/()\-,:]+")
INNER_QUOTE = re.compile(r"(?<=[^\W\d_])['\"״׳`]+(?=[^\W\d_])")   # a quote inside a word (הל"ה, ג'וליס) belongs to it


def norm(s):
    return re.sub(r"\s+", " ", PUNCT.sub(" ", INNER_QUOTE.sub("", s.lower()))).strip()


def name_key(name):
    """What makes two street names one name outright, with nothing else asked: the same words, in any order (ויצמן
    חיים and חיים ויצמן, פתאיה, הרב and הרב פתאיה: Tel Aviv's and Bnei Brak's own lists put the surname first)."""
    return " ".join(sorted(norm(name).split()))


def hebrew_name(tags):
    return tags.get("name:he") or tags.get("name") or ""


def english_name(tags):
    return (tags.get("name:en") or "").strip()


def read_city_translations(zf):
    """City names in English from the feed's translations.txt (pre-2020 layout: trans_id, lang, translation)."""
    out = {}
    if "translations.txt" not in set(zf.namelist()):
        return out
    with member(zf, "translations.txt") as f:
        for r in csv.DictReader(f):
            if (r.get("lang") or "").strip().upper() == "EN" and r.get("trans_id") and r.get("translation"):
                out[r["trans_id"].strip()] = r["translation"].strip()
    return out


# An address joins a street of its name only in its own city, or close by: the same name in another city is another
# street. (Before 2026-10-31 an address whose name matched a single street anywhere joined it: Tel Aviv's Begin Road
# numbers, whose ways are mapped without "Derech", joined Tiberias's Derech Menachem Begin, 106 km away; 2,770
# addresses on 213 streets sat over 10 km from their street, and were named and found under the wrong city.)
NEAR_M = 5000


def place_key(city, lat, lon):
    """What groups the ways and addresses of one street besides its name: its city, or where no city is known (no
    stop with one within 1.5 km: much of Gaza and the West Bank) a square of about 5 km, so that same-named streets
    far apart stay apart (they had been one street with its middle averaged across the region)."""
    return city or f"@{round(lat * 20)},{round(lon * 20)}"


def city_of_key(k):
    """The city a street is shown with: its key's city, none for a square."""
    return "" if k.startswith("@") else k


def street_for(name, key, city, lat, lon, by_name, street_list, street_index, city_near):
    """The index in street_list of the street an address at (lat, lon) on `name` (its name_key: `key`) belongs to: one
    of that name in the address's city (the city its point is in, as streets get theirs, or its own addr:city), else
    the nearest one of that name within NEAR_M of its middle, else a new street of that name in that city, made at
    this address (the next address of it then joins it). Where no city is known, the address's square (place_key)
    stands for it. by_name and street_index are kept up to date. A street made here has no way of its own: if it is
    another spelling of a street that has, variants.fold puts it back."""
    c = place_key(city_near(lat, lon) or city, lat, lon)
    cands = by_name.get(key, [])
    same = [i for cc, i in cands if cc in (c, city or c)]
    if same:
        return same[0]
    near = [(haversine(lat, lon, street_list[i][2], street_list[i][3]), i) for _, i in cands]
    near = [x for x in near if x[0] <= NEAR_M]
    if near:
        return min(near)[1]
    at = (key, c)
    if at not in street_index:
        street_index[at] = len(street_list)
        street_list.append([name, city_of_key(c), round(lat, 6), round(lon, 6), ""])
        by_name[key].append((c, street_index[at]))
    return street_index[at]


# Another source's places join those already listed where they are lacking: one with the same name (Hebrew or English,
# normalised, or one name the start of the other: "ארומה" and "ארומה דיזנגוף") within SAME_M of a listed place is the
# same place. Sources are added in order (OpenStreetMap, Overture, public bodies), so the first listing names a place.
SAME_M = 150


def same_name(a, b):
    return bool(a and b) and (a == b or a.startswith(b + " ") or b.startswith(a + " "))


def add_places(poi_list, path, city_near):
    """Add a source's places (a file of pipeline/overture.py or pipeline/public.py: {"places": [[name, name_en, kind,
    lat, lon], ...]}) to poi_list ([name, kind, city, lat, lon, name_en]) where no place of the same name is within
    SAME_M; returns how many were added."""
    import gzip
    with gzip.open(path, "rt", encoding="utf-8") as f:
        places = json.load(f)["places"]
    cell = 0.002   # about 200 m
    grid = defaultdict(list)
    for p in poi_list:
        grid[(int(p[3] / cell), int(p[4] / cell))].append((p[3], p[4], norm(p[0]), norm(p[5] or "")))
    added = 0
    for name, en, kind, lat, lon in places:
        names = [x for x in (norm(name), norm(en or "")) if x]
        cy, cx = int(lat / cell), int(lon / cell)
        dup = any(
            haversine(lat, lon, olat, olon) <= SAME_M and any(same_name(n, o) for n in names for o in (ohe, oen))
            for dy in (-1, 0, 1) for dx in (-1, 0, 1) for olat, olon, ohe, oen in grid.get((cy + dy, cx + dx), ())
        )
        if dup:
            continue
        poi_list.append([name, kind, city_near(lat, lon), round(lat, 6), round(lon, 6), en or ""])
        grid[(cy, cx)].append((lat, lon, norm(name), norm(en or "")))   # the source's own repeats too
        added += 1
    return added


def format_of(path):
    """The format version of a compiled address book, or -1."""
    try:
        return int(container.read_header(path).get("format", -1))
    except Exception:
        return -1


def split_number(s):
    """'4א' -> (4, 'א'); '12-14' -> (12, '-14'); 'בלי' -> None"""
    m = re.match(r"^\s*(\d{1,5})\s*(.*)$", s)
    if not m:
        return None
    return int(m.group(1)), m.group(2).strip()[:4]


class Handler(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.streets = []     # (name, lat, lon, name_en, the way's line: [(lat, lon)])
        self.addresses = []   # (street, number, suffix, city, lat, lon)
        self.pois = []        # (name, kind, lat, lon, name_en)
        self.n = 0

    def _poi(self, tags):
        for key, values in POI_TAGS.items():
            v = tags.get(key)
            if v and v in values:
                return f"{key}={v}"
        for key, values in EVERYDAY_TAGS.items():
            v = tags.get(key)
            if v and v not in ("yes", "no", "vacant") and (values is None or v in values):
                return f"{key}={v}"
        return None

    def node(self, n):
        t = dict(n.tags)
        if not t:
            return
        hn, st = t.get("addr:housenumber"), t.get("addr:street")
        if hn and st:
            num = split_number(hn)
            if num:
                self.addresses.append((st, num[0], num[1], t.get("addr:city", ""), n.location.lat, n.location.lon))
        name = hebrew_name(t)
        if name:
            kind = self._poi(t)
            if kind:
                self.pois.append((name, kind, n.location.lat, n.location.lon, english_name(t)))

    def way(self, w):
        self.n += 1
        t = dict(w.tags)
        if not t:
            return
        try:
            lats = [nd.lat for nd in w.nodes if nd.location.valid()]
            lons = [nd.lon for nd in w.nodes if nd.location.valid()]
        except osmium.InvalidLocationError:
            return
        if not lats:
            return
        lat, lon = sum(lats) / len(lats), sum(lons) / len(lons)
        hw = t.get("highway")
        name = hebrew_name(t)
        if hw in STREET_TYPES and name:
            self.streets.append((name, lat, lon, english_name(t), list(zip(lats, lons))))
        hn, st = t.get("addr:housenumber"), t.get("addr:street")
        if hn and st:
            num = split_number(hn)
            if num:
                self.addresses.append((st, num[0], num[1], t.get("addr:city", ""), lat, lon))
        if name:
            kind = self._poi(t)
            if kind:
                self.pois.append((name, kind, lat, lon, english_name(t)))

    def area(self, a):
        # multipolygon relations and closed ways: campuses, malls, parks, stations
        t = dict(a.tags)
        if not t:
            return
        name = hebrew_name(t)
        kind = self._poi(t) if name else None
        hn, st = t.get("addr:housenumber"), t.get("addr:street")
        if not kind and not (hn and st):
            return
        lats, lons = [], []
        try:
            for ring in a.outer_rings():
                for nd in ring:
                    if nd.location.valid():
                        lats.append(nd.lat); lons.append(nd.lon)
        except Exception:
            return
        if not lats:
            return
        lat, lon = sum(lats) / len(lats), sum(lons) / len(lons)
        if kind:
            self.pois.append((name, kind, lat, lon, english_name(t)))
        if hn and st and not a.from_way():   # a closed way's address was taken as the way's: once is enough
            num = split_number(hn)
            if num:
                self.addresses.append((st, num[0], num[1], t.get("addr:city", ""), lat, lon))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf", nargs="?")
    ap.add_argument("--gtfs", help="GTFS zip, for the city of each stop and the English city names")
    ap.add_argument("--overture", default=None, help="Overture's everyday places (pipeline/overture.py), added where OpenStreetMap lacks them")
    ap.add_argument("--public", default=None, help="public bodies' businesses and institutions (pipeline/public.py), added where both lack them")
    ap.add_argument("--out", default="data/places.bin.gz")
    ap.add_argument("--folded", default=None, help="write the streets folded into another (variants.py) to this file, a line each")
    ap.add_argument("--check", default=None, help="exit 0 when this compiled file has the current format, else 1 (for the build)")
    args = ap.parse_args()
    if args.check:
        sys.exit(0 if format_of(args.check) == FORMAT_VERSION else 1)
    if not args.pbf or not args.gtfs:
        ap.error("pbf and --gtfs are required")
    t0 = time.time()

    # stops with cities, as a grid, to give streets a city
    stops = []
    with zipfile.ZipFile(args.gtfs) as zf:
        city_en = read_city_translations(zf)
        with member(zf, "stops.txt") as f:
            for r in csv.DictReader(f):
                m = CITY_RE.search(r.get("stop_desc", "") or "")
                city = m.group(1).strip() if m else ""
                if city:
                    stops.append((float(r["stop_lat"]), float(r["stop_lon"]), city))
    cell = 0.01
    grid = defaultdict(list)
    for lat, lon, city in stops:
        grid[(int(lat / cell), int(lon / cell))].append((lat, lon, city))

    def city_near(lat, lon, radius=1500):
        best, bd = "", radius
        cy, cx = int(lat / cell), int(lon / cell)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for slat, slon, c in grid.get((cy + dy, cx + dx), ()):
                    d = haversine(lat, lon, slat, slon)
                    if d < bd:
                        bd, best = d, c
        return best

    city_pts = defaultdict(list)
    for lat, lon, city in stops:
        city_pts[city].append((lat, lon))
    cities = sorted((name, sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts), len(pts))
                    for name, pts in city_pts.items())
    log(f"{len(stops)} stops with a city, {len(cities)} cities")

    h = Handler()
    h.apply_file(args.pbf, locations=True, idx="flex_mem")
    log(f"OSM: {len(h.streets)} named street ways, {len(h.addresses)} addresses, {len(h.pois)} places, {time.time()-t0:.0f}s")

    # streets: the ways of one name (name_key) in one city are one street, shown as most of its ways spell it
    groups = defaultdict(list)       # the middles of its ways
    lines = defaultdict(list)        # its ways
    spelt = defaultdict(Counter)     # how many ways carry each spelling
    display_en = {}
    for name, lat, lon, en, line in h.streets:
        key = (name_key(name), place_key(city_near(lat, lon), lat, lon))
        groups[key].append((lat, lon))
        lines[key].append(line)
        spelt[key][name] += 1
        if en:
            display_en.setdefault(key, en)
    street_list = []    # [name, city, lat, lon, name_en], and after the fold maybe [other names it is found by]
    street_lines = []   # each street's ways; none for a street the addresses make below
    street_index = {}
    for key, pts in sorted(groups.items()):
        street_index[key] = len(street_list)
        street_list.append([spelt[key].most_common(1)[0][0], city_of_key(key[1]), round(sum(p[0] for p in pts) / len(pts), 6), round(sum(p[1] for p in pts) / len(pts), 6), display_en.get(key, "")])
        street_lines.append(lines[key])
    log(f"{sum(1 for s in street_list if s[4])} of {len(street_list)} streets have an English name")
    log(f"{len(street_list)} streets after grouping, {sum(1 for c in spelt.values() if len(c) > 1)} of them of ways spelt more than one way")

    # addresses: each to its street (street_for)
    by_name = defaultdict(list)
    for (n, c), i in street_index.items():
        by_name[n].append((c, i))
    addr = []
    for st, num, suffix, city, lat, lon in h.addresses:
        si = street_for(st, name_key(st), city, lat, lon, by_name, street_list, street_index, city_near)
        addr.append((si, num, suffix, lat, lon))
    made = len(street_list) - len(street_lines)
    log(f"{len(addr)} addresses attached, {len(street_list)} streets with them, {made} made by addresses alone")

    # a street made by addresses alone that is another spelling of a street with ways: back into it (variants.py)
    street_lines += [[] for _ in range(made)]
    street_list, addr, folded = variants.fold(street_list, street_lines, addr)
    addr.sort()
    how = Counter(f[4] for f in folded)
    log(f"{len(folded)} of the {made} folded into the street they stand along, with {sum(f[2] for f in folded)} addresses "
        f"(the same words {how[0]}, spelt another way {how[1]}, part of the name {how[2] + how[3]}); "
        f"{sum(1 for s in street_list if len(s) > 5)} streets took another name to be found by; {len(street_list)} streets")
    if args.folded:
        with open(args.folded, "w", encoding="utf-8") as f:
            for name, city, n, main, like, metres in sorted(folded, key=lambda x: (x[4], x[1], x[0])):
                f.write(f"{like}\t{city}\t{name}\t{n}\t{main}\t{metres}\n")

    # places
    poi_list = []
    seen = set()
    for name, kind, lat, lon, en in h.pois:
        key = (norm(name), kind, round(lat, 3), round(lon, 3))
        if key in seen:
            continue
        seen.add(key)
        poi_list.append([name, kind, city_near(lat, lon), round(lat, 6), round(lon, 6), en])
    if args.overture:
        added = add_places(poi_list, args.overture, city_near)
        log(f"Overture: {added} places added beside OpenStreetMap's")
    if args.public:
        added = add_places(poi_list, args.public, city_near)
        log(f"public bodies: {added} places added beside the rest")
    poi_list.sort(key=lambda p: (p[0], p[2]))

    # English for every name: the source's where it has one, else made from the pairs the book itself holds (english.py)
    city_rows = [[c[0], round(c[1], 6), round(c[2], 6), city_en.get(c[0], "")] for c in cities]
    pairs = [(s[0], s[4]) for s in street_list if s[4]] + [(p[0], p[5]) for p in poi_list if p[5]] \
        + [(c[0], c[3]) for c in city_rows if c[3]] + list(city_en.items())   # city_en holds every EN translation of the feed
    lex, whole = english.learn(pairs), english.whole_names(pairs)
    made = reused = 0
    for rows, i in ((street_list, 4), (poi_list, 5), (city_rows, 3)):
        for r in rows:
            if not r[i]:
                r[i] = english.english_name(r[0], lex, whole)
                if r[i] and r[i] == whole.get(" ".join(english.tokens(r[0])).lower()):
                    reused += 1
                else:
                    made += bool(r[i])
    log(f"English names: {len(pairs)} pairs taught {len(whole)} whole names and {len(lex)} spellings; "
        f"{reused} entries took the book's English for their name, {made} names made")

    sec = container.Sections()
    add = sec.add

    add("addrStreet", [a[0] for a in addr], "int32")
    add("addrNumber", [min(a[1], 65535) for a in addr], "uint16")
    add("addrLat", [a[3] for a in addr], "float32")
    add("addrLon", [a[4] for a in addr], "float32")
    suffixes = {i: a[2] for i, a in enumerate(addr) if a[2]}
    header = {
        "format": FORMAT_VERSION, "source": args.pbf.split("/")[-1],
        "built": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "counts": {"streets": len(street_list), "addresses": len(addr), "pois": len(poi_list), "cities": len(cities)},
        "sections": sec.list,
        "streets": street_list,
        "cities": city_rows,
        "pois": poi_list,
        "addrSuffix": suffixes,
    }
    raw_n = container.write(args.out, header, sec, ascii_only=False)[0]
    log(f"wrote {args.out}: {raw_n/1e6:.1f} MB raw, {os.path.getsize(args.out)/1e6:.1f} MB gzip, {time.time()-t0:.0f}s")
    print(json.dumps({"streets": len(street_list), "addresses": len(addr), "pois": len(poi_list), "cities": len(cities),
                      "raw_bytes": raw_n, "gz_bytes": os.path.getsize(args.out), "seconds": round(time.time() - t0)}))


if __name__ == "__main__":
    main()
