"""Text preparation: sentence splitting, cleanup for speech, language guess.

Sentences are kept as character offsets into the *raw* captured text, so the
highlighter can map them back onto the screen. Cleanup for the voice model is
applied per sentence and never changes those offsets.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .normalize import normalize

# Abbreviations that end with a dot but don't end a sentence.
_ABBREV = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e",
    "fig", "no", "vol", "p", "pp", "ch", "inc", "ltd", "co", "jan", "feb", "mar",
    "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "approx",
    # French
    "m", "mme", "mlle", "env", "cf", "ex", "av", "bd",
}

_END = re.compile(r"[.!?…]+[\"'”’»)\]]*(?=\s+|$)")


@dataclass
class Sentence:
    start: int  # offset in the raw text
    end: int    # exclusive
    text: str   # raw slice, stripped
    lang: str = "en"
    block: int = 0          # index of the line/paragraph it came from
    kind: str = "text"      # "text" | "heading" | "item" (list item)
    prefix: str = ""        # spoken before the sentence, e.g. "First," for a list item
    skip: bool = False      # page clutter: not read
    block_end: bool = False  # last sentence of its block


# Bullets and list numbers at the start of a line ("• ", "- ", "1. ", "2) ", "a) ").
_MARKER = re.compile(r"^[ \t]*(?:[•◦▪‣·∙●○■□–—*-]|\d{1,3}[.)]|[a-z]\))[ \t]+(?=\S)")


_HARD_END = re.compile(r"[.!?…:;][\"'”’»)\]]*$")


def logical_blocks(raw: str) -> list[tuple[int, int]]:
    """(start, end) of each paragraph-like block in `raw`.

    Some apps (PDF viewers above all) give text with a line break at the end of
    every *visual* line. Those soft breaks are joined back, so a sentence that
    wraps isn't cut in two (which would mean a pause, or even a "heading").
    A break stays hard after sentence punctuation, before a list bullet, at a
    blank line, and after a short line (headings, list items, last lines).
    """
    lines = [(m.start(), m.end()) for m in re.finditer(r"[^\r\n]+", raw) if raw[m.start():m.end()].strip()]
    if not lines:
        return []
    lengths = sorted(len(raw[a:b].strip()) for a, b in lines if len(raw[a:b].strip()) >= 20)
    typical = lengths[int(0.8 * (len(lengths) - 1))] if len(lengths) >= 3 else None
    blocks = [list(lines[0])]
    for (a, b) in lines[1:]:
        prev = raw[blocks[-1][0]:blocks[-1][1]]
        last_line = prev.splitlines()[-1].strip()
        nxt = raw[a:b].strip()
        gap = raw[blocks[-1][1]:a]
        soft = False
        if "\n\n" not in gap.replace("\r", "") and not _MARKER.match(raw[a:b]) and not _HARD_END.search(last_line):
            if last_line.endswith("-") or nxt[:1].islower():
                soft = True   # "exam-|ple", "the harbour and|the keeper"
            elif typical and len(last_line) >= 0.75 * typical and len(last_line.split()) >= 5:
                soft = True   # a full-width line that runs on into "Maria said…"
        if soft:
            blocks[-1][1] = b
        else:
            blocks.append([a, b])
    return [tuple(x) for x in blocks]


def split_sentences(raw: str, analyze: bool = True) -> list[Sentence]:
    """Split raw text into sentences, breaking at paragraph-like blocks
    (headings, list items, paragraphs; soft line wraps are joined). With
    `analyze`, also marks headings, list items, clutter and language."""
    out: list[Sentence] = []
    items: set[int] = set()
    for bi, (b_start, b_end) in enumerate(logical_blocks(raw)):
        btext = raw[b_start:b_end]
        first = len(out)
        marker = _MARKER.match(btext)
        pos = marker.end() if marker else 0   # the bullet itself is neither read nor lit
        if marker:
            items.add(bi)
        for m in _END.finditer(btext, pos):
            end = m.end()
            if _next_is_lower(btext, end):
                continue  # '"Why?" she asked.' / 'approx. five' stay one sentence
            word = re.search(r"(\S+)$", btext[pos:m.start()])
            if word and m.group().startswith(".") and len(m.group().rstrip("\"'”’»)]")) == 1:
                w = word.group(1).lower().strip("(\"'“«")
                if w in _ABBREV or re.fullmatch(r"[a-z]", w) or re.fullmatch(r"\d+", w) and _next_is_digit(btext, end):
                    continue
                if not btext[:m.start()].strip(" \t").count(" ") and re.fullmatch(r"[IVXLC]+", word.group(1)):
                    continue  # "II. Decline": a numbered heading, not a sentence end
            _add(out, raw, b_start + pos, b_start + end)
            pos = end
        if pos < len(btext):
            _add(out, raw, b_start + pos, b_start + len(btext))
        for s in out[first:]:
            s.block = bi
        if len(out) > first:
            out[-1].block_end = True
    if analyze:
        assign_languages(out)
        _mark_structure(out, items)
    return out


# --- structure: headings, list items, clutter ----------------------------------

_CLUTTER = {
    "share", "share this", "share this article", "tweet", "subscribe", "subscribe to our newsletter",
    "sign in", "log in", "login", "sign up", "register", "menu", "home", "skip to content",
    "skip to main content", "accept", "accept all", "accept all cookies", "reject all",
    "cookie settings", "manage cookies", "advertisement", "ad", "sponsored", "read more", "show more",
    "see more", "load more", "related", "related articles", "copy link", "print", "email", "facebook",
    "twitter", "x", "linkedin", "pinterest", "whatsapp", "reddit", "comments", "reply", "like",
    "follow", "follow us", "back to top", "loading", "close", "search", "next", "previous",
    # French
    "partager", "s'abonner", "abonnez-vous", "se connecter", "connexion", "publicité",
    "lire la suite", "voir plus", "tout accepter", "tout refuser", "fermer", "rechercher",
}
_CLUTTER_SENTENCE = re.compile(
    r"\b(we use cookies|this (site|website) uses cookies|accept (all )?cookies|"
    r"nous utilisons des cookies|ce site utilise des cookies)\b", re.I)
_ORDINALS = {"en": ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth",
                    "Ninth", "Tenth"],
             "fr": ["Premièrement", "Deuxièmement", "Troisièmement", "Quatrièmement",
                    "Cinquièmement", "Sixièmement", "Septièmement", "Huitièmement",
                    "Neuvièmement", "Dixièmement"]}
_NEXT = {"en": "Next", "fr": "Ensuite"}
_FINALLY = {"en": "Finally", "fr": "Enfin"}


def _norm_line(t: str) -> str:
    return re.sub(r"[^\w' -]+", "", t.lower()).strip()


def _mark_structure(out: list[Sentence], items: set[int]) -> None:
    blocks: dict[int, list[Sentence]] = {}
    for s in out:
        blocks.setdefault(s.block, []).append(s)
    order = sorted(blocks)

    # Clutter: denylisted lines, cookie banners, and short lines repeated 3+ times.
    counts: dict[str, int] = {}
    for b in order:
        key = _norm_line(" ".join(s.text for s in blocks[b]))
        counts[key] = counts.get(key, 0) + 1
    for b in order:
        sents = blocks[b]
        line = " ".join(s.text for s in sents)
        key = _norm_line(line)
        short = len(line) <= 40 and len(line.split()) <= 6
        if key in _CLUTTER or (short and counts[key] >= 3) or any(_CLUTTER_SENTENCE.search(s.text) for s in sents):
            for s in sents:
                s.skip = True

    # Headings: a short single-sentence line with no closing punctuation, followed by more text.
    for n, b in enumerate(order):
        sents = blocks[b]
        if b in items or len(sents) != 1 or sents[0].skip or n == len(order) - 1:
            continue
        t = sents[0].text
        if len(t) <= 80 and len(t.split()) <= 12 and not re.search(r"[.!?…,;\"”»]$", t):
            sents[0].kind = "heading"

    # List items: number each run of consecutive items ("First, … Second, … Finally, …").
    run: list[int] = []
    for b in order + [None]:
        if b is not None and b in items and not blocks[b][0].skip:
            run.append(b)
            continue
        for k, rb in enumerate(run):
            for s in blocks[rb]:
                s.kind = "item"
            head = blocks[rb][0]
            lang = head.lang if head.lang in _ORDINALS else "en"
            if len(run) >= 3 and k == len(run) - 1:
                word = _FINALLY[lang]
            elif k < len(_ORDINALS[lang]):
                word = _ORDINALS[lang][k]
            else:
                word = _NEXT[lang]
            head.prefix = word + ","
        run = []


def pause_after(sentences: list[Sentence], i: int) -> float:
    """Silence (seconds) after sentence i: longer after headings, list items
    and paragraph ends than between sentences of one paragraph."""
    s = sentences[i]
    if not s.block_end:
        return 0.15
    if s.kind == "heading":
        return 0.65
    if s.kind == "item":
        return 0.35
    return 0.45


def _next_is_digit(s: str, i: int) -> bool:
    j = i
    while j < len(s) and s[j] == " ":
        j += 1
    return j < len(s) and s[j].isdigit()


def _next_is_lower(s: str, i: int) -> bool:
    rest = s[i:].lstrip()
    return bool(rest) and rest[0].islower()


def _add(out: list[Sentence], raw: str, a: int, b: int) -> None:
    seg = raw[a:b]
    lead = len(seg) - len(seg.lstrip())
    trail = len(seg) - len(seg.rstrip())
    a, b = a + lead, b - trail
    if b > a and re.search(r"\w", raw[a:b]):
        out.append(Sentence(a, b, raw[a:b]))


# --- cleanup for speech -----------------------------------------------------

_CITATION = re.compile(r"\s*\[\s*(\d+|citation needed|[a-z])\s*\]", re.I)
_URL = re.compile(r"https?://([^/\s]+)\S*")
_SPOKEN = {
    "e.g.": "for example", "i.e.": "that is", "etc.": "et cetera", "vs.": "versus",
    "Mr.": "Mister", "Mrs.": "Missus",  # Dr. / St. depend on context: see normalize.py
    "&": " and ", "%": " percent",
}


def clean_for_speech(text: str, lang: str = "en") -> str:
    t = _CITATION.sub("", text)
    t = _URL.sub(lambda m: m.group(1).removeprefix("www."), t)
    t = re.sub(r"(\w)-\s+(\w)", r"\1\2", t)  # hyphenated line breaks
    t = normalize(t, lang)
    if lang == "en":
        for k, v in _SPOKEN.items():
            t = t.replace(k, v)
    t = re.sub(r"[*_#`|~^]+", " ", t)  # markdown / table debris
    t = re.sub(r"\s+", " ", t).strip()
    return t


def looks_like_code(text: str) -> bool:
    """Heuristic: lines heavy in symbols are code or table rows; skip them."""
    if len(text) < 12:
        return False
    sym = sum(text.count(c) for c in "{}[]();=<>/\\|_$")
    return sym / len(text) > 0.12


# --- language guess (English / French) --------------------------------------

_FR = set("le la les des un une et est que qui dans pour pas sur au aux du ce cette "
          "avec sont il elle nous vous ils elles mais ou donc ne se sa son ses leur "
          "très plus été être avoir fait comme où lui".split())
_EN = set("the a an and is are was were that which in for not on to of this with be "
          "have has it he she we you they but or so its their very more been as".split())


def _stopword_guess(text: str) -> str:
    """Fallback when lingua isn't installed."""
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿœæ']+", text.lower())
    if not words:
        return "en"
    fr = sum(w in _FR for w in words) + 2 * len(re.findall(r"[àâçéèêëîïôûùœ]", text.lower()))
    en = sum(w in _EN for w in words)
    return "fr" if fr > en else "en"


