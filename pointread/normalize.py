"""Rewrite text so the voice reads it the way a person would.

Only covers what Kokoro's G2P (misaki for English, espeak-ng for French) gets
wrong. Probed on 30 Nov 2026: misaki already reads money ($4.50), percentages,
decimals, ordinals (3rd), years (1999, 1990s) and acronyms (NASA as a word, FBI
and N.A.S.A. spelled out) correctly, so those are left alone in English.

Works on one sentence of cleaned text; offsets into the raw text are not kept
(word highlight simply skips words that were rewritten).
"""
from __future__ import annotations

import re

from num2words import num2words

# --- shared helpers -----------------------------------------------------------

_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
_ROMAN_RE = r"(?=[IVXLC])C{0,3}(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})"


def roman_to_int(s: str) -> int:
    total, prev = 0, 0
    for ch in reversed(s):
        v = _ROMAN[ch]
        total += -v if v < prev else v
        prev = max(prev, v)
    return total


def _num(s: str) -> float | int:
    s = s.replace(",", "").replace(" ", "").replace(" ", "")
    return float(s) if "." in s else int(s)


def _words(n, lang="en", **kw) -> str:
    return num2words(n, lang=lang, **kw)


def _email(m: re.Match, at: str, dot: str) -> str:
    user, domain = m.group(1), m.group(2)
    return f"{user.replace('.', f' {dot} ')} {at} {domain.replace('.', f' {dot} ')}"


def _path(m: re.Match, dot: str) -> str:
    name = m.group("name")
    return name.replace(".", f" {dot} ")


_EMAIL = re.compile(r"\b([\w.+-]+)@([\w-]+(?:\.[\w-]+)+)\b")
# C:\Users\x\file.txt, %LOCALAPPDATA%\PointRead\logs, $env:TEMP\a.wav  -> read by their last part
_WIN_PATH = re.compile(r"(?:\b[A-Za-z]:|%\w+%|\$env:\w+)\\(?:[^\\\s]+\\)*(?P<name>[^\\\s]*[^\\\s.,;:!?)])")
_ENV_VARS = {"LOCALAPPDATA": "local app data", "APPDATA": "app data", "USERPROFILE": "user profile",
             "PROGRAMFILES": "program files", "TEMP": "temp", "TMP": "temp", "WINDIR": "windows",
             "SYSTEMROOT": "windows", "HOMEPATH": "home"}
_ENV_ALONE = re.compile(r"(?:%(\w+)%|\$env:(\w+))")
# Inline code glued to the words around it (Chromium joins elements without spaces):
# "they're in%LOCALAPPDATA%", "the app;engine-kokoro.log"
_GLUED = [(re.compile(r"(?<=[a-z])(?=%\w+%|\$env:)"), " "), (re.compile(r"(?<=[A-Za-z\)])([;,])(?=[A-Za-z])"), r"\1 ")]
# 1.2–1.5x, 19:52–20:02, 3-4 minutes  ->  "to"
_RANGES = [re.compile(r"(\d)\s*[–—]\s*(?=\d)"),            # 1.2–1.5, 19:52–20:02
           re.compile(r"(?<![\w-])(\d{1,3})-(?=\d{1,3}\b(?!-))"),         # 3-4 minutes (not 2026-11-30: dates go first)
           re.compile(r"(\d) - (?=\d)")]                     # 10 - 20


def _ranges(t: str, word: str) -> str:
    for rx in _RANGES:
        t = rx.sub(lambda m: f"{m.group(1)} {word} ", t)
    return t
