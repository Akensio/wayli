#!/usr/bin/env python3
"""Which street an address joins (places.py street_for): python3 -I pipeline/test_places.py (exits 1 on a failure;
the build workflow runs it). The cases:
  - the only street of the name is in another city, far away: the address starts its own street in its city (Tel
    Aviv's Begin Road numbers had joined Tiberias's, 106 km away; 2026-10-31);
  - the next address of that street joins the street the first one started;
  - a street of the name in the address's own city wins over a nearer one in the next city;
  - an address whose city is not known (no stop near) joins a street of its name close by;
  - with no city known, same-named streets far apart stay apart (grouped by a 5 km square instead).
One street, one entry (places.py name_key, variants.py fold, names.py; 2026-11-27):
  - names.py reads a name as the app's search does: both are held to tests/wordcases.json;
  - a name's words in another order are the same name outright (ויצמן חיים, חיים ויצמן);
  - a street made by addresses alone is folded into the street with ways it stands along when the names are one name:
    another alphabet (Dizengoff), a slip (דיזינגוף), a "street" word (רוטשילד, שדרות רוטשילד), a part of the name
    (אשכנזי, ישראל אשכנזי), and its house numbers go with it;
  - and its limits: not when it stands apart from that street, not into a street merely named alike, never two
    streets that both have ways (ויצמן and חיים ויצמן in Rehovot; ההדס and ההדר), not on a number or an initial alone.
"""
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from places import street_for, add_places, name_key  # noqa: E402
import names  # noqa: E402
import variants  # noqa: E402
from public import kind_of, clean_name, survey_name  # noqa: E402
import english  # noqa: E402

TLV, TIB, RG = "תל אביב יפו", "טבריה", "רמת גן"
# the city a point is in: Tiberias in the north, Ramat Gan east of 34.81, Tel Aviv elsewhere; none far at sea
def city_near(lat, lon):
    if lon < 34.75 or lat < 31.6 or lon > 35.1:
        return ""
    if lat > 32.5:
        return TIB
    return RG if lon > 34.81 else TLV

def book(*streets):
    street_list, street_index, by_name = [], {}, defaultdict(list)
    for name, city, lat, lon in streets:
        street_index[(name, city)] = len(street_list)
        street_list.append([name, city, lat, lon, ""])
        by_name[name].append((city, street_index[(name, city)]))
    return street_list, street_index, by_name

failures = 0
def check(what, got, want):
    global failures
    ok = got == want
    failures += not ok
    print(("ok  " if ok else "FAIL") + f" {what}: {got!r}" + ("" if ok else f", want {want!r}"))

BEGIN = "דרך מנחם בגין"
sl, si, bn = book((BEGIN, TIB, 32.79, 35.53))
a = street_for(BEGIN, BEGIN, "", 32.0745, 34.7924, bn, sl, si, city_near)
check("Begin Road 136 in Tel Aviv: a street of its own, in Tel Aviv", (a != 0, sl[a][1]), (True, TLV))
b = street_for(BEGIN, BEGIN, "", 32.0790, 34.7960, bn, sl, si, city_near)
check("Begin Road 150 joins it", b, a)
check("Tiberias keeps its own", street_for(BEGIN, BEGIN, "", 32.791, 35.531, bn, sl, si, city_near), 0)

sl, si, bn = book(("ז'בוטינסקי", RG, 32.085, 34.812), ("ז'בוטינסקי", TLV, 32.090, 34.775))
check("its own city's street wins over a nearer one next door",
      street_for("ז'בוטינסקי", "ז'בוטינסקי", "", 32.086, 34.808, bn, sl, si, city_near), 1)

sl, si, bn = book(("הים", TLV, 32.080, 34.769))
check("no city known: the street of its name close by",
      street_for("הים", "הים", "", 32.081, 34.745, bn, sl, si, city_near), 0)

SALAH = "صلاح الدين"
sl, si, bn = book((SALAH, "@629,688", 31.45, 34.40))  # a street with no city, in its square
far = street_for(SALAH, SALAH, "", 32.22, 35.26, bn, sl, si, city_near)
check("no city known, the same name 100 km away: a street of its own, without a city", (far != 0, sl[far][1]), (True, ""))
check("an address in the first street's square joins it", street_for(SALAH, SALAH, "", 31.451, 34.401, bn, sl, si, city_near), 0)

# ---- one street, one entry
# names.py against the cases the app's own words.ts is held to (tests/words.test.ts reads the same file)
import json  # noqa: E402
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "wordcases.json"), encoding="utf-8") as f:
    cases = json.load(f)
