#!/usr/bin/env python3
"""A street's other spellings, folded into it when the address book is built (places.py).

OpenStreetMap names a street on its ways, and each address names its street again in its own words (addr:street).
Where an address spells it another way (Dizengoff, דיזינגוף, רוטשילד for שדרות רוטשילד, גרינברג אורי צבי for אורי צבי
גרינברג), no way carries that name, places.py makes a street of the addresses alone, and the book lists one real
street twice. `fold` puts such a street back into the one it belongs to. It is that street when both hold:

  the name   every word of the shorter name is a word of the longer: the very word, or the word spelt another way
             (names.py likeness, the app's own reading of names). It is held against the street's Hebrew name or
             its English one, whichever is in its own alphabet, and by sound only where the street has neither;
  the place  its addresses stand along the street: half of them or more within ALONG_M of the street's ways, or
             within SAME_M when the two names are the same words.

Only a street with no way of its own is folded, and only into one that has ways. Two streets that both have ways
stay two however alike their names: mappers named each, and such pairs are mostly two real streets that meet (ההדס
and ההדר, הכרמל and סמטת הכרמל, and in Rehovot ויצמן, the road to Ness Ziona, and חיים ויצמן, 1.4 km away).

Not told apart: a street with no named way of its own whose addresses stand beside a street named nearly alike
(a slip apart, as השקד and השקט would be). What was folded in a build is in its log, and with --folded in a file.
"""
import math
from collections import defaultdict

import names

ALONG_M = 50    # along a street: this close to its ways (a building's middle is 10 to 40 m from its street's)
SAME_M = 150   # the same words on both sides leave only the place to ask about: a campus or a tower set back
CELL = 0.002   # degrees, about 200 m: the grid the ways' segments are kept in (SAME_M is within one cell around)
M_LAT = 111320.0   # metres to a degree of latitude


class Ways:
    """The ways of the streets, to ask which streets pass a point. `lines[i]`: street i's ways, each a list of
    (lat, lon); a street with no ways has none."""

    def __init__(self, lines):
        self.cells = defaultdict(list)   # (row, column) -> [(street, lat1, lon1, lat2, lon2)]
        for street, ways in enumerate(lines):
            for line in ways:
                for (lat1, lon1), (lat2, lon2) in zip(line, line[1:] or line):
                    rows = sorted((int(lat1 / CELL), int(lat2 / CELL)))
                    cols = sorted((int(lon1 / CELL), int(lon2 / CELL)))
                    for r in range(rows[0], rows[1] + 1):
                        for c in range(cols[0], cols[1] + 1):
                            self.cells[(r, c)].append((street, lat1, lon1, lat2, lon2))

    def near(self, lat, lon, radius=SAME_M):
        """{street: metres} for the streets with a way within `radius` of the point."""
        out = {}
        m_lon = M_LAT * math.cos(math.radians(lat))
        r0, c0 = int(lat / CELL), int(lon / CELL)
        for r in (r0 - 1, r0, r0 + 1):
            for c in (c0 - 1, c0, c0 + 1):
                for street, lat1, lon1, lat2, lon2 in self.cells.get((r, c), ()):
                    # the point at the origin, metres east and north; the nearest point of the segment to it
                    ax, ay, bx, by = (lon1 - lon) * m_lon, (lat1 - lat) * M_LAT, (lon2 - lon) * m_lon, (lat2 - lat) * M_LAT
                    dx, dy = bx - ax, by - ay
                    span = dx * dx + dy * dy
                    t = 0.0 if span == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / span))
                    d = math.hypot(ax + t * dx, ay + t * dy)
                    if d <= radius and d < out.get(street, radius + 1):
                        out[street] = d
        return out


def along(points, ways):
    """{street: metres} for the streets that half or more of the points (lat, lon) stand within SAME_M of: the
    distance that half of them are within."""
    near = [ways.near(lat, lon) for lat, lon in points]
    half = (len(points) - 1) // 2   # in the sorted distances, where half or more are at or below
    out = {}
    for street in set().union(*near):
        d = sorted(n.get(street, math.inf) for n in near)[half]
        if d <= SAME_M:
            out[street] = d
    return out