_SYMBOLS = [
    (re.compile(r"(\d)\s?[×x]\s?(\d)"), r"\1 by \2"),           # 1920×1080
    (re.compile(r"(\d)\s?[×x](?![\w])"), r"\1 times"),           # 1.5× / 4x faster
    (re.compile(r"[≈~]\s?(?=[\d$€£])"), "about "),
    (re.compile(r"\s?→\s?"), " to "),
    (re.compile(r"\s?±\s?"), " plus or minus "),
    (re.compile(r"≥\s?"), "at least "),
    (re.compile(r"≤\s?"), "at most "),
    (re.compile(r"<\s?(?=\d)"), "less than "),
    (re.compile(r">\s?(?=\d)"), "more than "),
]
# Written about rather than said: a lone "’s" (grammar books), reference abbreviations
# ("pp. 3–5", "Fig. 2", "Ch. 4"), math signs, superscripts. Kokoro read "nouns with ’s" as
# "nouns withs", "pp." as "P P", "Ch." as "C H", and dropped "≠" and "=" (probed 1 Dec).
_SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_AREA_EN = {"km": "kilometer", "m": "meter", "cm": "centimeter", "mm": "millimeter", "ft": "foot", "in": "inch",
            "mi": "mile"}
_WRITTEN_EN = [
    (re.compile(r"(?<![\w’'‘])[‘'’]s[’'](?!\w)"), "apostrophe s"),          # ‘s’
    (re.compile(r"(?<![\w’'‘])['’]s\b(?!['’])"), "apostrophe s"),          # with ’s
    (re.compile(r"(?<![\w’'‘])s['’](?![\w’'])"), "s apostrophe"),          # the s’ ending
    (re.compile(r"\bpp\.\s?(?=[\dIVXivx])"), "pages "),
    (re.compile(r"(?<![\w.])p\.\s?(?=\d)"), "page "),
    (re.compile(r"\b[Ff]igs?\.\s?(?=\d)"), lambda m: "figures " if m.group().lower().startswith("figs") else "figure "),
    (re.compile(r"\b[Cc]haps?\.\s?(?=[\dIVX])"), "chapter "),
    (re.compile(r"\b[Cc]h\.\s?(?=[\dIVX])"), "chapter "),
    (re.compile(r"\b[Vv]ol\.\s?(?=[\dIVX])"), "volume "),
    (re.compile(r"\b[Ee]qs?\.\s?(?=[\d(])"), "equation "),
    (re.compile(r"\b[Ss]ec\.\s?(?=\d)"), "section "),
    (re.compile(r"\bapprox\.\s?"), "approximately "),
    (re.compile(r"\bcf\.\s?"), "compare "),
    (re.compile(r"\bet al\.?"), "and others"),
    (re.compile(r"\bJr\."), "Junior"),
    (re.compile(r"\bSr\.(?=,|\s+[a-z]|\s*$)"), "Senior"),
    (re.compile(r"\b([A-G])#(?!\w)"), r"\1 sharp"),                         # C#, F#
    (re.compile(r"#(?=\d)"), "number "),                                     # #1
    (re.compile(r"\s?≠\s?"), " is not equal to "),
    (re.compile(r"(?<=[\w)])\s?=\s?(?=[\w(-])"), " equals "),
    (re.compile(r"(\d+)\s?(km|cm|mm|mi|ft|in|m)²"), lambda m: f"{m.group(1)} square {_AREA_EN[m.group(2)]}"
                                                              f"{'' if m.group(1) == '1' else ('es' if m.group(2) == 'in' else 's')}"),
    (re.compile(r"(\d+)\s?(km|cm|mm|ft|in|m)³"), lambda m: f"{m.group(1)} cubic {_AREA_EN[m.group(2)]}"
                                                           f"{'' if m.group(1) == '1' else ('es' if m.group(2) == 'in' else 's')}"),
    (re.compile(r"(?:(?<=\d)|(?<=\b[A-Za-z])|(?<=\)))²"), " squared"),                        # x², 10², (a+b)²
    (re.compile(r"(?:(?<=\d)|(?<=\b[A-Za-z])|(?<=\)))³"), " cubed"),
    (re.compile(r"(?:(?<=\d)|(?<=\b[A-Za-z])|(?<=\)))([⁴⁵⁶⁷⁸⁹]|[¹²³⁰-⁹]{2,})"), lambda m: " to the power of " + m.group(1).translate(_SUPER)),
    (re.compile(r"(?<=[A-Za-z]{2})[¹²³⁰-⁹]+"), ""),                            # word¹: a footnote mark
    (re.compile(r"(\d+\s(?:feet|foot|ft)\s\d+)\sin\b"), r"\1 inches"),
]
_WRITTEN_FR = [
    (re.compile(r"\bpp\.\s?(?=[\dIVXivx])"), "pages "),
    (re.compile(r"(?<![\w.])p\.\s?(?=\d)"), "page "),
    (re.compile(r"\b[Ff]ig\.\s?(?=\d)"), "figure "),
    (re.compile(r"\b[Cc]hap\.\s?(?=[\dIVX])"), "chapitre "),
    (re.compile(r"\b[Vv]ol\.\s?(?=[\dIVX])"), "volume "),
    (re.compile(r"\benv\.\s?(?=\d)"), "environ "),
    (re.compile(r"\bcf\.\s?"), "voir "),
    (re.compile(r"\b[Nn]°\s?(?=\d)"), "numéro "),
    (re.compile(r"§\s?"), "paragraphe "),
    (re.compile(r"\s?≠\s?"), " différent de "),
    (re.compile(r"(?<=[\w)])\s?=\s?(?=[\w(-])"), " égale "),
    (re.compile(r"(\d+)\s?(km|cm|mm|m)²"), lambda m: f"{m.group(1)} " + {"km": "kilomètres", "cm": "centimètres",
                                                                          "mm": "millimètres", "m": "mètres"}[m.group(2)] + " carrés"),
    (re.compile(r"(?:(?<=\d)|(?<=\b[A-Za-z])|(?<=\)))²"), " au carré"),
    (re.compile(r"(?:(?<=\d)|(?<=\b[A-Za-z])|(?<=\)))³"), " au cube"),
    (re.compile(r"(?<=[A-Za-zéèàù]{2})[¹²³⁰-⁹]+"), ""),
    (re.compile(r"(?<=\d)\s?½"), " et demi"), (re.compile(r"(?<=\d)\s?¼"), " et quart"),
    (re.compile(r"½"), "un demi"), (re.compile(r"¼"), "un quart"), (re.compile(r"¾"), "trois quarts"),
]

