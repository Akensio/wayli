#!/usr/bin/env python3
"""Whether two street names are one name, for the address book (places.py fold_variants): the build's copy of how the
app's search reads a name (src/engine/words.ts) and what follows from it for two names.

The app compares what a rider types with the names of the data; the build compares two names of the data, to tell a
street's other spellings from other streets. Both must read a name the same way, so `words`, `slips` and `budget`
here are words.ts's `words`, its distance (`firstRow`, `nextRow`), its `budget` and its `sounds`, rule for rule.
tests/wordcases.json holds names and words with what each must give, and both sides are checked against it
(tests/words.test.ts, pipeline/test_places.py): a rule changed on one side alone fails the other's check.

What is the build's own is `likeness`: how alike two whole names are.
"""
import re
import unicodedata

# ---------------------------------------------------------------- a name's words (words.ts `words`)
HE_FINAL = str.maketrans("ךםןףץ", "כמנפצ")
STATION_DOT = re.compile(r"(?<![^\W_])ת\.(?=\s|[^\W\d_])")   # "ת." is תחנה, only with its dot
MARKS = re.compile("[̀-֑ͯ-ׇ]")           # Latin accents, Hebrew points
INNER_QUOTE = re.compile(r"(?<=[^\W\d_])['\"׳״`’]+(?=[^\W\d_])")
NOT_WORD = re.compile(r"[\W_]+")


def _words0(text):
    """The words in their compared form, before short forms are written out and the noise is dropped."""
    s = STATION_DOT.sub("תחנה ", (text or "").lower())
    s = INNER_QUOTE.sub("", MARKS.sub("", unicodedata.normalize("NFKD", s)))
    out = []
    for raw in NOT_WORD.split(s):
        if not raw:
            continue
        w = raw.translate(HE_FINAL)
        w = re.sub(r"([וי])\1+", r"\1", w)
        w = re.sub(r"([a-z])\1+", r"\1", w)
        out.append(re.sub(r"(?<=[aeiou])h$", "", w))
    return out


WAY_BEFORE = set(_words0("רחוב רח שדרות שדרת שד סמטת סמ rehov rechov sderot sd simtat"))
WAY_AFTER = set(_words0("street st road rd boulevard blvd avenue ave lane alley"))
EMPTY = {"the", "of"}
WRITTEN_OUT = {short: _words0(full) for short, full in {
    "תחנת": "תחנה", "ביח": "בית חולים", "ביהח": "בית חולים", "ביס": "בית ספר", "ביהס": "בית ספר", "קופח": "קופת חולים"}.items()}


def words(text):
    """The words of a name, each in the form they are compared in: lower case, marks and vowel points off, a quote
    inside a word part of it, final letters as plain ones, a doubled ו or י and any doubled Latin letter once, no h
    after a Latin word's last vowel; a short form written out; a word that only says a street is a street left out
    (the Hebrew ones before a name, the Latin ones after one)."""
    every, out = _words0(text), []
    for i, w in enumerate(every):
        if w in WRITTEN_OUT:
            out.extend(WRITTEN_OUT[w])
        elif (i + 1 == len(every)) if w in WAY_BEFORE else not (w in WAY_AFTER and i > 0):
            out.append(w)
    said = [w for w in out if w not in EMPTY]
    return said or out


def alphabet(w):
    """The alphabet a word is written in, by its first letter: 'he', 'la', or 'other' (digits, other scripts)."""
    c = w[:1]
    if "א" <= c <= "ת":
        return "he"
    return "la" if "a" <= c <= "z" else "other"


# ---------------------------------------------------------------- how far two words are (words.ts nextRow, budget)
# In half slips: a letter wrong, missing, extra, or two swapped is a slip (2); a vowel letter more or less, or a
# letter for its sound-alike, is half of one (1).
SOFT = set("אהויעaeiouyh")
ALIKE = {a + b for g in ("כק", "כח", "טת", "סש", "סצ", "בו", "זג", "אע", "אה", "ckq", "sz", "sc", "vw", "vb", "gj",
                         "ie", "iy", "ey", "ou") for a in g for b in g if a != b}


def _gap(c):
    return 1 if c in SOFT else 2


def _swap(a, b):
    return 0 if a == b else 1 if a + b in ALIKE else 2


def budget(n):
    """How many half slips a word of this length may carry and still be the word meant."""
    return 0 if n <= 2 else 1 if n == 3 else 2 if n <= 5 else 3 if n <= 8 else 4


def slips(a, b):
    """The half slips between two words (as `words` gives them)."""
    before, row = None, [0] * (len(b) + 1)
    for j, t in enumerate(b, 1):
        row[j] = row[j - 1] + _gap(t)
    for i, c in enumerate(a, 1):
        nxt = [row[0] + _gap(c)] + [0] * len(b)
        for j, t in enumerate(b, 1):
            v = min(row[j] + _gap(c), nxt[j - 1] + _gap(t), row[j - 1] + _swap(c, t))
            if before is not None and j > 1 and c == b[j - 2] and a[i - 2] == t:
                v = min(v, before[j - 2] + 2)
            nxt[j] = v
        before, row = row, nxt
    return row[-1]