_detector = None


def _lingua():
    """EN/FR lingua detector in low-accuracy mode (small and fast), or None."""
    global _detector
    if _detector is None:
        try:
            from lingua import Language, LanguageDetectorBuilder
            _detector = (LanguageDetectorBuilder.from_languages(Language.ENGLISH, Language.FRENCH)
                         .with_low_accuracy_mode().build(), Language.FRENCH)
        except Exception:
            _detector = False
    return _detector or None


def mask_proper_nouns(text: str) -> str:
    """Drop words that say nothing about the language: capitalized words that
    don't start a sentence (names, places), ALL-CAPS acronyms, and numbers."""
    out, start = [], True
    for tok in re.findall(r"\S+", text):
        core = tok.strip("\"'“”«»()[]—–-,;:")
        name_like = core[:1].isupper() and (not start or any(c.isupper() for c in core[1:]))
        if core and (name_like or core.isdigit() or (len(core) > 1 and core.isupper())):
            pass
        elif core:
            out.append(tok)
        start = bool(re.search(r"[.!?…:]$", tok)) or tok in ("\"", "“", "«")
    return " ".join(out)


def _french_confidence(text: str) -> tuple[float, int]:
    """(confidence that `text` is French, number of informative words)."""
    masked = mask_proper_nouns(text)
    n = len(re.findall(r"[^\W\d_]+", masked))
    if not n:
        return 0.5, 0
    d = _lingua()
    if d is None:
        return (0.9 if _stopword_guess(masked) == "fr" else 0.1), n
    detector, french = d
    return detector.compute_language_confidence(masked, french), n