# Seconds need care: "0.57 s" and "12s" are seconds, "the 1990s" / "80s" are decades.
_SECONDS = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(\s?)(s|sec|secs)(?![\w/])")
_NIX_PATH = re.compile(r"(?<![\w/])(?:~|\.{1,2})?/(?:[\w.-]+/)+(?P<name>[\w.-]+)")
_TLDS = "com|org|net|io|fr|edu|gov|dev|ai|uk|de|eu|be|ca|ch"
_DOMAIN = re.compile(rf"\b((?:[a-z0-9-]+\.)+)({_TLDS})\b")


# --- English ------------------------------------------------------------------

_MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August",
              "September", "October", "November", "December"]

_UNITS_EN = {
    "km/h": ("kilometer per hour", "kilometers per hour"), "kph": ("kilometer per hour", "kilometers per hour"),
    "mph": ("mile per hour", "miles per hour"),
    "km": ("kilometer", "kilometers"), "cm": ("centimeter", "centimeters"), "mm": ("millimeter", "millimeters"),
    "m": ("meter", "meters"), "kg": ("kilogram", "kilograms"), "mg": ("milligram", "milligrams"),
    "g": ("gram", "grams"), "lb": ("pound", "pounds"), "lbs": ("pound", "pounds"), "oz": ("ounce", "ounces"),
    "ft": ("foot", "feet"), "ml": ("milliliter", "milliliters"), "mL": ("milliliter", "milliliters"),
    "GHz": ("gigahertz", "gigahertz"), "MHz": ("megahertz", "megahertz"), "kHz": ("kilohertz", "kilohertz"),
    "Hz": ("hertz", "hertz"), "TB": ("terabyte", "terabytes"), "GB": ("gigabyte", "gigabytes"),
    "MB": ("megabyte", "megabytes"), "KB": ("kilobyte", "kilobytes"), "kB": ("kilobyte", "kilobytes"),
    "ms": ("millisecond", "milliseconds"), "kW": ("kilowatt", "kilowatts"),
    "L": ("liter", "liters"),
    "W": ("watt", "watts"), "min": ("minute", "minutes"), "mins": ("minute", "minutes"),
    "h": ("hour", "hours"), "hr": ("hour", "hours"), "hrs": ("hour", "hours"),
    "fps": ("frame per second", "frames per second"), "px": ("pixel", "pixels"),
    "dB": ("decibel", "decibels"), "Mbps": ("megabit per second", "megabits per second"),
    "Gbps": ("gigabit per second", "gigabits per second"),
    "°C": ("degree Celsius", "degrees Celsius"), "°F": ("degree Fahrenheit", "degrees Fahrenheit"),
}
_UNIT_KEYS = sorted(_UNITS_EN, key=len, reverse=True)
_UNIT_RE = re.compile(r"(?<![\w.])(-?\d[\d,]*(?:\.\d+)?)\s?(" + "|".join(re.escape(u) for u in _UNIT_KEYS)
                      + r")(?![\w/])")