# ---------------------------------------------------------------- a word's sounds, in either alphabet (words.ts sounds)
# A word as consonants, with o for an o or u sound, in letters both alphabets share: בלוק and "bloc" are both "blok".
# A letter that may be said two ways gives two readings.
HE_SOUND = {"א": [""], "ע": [""], "י": [""], "ה": ["", "h"], "ו": ["w", "o", "wo"], "ב": ["b", "v"], "ג": ["g"],
            "ד": ["d"], "ז": ["z", "g"], "ח": ["x", "h"], "ט": ["t"], "ת": ["t"], "כ": ["k", "x"], "ק": ["k"],
            "ל": ["l"], "מ": ["m"], "נ": ["n"], "ס": ["s"], "ש": ["s"], "פ": ["p", "f"], "צ": ["c"], "ר": ["r"]}
# in this order: a pair of letters before its letters alone; the capitals are sounds still to be read two ways
LA_SOUND = [(re.compile(a), b) for a, b in (
    ("x", "ks"), ("sch|sh", "s"), ("tch|tz|ts", "T"), ("ch|kh", "x"), ("ph", "f"), ("th", "t"), ("ck", "k"), ("qu?", "k"),
    ("c(?=[eiy])", "s"), ("c", "k"), ("T", "c"), ("j", "g"), ("o[ouw]?", "O"), ("u", "U"), ("h", "H"), ("v", "V"),
    ("[aeiy]", ""))]
LA_TWO = {"U": ["o", ""], "H": ["h", ""], "V": ["v", "w"], "O": ["o"]}
MOST = 24    # readings of one word kept
SOUNDS = 3   # fewer sounds say too little to go by


def sounds(w):
    """The ways a word (as `words` gives it) may be said, each of three sounds or more. Words of the two alphabets
    that share one are the same word by sound."""
    a = alphabet(w)
    if a == "he":
        parts = [[""] if c == "ה" and i == len(w) - 1 else HE_SOUND.get(c, [""]) for i, c in enumerate(w)]
    elif a == "la":
        s = w
        for pattern, to in LA_SOUND:
            s = pattern.sub(to, s)
        parts = [LA_TWO.get(c, [c]) for c in s]
    else:
        return []
    out = [""]
    for alts in parts:
        if len(alts) == 1:
            out = [o + alts[0] for o in out]
        else:
            out = [o + x for o in out for x in alts][:MOST]
    seen = dict.fromkeys(re.sub(r"(.)\1+", r"\1", s) for s in out)
    return [s for s in seen if len(s) >= SOUNDS]


# ---------------------------------------------------------------- two names

def same_word(a, b):
    """Whether two words are one word: 0 the very word, 1 the same word spelt another way, None two words. Another way:
    within the slips a word of that length may carry (the shorter's), or, a Hebrew word against one in Latin letters,
    a way of saying it that both have. A number is only itself."""
    if a == b:
        return 0
    x, y = alphabet(a), alphabet(b)
    if x == y:
        if x == "other" and (a.isdigit() or b.isdigit()):
            return None
        return 1 if slips(a, b) <= budget(min(len(a), len(b))) else None
    if {x, y} == {"he", "la"}:
        said = set(sounds(a))
        return 1 if any(s in said for s in sounds(b)) else None
    return None


def _paired(short, long_):
    """Every word of `short` paired with a word of `long_` of its own (same_word), at the least cost: how many pairs
    are not the very word, or None when some word has no partner."""
    best = [None]

    def go(i, used, cost):
        if best[0] is not None and cost >= best[0]:
            return
        if i == len(short):
            best[0] = cost
            return
        for j, w in enumerate(long_):
            if j not in used:
                c = same_word(short[i], w)
                if c is not None:
                    go(i + 1, used | {j}, cost + c)

    go(0, frozenset(), 0)
    return best[0]


SAME, SPELT, PART, PART_SPELT = 0, 1, 2, 3


def likeness(a, b):
    """How alike two names are, each given as its `words`; lower is more alike, None is two names:
      SAME        the same words, in any order (גרינברג אורי צבי, אורי צבי גרינברג; רוטשילד, שדרות רוטשילד);
      SPELT       the same words, some spelt another way (דיזינגוף, דיזנגוף; Rotschild, Rothschild);
      PART        every word of one is a word of the other, which says more (אשכנזי, ישראל אשכנזי);
      PART_SPELT  the same, some spelt another way (מונאש, סר ג'ון מונש).
    The shorter name must have a word of three letters or more: a number or an initial alone names no street."""
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if not any(len(w) >= 3 and alphabet(w) != "other" for w in short):
        return None
    cost = _paired(short, long_)
    if cost is None:
        return None
    return (SAME if len(short) == len(long_) else PART) + (1 if cost else 0)