check("names.py reads names into words as the app does", [n for n, w in cases["words"] if names.words(n) != w], [])
check("names.py counts slips as the app does", [(a, b) for a, b, n in cases["slips"] if names.slips(a, b) != n], [])
check("names.py allows a word the slips the app does", [n for n, b in cases["budget"] if names.budget(n) != b], [])
check("names.py says a word the ways the app does", [w for w, said in cases["sounds"] if names.sounds(w) != said], [])

def like(a, b):
    return names.likeness(names.words(a), names.words(b))
check("one name: the same words in any order, a 'street' word aside",
      (like("גרינברג אורי צבי", "אורי צבי גרינברג"), like("רוטשילד", "שדרות רוטשילד"), like("Dizengoff", "dizengoff street")), (names.SAME,) * 3)
check("one name: spelt another way, or in the other alphabet",
      (like("דיזינגוף", "דיזנגוף"), like("Rotschild", "Sderot Rothschild"), like("Rothchild", "Rothschild"), like("Dizengoff", "דיזנגוף")), (names.SPELT,) * 4)
check("one name, if in one place: a part of the other", (like("אשכנזי", "ישראל אשכנזי"), like("מונאש", "סר ג'ון מונש")), (names.PART, names.PART_SPELT))
check("two names: other words, a slip too many, a number or an initial alone, a short word across alphabets",
      (like("הרצל", "ויצמן"), like("הסהר", "השחר"), like("5", "שביל 5"), like("י ל", "י ל גורדון"), like("דן", "Dan")), (None,) * 5)
check("the key of a name: its words, in any order", (name_key("ויצמן חיים") == name_key("חיים ויצמן"), name_key("פתאיה, הרב") == name_key("הרב פתאיה"),
      name_key("שדרות רוטשילד") == name_key("רוטשילד")), (True, True, False))

# A corner of Tel Aviv: Dizengoff runs north (34.7740), Sderot Rothschild east (32.0640), Yisrael Ashkenazi and
# HaHadas elsewhere; a way of 100 m is 0.0009 of latitude. Streets after them have no ways: addresses made them.
def fold(made, ways=()):
    """The book of `ways` ((name, English, line)...) and `made` ((name, [(number, lat, lon)...])...) after the fold:
    {name: its house numbers, in order}, the streets' rows, and what was folded."""
    real = (("דיזנגוף", "Dizengoff", [(32.0700, 34.7740), (32.0900, 34.7740)]),
            ("שדרות רוטשילד", "Sderot Rothschild", [(32.0640, 34.7700), (32.0640, 34.7800)]),
            ("ישראל אשכנזי", "Israel Ashkenazi", [(32.1100, 34.7900), (32.1120, 34.7900)]),
            ("ההדס", "HaHadas", [(32.1000, 34.8000), (32.1000, 34.8020)])) + tuple(ways)
    rows = [[n, TLV, line[0][0], line[0][1], en] for n, en, line in real] + [[n, TLV, a[0][1], a[0][2], ""] for n, a in made]
    lines = [[line] for _, _, line in real] + [[] for _ in made]
    addresses = [(0, 1, "", 32.0701, 34.7741)] + [(len(real) + i, num, "", lat, lon) for i, (_, a) in enumerate(made) for num, lat, lon in a]
    streets, addr, folded = variants.fold(rows, lines, addresses)
    return {s[0]: sorted(a[1] for a in addr if a[0] == i) for i, s in enumerate(streets)}, streets, folded

book_, _, _ = fold([("Dizengoff", [(50, 32.0750, 34.7742), (98, 32.0800, 34.7738)]), ("דיזינגוף", [(293, 32.0890, 34.7741)]),
                    ("dizengoff street", [(85, 32.0780, 34.7743)])])
check("Dizengoff, דיזינגוף and dizengoff street are דיזנגוף, with every house number", book_["דיזנגוף"], [1, 50, 85, 98, 293])
check("and their own entries are gone", sorted(book_), sorted(["דיזנגוף", "שדרות רוטשילד", "ישראל אשכנזי", "ההדס"]))
book_, _, _ = fold([("רוטשילד", [(110, 32.0641, 34.7750), (112, 32.0639, 34.7760)]), ("Rotschild Ave", [(23, 32.0642, 34.7720)]),
                    ("Rothchild", [(15, 32.0638, 34.7710)])])
check("רוטשילד, Rotschild Ave and Rothchild are שדרות רוטשילד", (sorted(book_), book_["שדרות רוטשילד"]),
      (sorted(["דיזנגוף", "שדרות רוטשילד", "ישראל אשכנזי", "ההדס"]), [15, 23, 110, 112]))
book_, rows_, _ = fold([("אשכנזי", [(1, 32.1101, 34.7901), (3, 32.1105, 34.7899)]), ("אשכנזי ישראל הרב", [(5, 32.1110, 34.7901)])])
check("a part of the name, along the street: אשכנזי is ישראל אשכנזי", book_.get("ישראל אשכנזי"), [1, 3, 5])
check("a folded name with a word the street's names lack is kept to find the street by; one without is not",
      [s[5] for s in rows_ if len(s) > 5], [["אשכנזי ישראל הרב"]])