def guess_lang(text: str, default: str = "en", min_words: int = 3, threshold: float = 0.5) -> str:
    """'fr' or 'en'. Falls back to `default` when there's too little evidence."""
    p, n = _french_confidence(text)
    if n < min_words:
        return default
    if p >= threshold and p > 0.5:
        return "fr"
    if 1 - p >= threshold and p < 0.5:
        return "en"
    return default


def assign_languages(sentences: list[Sentence]) -> None:
    """Language per sentence, with context so one name or short line can't flip it:
    a paragraph gets a language when the evidence is clear (75%, 4+ words); short
    lines (headings, "Merci") take the next paragraph's language, else the previous
    one's, else the whole text's; a single sentence only overrides its paragraph
    when very clear (90%, 4+ words)."""
    if not sentences:
        return
    doc = guess_lang(" ".join(s.text for s in sentences)[:3000], default="en", min_words=1)
    by_block: dict[int, list[Sentence]] = {}
    for s in sentences:
        by_block.setdefault(s.block, []).append(s)
    order = sorted(by_block)
    clear = {b: guess_lang(" ".join(s.text for s in by_block[b]), default="", min_words=4, threshold=0.75)
             for b in order}
    resolved: dict[int, str] = {}
    for n, b in enumerate(order):
        lang = clear[b]
        if not lang:  # a heading introduces what follows; otherwise continue what came before
            lang = next((clear[x] for x in order[n + 1:n + 4] if clear[x]), "")
            lang = lang or next((resolved[x] for x in reversed(order[:n])), doc)
        resolved[b] = lang
    for b in order:
        sents, block_lang = by_block[b], resolved[b]
        for s in sents:
            s.lang = guess_lang(s.text, default=block_lang, min_words=4, threshold=0.9) \
                if len(sents) > 1 else block_lang