def script(name):
    """The alphabets a name's words are written in ('he', 'la'), numbers and other scripts aside."""
    return {names.alphabet(w) for w in names.words(name)} - {"other"}


def street_of(name, points, street_names, ways):
    """The street with ways that a street made by addresses alone is another spelling of: (its index, how alike the
    names are (names.py likeness), the distance half of the addresses are within), or None. `name`: the addresses'
    street name; `points`: where they stand; `street_names(i)`: street i's names, Hebrew and English.

    The name is held against the street's name in its own alphabet, where the street has one: letter by letter is
    surer than by sound (הסהר is not השחר, but sounds like "HaShahar"). Across alphabets only when it has none
    (Hanoun Street on חנון, with no English name in the map)."""
    said, written = names.words(name), script(name)
    best = None
    for street, metres in along(points, ways).items():
        own = [n for n in street_names(street) if n]
        for other in [n for n in own if script(n) & written] or own:
            like = names.likeness(said, names.words(other))
            if like is None or metres > (SAME_M if like == names.SAME else ALONG_M):
                continue
            if best is None or (like, metres) < best[1:]:
                best = (street, like, metres)
    return best


def adds_a_word(name, street):
    """Whether a folded name is worth keeping on the street, to find it by: it has a word that none of the street's
    names has as written (Rotschild on שדרות רוטשילד, whose English is Sderot Rothschild; הרב אברמסקי on אברמסקי;
    not dizengoff street on דיזנגוף, nor a name in another order). A name with a number in it is an address written
    into the street's name ("levinsky 30"), and never kept: the number would be taken for a word of the street's."""
    said = names.words(name)
    if any(w.isdigit() for w in said):
        return False
    own = {w for other in street[:1] + street[4:5] + (street[5] if len(street) > 5 else []) for w in names.words(other or "")}
    return any(w not in own for w in said)


def fold(streets, lines, addresses):
    """The book's streets with each street made by addresses alone folded into the street it is another spelling of.

    streets    [name, city, lat, lon, English name] each; lines[i]: street i's ways (none for one made by addresses);
    addresses  (street, number, suffix, lat, lon) each.
    Returns (streets, addresses, folded): the streets without those folded, in their order, and the addresses, each
    on its street's new index. A street keeps its own name, with two additions. The folded names that spell or say
    something its own do not (adds_a_word) are carried as a sixth field, a list, for the search to find the street
    by and never to show: they are how people write the street (Rotschild, דיזינגוף, גורדון יהודה ליב), and the
    search found the folded street by them. And a street named in Latin letters only takes a folded Hebrew name as
    its name, its own becoming its English one (a Hebrew list then shows זליגמן מקס, not Max Zeligman). `folded`:
    (name, city, how many addresses, the street's name, how alike, metres) per folded street, for the log."""
    ways = Ways(lines)
    by_street = defaultdict(list)
    for a in addresses:
        by_street[a[0]].append((a[3], a[4]))
    into, folded = {}, []
    for v, row in enumerate(streets):
        if lines[v] or not by_street[v]:
            continue
        found = street_of(row[0], by_street[v], lambda i: (streets[i][0], streets[i][4]), ways)
        if found:
            into[v] = found[0]
            folded.append((row[0], row[1], len(by_street[v]), streets[found[0]][0], found[1], round(found[2])))
    streets = [list(row) for row in streets]
    for v in sorted(into, key=lambda v: (-len(by_street[v]), v)):   # the spelling of most addresses first
        name, street = streets[v][0].strip(), streets[into[v]]
        if script(street[0]) == {"la"} and "he" in script(name):
            street[0], street[4] = name, street[4] or street[0]
        elif adds_a_word(name, street):
            street[5:] = [(street[5] if len(street) > 5 else []) + [name]]
    kept = [i for i in range(len(streets)) if i not in into]
    at = {old: new for new, old in enumerate(kept)}
    return ([streets[i] for i in kept],
            [(at[into.get(a[0], a[0])],) + tuple(a[1:]) for a in addresses],
            folded)