_, rows_, _ = fold([("Rotschild Ave", [(23, 32.0642, 34.7720)]), ("רוטשילד", [(110, 32.0641, 34.7750)]), ("Rothchild", [(15, 32.0638, 34.7710)]),
                    ("rothschild 30", [(30, 32.0641, 34.7730)])])
check("so is another spelling (the search found the folded street by it), but not an address written as a name",
      [s[5] for s in rows_ if len(s) > 5], [["Rotschild Ave", "Rothchild"]])
# the limits
book_, _, _ = fold([("Dizengoff", [(50, 32.0750, 34.7800)])])   # 560 m east of the street
check("the same name, apart from the street: left as it is", book_.get("Dizengoff"), [50])
book_, _, _ = fold([("Dizengoff", [(50, 32.0750, 34.7750)]), ("דיזינגוף", [(293, 32.0890, 34.7750)])])   # 95 m from it
check("the same words reach further (150 m) than another spelling (50 m)", (book_["דיזנגוף"], book_.get("דיזינגוף")), ([1, 50], [293]))
book_, _, _ = fold([("Dizengoff", [(50, 32.0750, 34.7741), (52, 32.0752, 34.7741), (900, 32.3000, 34.8500)])])
check("most of its addresses along the street: all go, the stray one too", book_["דיזנגוף"], [1, 50, 52, 900])
book_, _, _ = fold([("Dizengoff", [(50, 32.0750, 34.7741), (900, 32.3000, 34.8500), (902, 32.3001, 34.8500)])])
check("most of its addresses elsewhere: none goes", book_.get("Dizengoff"), [50, 900, 902])
book_, _, _ = fold([("הרצל", [(4, 32.0750, 34.7741)])])
check("another name beside the street: left as it is", book_.get("הרצל"), [4])
book_, _, _ = fold([("הסהר", [(4, 32.1300, 34.8011)])], ways=[("השחר", "HaShahar", [(32.1300, 34.8010), (32.1310, 34.8010)])])
check("a name only like the street's (הסהר beside השחר: more slips than four letters carry): left as it is", book_.get("הסהר"), [4])
book_, _, _ = fold([], ways=[("ההדר", "HaHadar", [(32.1000, 34.8020), (32.1010, 34.8020)]),   # meets ההדס at its end
                             ("ויצמן", "Weizmann", [(32.1100, 34.7901), (32.1120, 34.7901)])])   # beside ישראל אשכנזי
check("two streets that both have ways stay two, however alike and however near", ("ההדר" in book_, "ההדס" in book_, "ויצמן" in book_), (True, True, True))
book_, rows_, _ = fold([("זליגמן מקס", [(7, 32.1200, 34.8001)])], ways=[("Max Zeligman", "", [(32.1200, 34.8000), (32.1210, 34.8000)])])
check("a street the map names in Latin letters only takes its addresses' Hebrew name, the Latin one as its English",
      [(s[0], s[4]) for s in rows_ if "זליגמן" in s[0]], [("זליגמן מקס", "Max Zeligman")])
_, _, folded_ = fold([("Simtat HaCarmel", [(3, 32.0503, 34.7691)])],
                     ways=[("הכרמל", "HaCarmel", [(32.0500, 34.7680), (32.0500, 34.7700)]), ("סמטת הכרמל", "Simtat HaCarmel", [(32.0500, 34.7690), (32.0510, 34.7690)])])
check("of two streets its name fits, the one it stands nearer", [f[3] for f in folded_], ["סמטת הכרמל"])

# Overture's places beside OpenStreetMap's: the same name (or one the start of the other) within 150 m is the same place
import gzip, tempfile  # noqa: E401,E402
osm = [["ארומה", "amenity=cafe", TLV, 32.0750, 34.7800, "Aroma"], ["מיזנון", "amenity=restaurant", TLV, 32.0760, 34.7810, ""]]
ov = [["ארומה דיזנגוף", "Aroma", "amenity=cafe", 32.0751, 34.7801],   # the same café, a longer name: dropped
      ["Miznon", "Miznon", "amenity=restaurant", 32.0761, 34.7811],    # the English name of an OSM place without one: kept
      ["ארומה", "", "amenity=cafe", 32.0900, 34.7800],                  # another branch, 1.7 km away: kept
      ["טאיזו", "Taizu", "amenity=restaurant", 32.0710, 34.7890],       # new: kept
      ["טאיזו", "Taizu", "amenity=restaurant", 32.0711, 34.7891]]       # Overture's own repeat: dropped