_ROMAN_KEYWORDS_EN = ("Chapter|Part|Book|Volume|Vol\\.|Section|Act|Scene|Phase|Article|Appendix|War|"
                      "Episode|Season|Level|Stage|Class|Type|Title|Round|Psalm")
_ROMAN_AFTER_KW_EN = re.compile(rf"\b({_ROMAN_KEYWORDS_EN}) ({_ROMAN_RE})\b")
# Regnal: "Louis XIV" -> "Louis the fourteenth" (two letters or more, so "I"/"V" stay)
_REGNAL_EN = re.compile(rf"\b([A-Z][a-z]+) ((?=[IVX]{{2,}}\b){_ROMAN_RE})\b")
_ROMAN_HEADING = re.compile(rf"^({_ROMAN_RE})([.)])\s")

_TIME_EN = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?(?:\s?([aApP])\.?\s?[mM]\.?(?!\w))?")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def _time_en(m: re.Match) -> str:
    h, mi, ap = int(m.group(1)), int(m.group(2)), m.group(3)
    out = _words(h)
    if mi == 0:
        out += "" if ap else " o'clock"
    elif mi < 10:
        out += " oh " + _words(mi)
    else:
        out += " " + _words(mi)
    if ap:
        out += " A M" if ap.lower() == "a" else " P M"
    return out


def _iso_date_en(m: re.Match) -> str:
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return m.group()
    return f"{_MONTHS_EN[mo - 1]} {_words(d, to='ordinal')}, {_words(y, to='year')}"


def _unit_en(m: re.Match) -> str:
    n, unit = m.group(1), m.group(2)
    one, many = _UNITS_EN[unit]
    # "a 4 kW array" is an adjective: "a 4 kilowatt array"
    adjective = re.search(r"\b(?:a|an|A|An)\s+$", m.string[:m.start()])
    return f"{n} {one if adjective or n in ('1', '-1') else many}"


_MONTH_ABBR = {"Jan": 0, "Feb": 1, "Mar": 2, "Apr": 3, "Jun": 5, "Jul": 6, "Aug": 7, "Sep": 8,
               "Sept": 8, "Oct": 9, "Nov": 10, "Dec": 11}
_MONTH_NAMES = "|".join(_MONTHS_EN + list(_MONTH_ABBR))
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)? ({_MONTH_NAMES})\b\.?")
_MONTH_DAY = re.compile(rf"\b({_MONTH_NAMES})\.? (\d{{1,2}})(?:st|nd|rd|th)?\b(?![\d:])")
_MONTH_ABBR_YEAR = re.compile(rf"\b({'|'.join(_MONTH_ABBR)})\.? (?=\d{{4}}\b)")


def _month(name: str) -> str:
    return _MONTHS_EN[_MONTH_ABBR[name]] if name in _MONTH_ABBR else name


def _day_month(m: re.Match) -> str:
    d = int(m.group(1))
    if not 1 <= d <= 31:
        return m.group()
    # the optional "." belongs to an abbreviation ("Nov."); after "January" it ends the sentence
    tail = "." if m.group().endswith(".") and m.group(2) not in _MONTH_ABBR else ""
    return f"the {_words(d, to='ordinal')} of {_month(m.group(2))}{tail}"


def _month_day(m: re.Match) -> str:
    d = int(m.group(2))
    return f"{_month(m.group(1))} {_words(d, to='ordinal')}" if 1 <= d <= 31 else m.group()


def _caps_word(m: re.Match) -> str:
    """misaki spells out unknown ALL-CAPS words (CORRAN -> C-O-R-R-A-N). Long ones
    with vowels are names or shouted words: read them as words. Short ones
    (FBI, HTML, NASA) are left to the voice, which handles acronyms well."""
    w = m.group()
    if re.fullmatch(_ROMAN_RE, w):
        return w  # XXIII: handled by the Roman numeral rules
    return w.capitalize() if len(re.findall(r"[AEIOUY]", w)) >= 2 else w


def _seconds(m: re.Match, one: str = "second", many: str = "seconds") -> str:
    n, space = m.group(1), m.group(2)
    if not space and m.group(3) == "s" and n.endswith("0") and "." not in n:
        before = m.string[:m.start()]
        if len(n) == 4 or re.search(r"(?:\bthe\s|['’])$", before, re.I):
            return m.group()               # "1990s", "the 80s", "'80s": decades, not seconds
    return f"{n} {one if n == '1' else many}"


def _uncaps(t: str) -> str:
    """A line written all in capitals (a heading, a running header) is read as words:
    "ELEMENTARY RULES OF USAGE", not "Elementary Rules O F Usage"."""
    letters = [c for c in t if c.isalpha()]
    words = re.findall(r"[A-Za-zÀ-ÿ]{2,}", t)
    if len(letters) >= 8 and len(words) >= 2 and sum(c.isupper() for c in letters) / len(letters) > 0.85:
        low = t.lower().capitalize()
        # Roman numerals stay numerals: "CHAPTER III" -> "Chapter III" (read "three" later);
        # a lone "i"/"v" only right after a word like "part", "chapter", "book"
        low = re.sub(r"\b[ivxlc]{2,}\b", lambda m: m.group().upper(), low)
        low = re.sub(r"\b(part|chapter|book|volume|section|act|partie|chapitre|livre|tome|acte) ([iv])\b",
                     lambda m: f"{m.group(1)} {m.group(2).upper()}", low, flags=re.I)
        return re.sub(r"(?<![\w'’])i(?![\w'’])", "I", low) if " i " in f" {low} " else low
    return t


def common_cleanup(t: str, dot: str = "dot") -> str:
    """Rules shared by English and French: glued inline code, paths, symbols, ranges."""
    t = _uncaps(t)
    for rx, rep in _GLUED:
        t = rx.sub(rep, t)
    t = _WIN_PATH.sub(lambda m: _path(m, dot), t)
    t = _ENV_ALONE.sub(lambda m: _ENV_VARS.get((m.group(1) or m.group(2)).upper(),
                                                (m.group(1) or m.group(2)).lower()), t)
    return t