with tempfile.NamedTemporaryFile(suffix=".json.gz", delete=False) as f:
    f.write(gzip.compress(json.dumps({"places": ov}).encode()))
pois = [list(p) for p in osm]
added = add_places(pois, f.name, city_near)
check("Overture: a longer name of the same café nearby is the same place; another branch and a new place join",
      [p[0] for p in pois[2:]], ["Miznon", "ארומה", "טאיזו"])
check("Overture: how many added", added, 3)

# public bodies' places (public.py): what a licence's description makes of a place, and the Survey's names
check("licence: a café whose licence also says restaurant is a café", kind_of("בית קפה, מסעדה לרבות משקאות משכרים"), "amenity=cafe")
check("licence: a hummus eatery", kind_of("בית אוכל להכנה והגשת חומוס פול"), "amenity=restaurant")
check("licence: a falafel stand is fast food", kind_of("4.2ב - מזנון, בית אוכל אחר להכנת ומכירת פלאפל"), "amenity=fast_food")
check("licence: storage is no destination", kind_of("אחסנה - מקום המיועד לאחסנה"), None)
check("licence: a shop of unnamed goods is a shop", kind_of("מכירת קסטות"), "shop=other")
check("licence: a description that says nothing is skipped", kind_of("1.4ב"), None)
check("name: quotes and the company suffix go", clean_name('"יופיטר" בע"מ'), "יופיטר")
check("name: a phone number is not a name", clean_name("054-4962836"), "")
check("Survey: the type word is dropped when the name repeats it", survey_name("גן ילדים - גן דולב"), "גן דולב")
check("Survey: else the type word stays", survey_name("בית ספר - ברנקו וייס"), "בית ספר ברנקו וייס")
check("Survey: a bare type is no name", survey_name("בית ספר"), "")

# English names for Hebrew-only entries (english.py): the learned spelling, the generic words in English order, the rule
lex = english.learn([("אליהו הנביא", "Eliyahu HaNavi"), ("קניון גבעתיים", "Givatayim Mall"), ("ים המלח", "Dead Sea"),
                     ("הרצל", "Herzl"), ("הרצל", "Herzl"), ("הרצל", "Hertzel"), ("מרכז העיר", "City Center")])
check("lexicon: a spelling is learned when it sounds like the word", lex.get("אליהו"), "Eliyahu")
check("lexicon: a reordered translation still teaches the word that sounds alike", lex.get("גבעתיים"), "Givatayim")
check("lexicon: a translation is never learned (ים המלח stays Yam HaMelach)", (lex.get("ים"), lex.get("המלח"), lex.get("העיר")), (None, None, None))
check("lexicon: the spelling most names agree on", lex.get("הרצל"), "Herzl")
station_lex = english.learn([("תחנת רכבת בית יהושע", "Beit Yehoshua Railway Station")] * 3)
check("lexicon: a word pairs only with an English word no other word owns (רכבת is not Beit)", (station_lex.get("בית"), station_lex.get("רכבת")), ("Beit", None))
check("name: the article before a known word, and before a word spelt by rule", (english.english_name("ההרצל", lex), english.translit("הנסיך")), ("HaHerzl", "HaNsikh"))
park_pairs = [("פארק המסילה", "HaMessila Park"), ("פארק המסילה", "The Track Park"), ("פארק המסילה", "HaMessila Park")]
whole, park_lex = english.whole_names(park_pairs), english.learn(park_pairs)
check("whole name: an entry takes the book's English for its name, the spelling most agree on", english.english_name("פארק המסילה", park_lex, whole), "HaMessila Park")
check("whole name: only for that very name; the words still teach their spelling", english.english_name("פארק המסילה הישן", park_lex, whole), "HaMessila HaYashan Park")
check("name: generic words in English order", english.english_name("בית ספר דקל וייס", lex), "Dekel Vais School")
check("name: a generic that stays first", english.english_name("חומוס פיטר", lex), "Hummus Piter")
check("name: a generic mid-name keeps its Latin spelling", english.english_name("מור מרכז לטיפוח", lex), "Mor Merkaz Letifoch")
check("name: the Latin part of a two-language name is the English", english.english_name("מלון כנען ספא - canaan spa hotel", lex), "canaan spa hotel")
check("name: the company suffix goes", english.english_name("מאפיית לוטם בע\"מ", lex), "Lotem Bakery")
check("name: Arabic script is left alone", english.english_name("مطعم ماجد", lex), "")
check("rule: double yod, initial alef-yod, final he", (english.translit("שיניים"), english.translit("איתן"), english.translit("חנה")), ("Shinayim", "Iten", "Chana"))
check("rule: a vowel between consonant clusters, in two-letter words and in segolates", (english.translit("פיטר"), english.translit("חם"), english.translit("רכב")), ("Piter", "Cham", "Rekhev"))

sys.exit(1 if failures else 0)