def normalize_en(t: str) -> str:
    t = _EMAIL.sub(lambda m: _email(m, "at", "dot"), t)
    t = common_cleanup(t, "dot")
    t = _NIX_PATH.sub(lambda m: _path(m, "dot"), t)
    t = _DOMAIN.sub(lambda m: m.group(1).replace(".", " dot ") + m.group(2), t)
    t = _ISO_DATE.sub(_iso_date_en, t)
    t = _ranges(t, "to")
    for rx, rep in _SYMBOLS:
        t = rx.sub(rep, t)
    t = _TIME_EN.sub(_time_en, t)
    t = _SECONDS.sub(_seconds, t)
    t = _DAY_MONTH.sub(_day_month, t)
    t = _MONTH_DAY.sub(_month_day, t)
    t = _MONTH_ABBR_YEAR.sub(lambda m: _month(m.group(1)) + " ", t)
    t = re.sub(r"\b[A-Z]{5,}\b", _caps_word, t)
    for rx, rep in _WRITTEN_EN:
        t = rx.sub(rep, t)
    t = _UNIT_RE.sub(_unit_en, t)
    t = _ROMAN_HEADING.sub(lambda m: _words(roman_to_int(m.group(1))).capitalize() + m.group(2) + " ", t)
    t = _ROMAN_AFTER_KW_EN.sub(lambda m: f"{m.group(1)} {_words(roman_to_int(m.group(2)))}", t)
    t = _REGNAL_EN.sub(lambda m: f"{m.group(1)} the {_words(roman_to_int(m.group(2)), to='ordinal')}", t)
    # St. / Dr.: "St. Paul" -> Saint, "Main St." -> Street; "Dr. Smith" -> Doctor, "Elm Dr." -> Drive
    t = re.sub(r"\bSt\.(?=\s+[A-Z])", "Saint", t)
    t = re.sub(r"\b([A-Z][a-z]+)(\s+)St\.", r"\1\2Street", t)
    t = re.sub(r"\bSt\.", "Saint", t)
    t = re.sub(r"\bDr\.(?=\s+[A-Z])", "Doctor", t)
    t = re.sub(r"\b([A-Z][a-z]+)(\s+)Dr\.", r"\1\2Drive", t)
    t = re.sub(r"\bDr\.", "Doctor", t)
    return t


# --- French -------------------------------------------------------------------

_MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
              "octobre", "novembre", "décembre"]
_MONEY_FR = re.compile(r"(\d{1,3}(?:[   ]\d{3})*|\d+)(?:,(\d{1,2}))?\s?(€|\$|£)")
_CURRENCY_FR = {"€": "euros", "$": "dollars", "£": "livres"}
_ORD_FR_1 = re.compile(r"\b1(?:er|re|ère)\b")
_ORD_FR = re.compile(r"\b(\d+)(?:e|è|ème|eme)\b")
_ROMAN_ORD_FR = re.compile(rf"\b({_ROMAN_RE})(?:e|ème)\b")
_ROMAN_1ER_FR = re.compile(r"\bIer\b")
_TIME_FR = re.compile(r"\b([01]?\d|2[0-3])\s?h\s?([0-5]\d)?(?![\w])")
_DATE_FR = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_ROMAN_KW_FR = re.compile(rf"\b(chapitre|partie|livre|tome|acte|scène|article|titre|volume|section|"
                          rf"Chapitre|Partie|Livre|Tome|Acte|Scène|Article|Titre|Volume|Section|guerre|Guerre) "
                          rf"({_ROMAN_RE})\b")
_REGNAL_FR = re.compile(rf"\b([A-Z][a-zéèêëïîôûç]+) ((?=[IVX]{{2,}}\b){_ROMAN_RE})\b")


def _money_fr(m: re.Match) -> str:
    whole = re.sub(r"[   ]", "", m.group(1))
    cents = m.group(2)
    out = f"{whole} {_CURRENCY_FR[m.group(3)]}"
    if cents and int(cents):
        out += f" {int(cents.ljust(2, '0'))}"
    return out


def _time_fr(m: re.Match) -> str:
    h, mi = int(m.group(1)), m.group(2)
    out = f"{h} heure" + ("" if h <= 1 else "s")
    if mi and int(mi):
        out += f" {int(mi)}"
    return out


def _date_fr(m: re.Match) -> str:
    d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return m.group()
    return f"{'premier' if d == 1 else d} {_MONTHS_FR[mo - 1]} {y}"


_UNITS_FR = {
    "W": ("watt", "watts"), "kW": ("kilowatt", "kilowatts"), "ms": ("milliseconde", "millisecondes"),
    "min": ("minute", "minutes"), "Go": ("gigaoctet", "gigaoctets"), "Mo": ("mégaoctet", "mégaoctets"),
    "To": ("téraoctet", "téraoctets"), "GB": ("gigaoctet", "gigaoctets"), "MB": ("mégaoctet", "mégaoctets"),
    "fps": ("image par seconde", "images par seconde"),
}
_UNIT_FR_RE = re.compile(r"(?<![\w.,])(-?\d[\d\s]*(?:[.,]\d+)?)\s?(" + "|".join(sorted(_UNITS_FR, key=len, reverse=True))
                         + r")(?![\w/])")
_SECONDS_FR = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)(\s?)(s|sec)(?![\w/])")
_SYMBOLS_FR = [
    (re.compile(r"(\d)\s?[×x]\s?(\d)"), r"\1 par \2"),
    (re.compile(r"(\d)\s?[×x](?![\w])"), r"\1 fois"),
    (re.compile(r"[≈~]\s?(?=[\d$€£])"), "environ "),
    (re.compile(r"\s?→\s?"), " à "),
    (re.compile(r"\s?±\s?"), " plus ou moins "),
    (re.compile(r"≥\s?"), "au moins "),
    (re.compile(r"≤\s?"), "au plus "),
]


def _unit_fr(m: re.Match) -> str:
    n, (one, many) = m.group(1).strip(), _UNITS_FR[m.group(2)]
    return f"{n} {one if n in ('1', '0', '0,5') else many}"


def normalize_fr(t: str) -> str:
    t = _EMAIL.sub(lambda m: _email(m, "arobase", "point"), t)
    t = common_cleanup(t, "point")
    t = _NIX_PATH.sub(lambda m: _path(m, "point"), t)
    t = _ranges(t, "à")
    for rx, rep in _SYMBOLS_FR:
        t = rx.sub(rep, t)
    for rx, rep in _WRITTEN_FR:
        t = rx.sub(rep, t)
    t = _UNIT_FR_RE.sub(_unit_fr, t)
    t = _SECONDS_FR.sub(lambda m: _seconds(m, "seconde", "secondes"), t)
    t = _DOMAIN.sub(lambda m: m.group(1).replace(".", " point ") + m.group(2), t)
    t = _DATE_FR.sub(_date_fr, t)
    t = _MONEY_FR.sub(_money_fr, t)
    t = _TIME_FR.sub(_time_fr, t)
    t = re.sub(r"\s?°\s?C\b", " degrés Celsius", t)
    t = re.sub(r"\s?°\s?F\b", " degrés Fahrenheit", t)
    t = _ROMAN_1ER_FR.sub("premier", t)
    t = _ROMAN_ORD_FR.sub(lambda m: m.group() if m.group(1) in ("L", "C")  # "Le", "Ce"
                          else _words(roman_to_int(m.group(1)), lang="fr", to="ordinal"), t)
    t = _ORD_FR_1.sub(lambda m: "première" if m.group().endswith(("re", "ère")) else "premier", t)
    t = _ORD_FR.sub(lambda m: _words(int(m.group(1)), lang="fr", to="ordinal"), t)
    t = _ROMAN_KW_FR.sub(lambda m: f"{m.group(1)} {roman_to_int(m.group(2))}", t)
    t = _REGNAL_FR.sub(lambda m: f"{m.group(1)} {roman_to_int(m.group(2))}", t)
    return t


def normalize(t: str, lang: str = "en") -> str:
    return normalize_fr(t) if lang == "fr" else normalize_en(t)
