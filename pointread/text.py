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


# Lines that aren't prose: they are never joined with the text around them, and a
# run of them becomes one block that is skipped with a soft tick (issue reported 1 Dec:
# reading stopped or garbled at code blocks, tables and command lines in chat apps).
_TABLE_LINE = re.compile(r"^\s*\|.*\|\s*$|^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$|^[^\t]*\t[^\t]*\t")
_CODE_START = re.compile(
    r"^\s*(?:def |class |import \w|from [\w.]+ import |return\b|elif |else:|try:|except\b|finally:|"
    r"for \w+ in .+:|while .+:|if .+:\s*$|const |let |var |function\b|public |private |#include|"
    r"@\w+|\}|\{|</?\w+[ >])")
_COMMAND = re.compile(
    r"^\s*(?:PS [A-Za-z]:\\[^>]*>|\$ |> |&\s*['\"]|\.?\.?[\\/]?\.?venv[\\/]|"
    r"(?:python|py|pip|git|npm|npx|node|cd|dir|ls|powershell|pwsh|winget|choco|conda|curl|wget|docker|"
    r"cargo|make|gh|nvidia-smi|notepad|explorer|start|code|type|cat|echo|set|export|sudo|apt|brew)"
    r"(?:\.exe)?\s+\S|[A-Z][a-z]+-[A-Z][A-Za-z]+\b)")    # ... and PowerShell Verb-Noun commands
_PATH_LINE = re.compile(r"^\s*(?:[A-Za-z]:|%\w+%|\$env:\w+|~|\.{1,2})?[\\/][^\s]*\s*$|^\s*(?:[A-Za-z]:|%\w+%)\\[^\s]*\s*$")


def line_kind(line: str) -> str:
    """"table", "code" or "text" for one line of captured text."""
    s = line.strip()
    if not s:
        return "text"
    if _norm_line(s) in _CLUTTER or _CLUTTER_LINE.match(s):
        return "clutter"                       # interface text: its own block, never joined, skipped
    if _TABLE_LINE.search(line):
        return "table"
    if _COMMAND.match(s) or _PATH_LINE.match(s) or _CODE_START.match(s) or looks_like_code(s):
        return "code"
    if (line.startswith("    ") or line.startswith("\t")) and re.search(r"[=(){};]", s):
        return "code"                          # indented code
    return "text"


def blocks_with_kinds(raw: str, regions=None) -> list[tuple[int, int, str]]:
    """(start, end, kind) of each paragraph-like block in `raw`; kind is "text",
    "code" or "table".

    Some apps (PDF viewers above all) give text with a line break at the end of
    every *visual* line. Those soft breaks are joined back, so a sentence that
    wraps isn't cut in two (which would mean a pause, or even a "heading").
    A break stays hard after sentence punctuation, before a list bullet, at a
    blank line, after a short line (headings, list items, last lines), and
    around code, table and command lines; consecutive such lines form one block.
    """
    lines = [(m.start(), m.end()) for m in re.finditer(r"[^\r\n]+", raw) if raw[m.start():m.end()].strip()]
    if not lines:
        return []
    kinds = [line_kind(raw[a:b]) for a, b in lines]
    for i, (a, b) in enumerate(lines):
        # the app said this is inside a table / code block (capture.structure_regions)
        hit = next((k for ra, rb, k in (regions or ()) if ra <= a < rb), None)
        if hit:
            kinds[i] = hit
        elif i and kinds[i - 1] == "code" and kinds[i] == "text" and not _HARD_END.search(raw[a:b].strip()) \
                and re.search(r"[\\$=]|--\w|\w\(\)", raw[a:b]):
            kinds[i] = "code"                  # the next line of a code block (a path, $var, --flag, x = y)
    lengths = sorted(len(raw[a:b].strip()) for (a, b), k in zip(lines, kinds) if k == "text"
                     and len(raw[a:b].strip()) >= 20)
    typical = lengths[int(0.8 * (len(lengths) - 1))] if len(lengths) >= 3 else None
    blocks = [[lines[0][0], lines[0][1], kinds[0]]]
    for (a, b), kind in zip(lines[1:], kinds[1:]):
        prev_kind = blocks[-1][2]
        if kind != "text" or prev_kind != "text":
            if kind in ("code", "table") and kind == prev_kind:
                blocks[-1][1] = b              # the next line of the same code block / table
            else:
                blocks.append([a, b, kind])
            continue
        prev = raw[blocks[-1][0]:blocks[-1][1]]
        last_line = prev.splitlines()[-1].strip()
        nxt = raw[a:b].strip()
        gap = raw[blocks[-1][1]:a]
        soft = False
        marker = _MARKER.match(raw[a:b])
        dash = bool(marker) and marker.group().strip() in ("–", "—") and raw[a + marker.end():b][:1].islower()
        if dash:
            marker = None                      # "Louella didn't answer | — not right away": a wrapped dash
        if "\n\n" not in gap.replace("\r", "") and not marker and not _HARD_END.search(last_line):
            if last_line.endswith("-") or nxt[:1].islower() or dash:
                soft = True   # "exam-|ple", "the harbour and|the keeper"
            elif typical and len(last_line) >= 0.75 * typical and len(last_line.split()) >= 5:
                soft = True   # a full-width line that runs on into "Maria said…"
        if soft:
            blocks[-1][1] = b
        else:
            blocks.append([a, b, kind])
    return [tuple(x) for x in blocks]


def logical_blocks(raw: str, regions=None) -> list[tuple[int, int]]:
    """(start, end) of each block (see blocks_with_kinds)."""
    return [(a, b) for a, b, _ in blocks_with_kinds(raw, regions)]


# --- page furniture ---------------------------------------------------------------
# PDF viewers (and paged documents in general) give the page numbers, running headers and
# footers as text between the pages: "…kept under the\r\n12/1/26, 4:50 PM Book check\r\n
# file:///…/book.html 1/17\r\nfloor." (Chrome's PDF viewer, measured 1 Dec). They were read
# aloud and cut sentences in two at every page break.
_PAGE_NO = re.compile(r"^\s*(?:(?:page|p\.|seite|página)\s*)?[-–—]?\s*(\d{1,4}|[ivxlc]{1,7})\s*[-–—]?\s*"
                      r"(?:(?:/|of|sur|de|von)\s*\d{1,4})?\s*$", re.I)
_SENTENCE_END = re.compile(r"[.!?…\"”’»]\s*$")
_HEADING_NO = re.compile(r"^(?:chapter|part|book|section|lesson|unit|act|scene|rule|step|exercise|appendix|"
                         r"chapitre|partie|livre|leçon|acte|scène|étape|exercice|annexe)\s+[\dIVXLC]+\b", re.I)


def page_furniture(raw: str) -> list[tuple[int, int]]:
    """(start, end) of each line of page furniture in `raw`:
    - a lone page number ("12", "Page 3", "3 of 20", "- 7 -", "xii") in paged text;
    - a short line repeated far apart (a running header or footer), when its numbers change
      from one to the next (a page counter) or the text is paged and it isn't a sentence.
    Paged text: Chrome's PDF line breaks ("\r\r\n"), or two or more page numbers that go up."""
    lines = [(m.start(), m.end()) for m in re.finditer(r"[^\r\n]+", raw) if raw[m.start():m.end()].strip()]
    numbers = []
    for a, b in lines:
        m = _PAGE_NO.match(raw[a:b])
        if m and not (m.group(1).isalpha() and m.group(1).lower() in ("i", "v", "x", "l", "c")
                      and not raw[a:b].strip().lower().startswith(("page", "p."))):
            numbers.append((a, b, m.group(1)))
    digits = [int(n) for _, _, n in numbers if n.isdigit()]
    rising = sum(y > x for x, y in zip(digits, digits[1:]))
    paged = "\r\r\n" in raw or (len(digits) >= 2 and rising >= max(1, (len(digits) - 1) * 2 // 3))
    out = [(a, b) for a, b, _ in numbers] if paged else []
    groups: dict[str, list[tuple[int, int]]] = {}
    for a, b in lines:
        line = raw[a:b].strip()
        if 3 <= len(line) <= 120:
            groups.setdefault(re.sub(r"\d+", "#", line.lower()), []).append((a, b))
    for key, spans in groups.items():
        if len(spans) < 2 or min(y[0] - x[1] for x, y in zip(spans, spans[1:])) < 300:
            continue                           # once, or repeated close together: content
        texts = [raw[a:b].strip() for a, b in spans]
        if _HEADING_NO.match(texts[0]):
            continue                           # "Chapter 1", "Chapter 2": headings, not a page counter
        counter = "#" in key and len(set(texts)) > 1
        # a header without a page number: short, and not a sentence (or the end of one)
        label = len(texts[0]) <= 60 and not _SENTENCE_END.search(texts[0]) and not re.search(r"[.!?] [A-Z]", texts[0])
        if counter or (label and (paged or len(spans) >= 3)):
            out.extend(spans)
    return sorted(set(out))


def mask_page_furniture(raw: str) -> str:
    """`raw` with page furniture blanked, same length (offsets stay valid for the highlight).
    The whole gap between the text before and after it becomes one line break, so a sentence
    cut by a page break is joined back like any wrapped line."""
    furn = page_furniture(raw)
    if not furn:
        return raw
    is_furn = set(furn)
    lines = [(m.start(), m.end()) for m in re.finditer(r"[^\r\n]+", raw) if raw[m.start():m.end()].strip()]
    chars = list(raw)
    prev_end, k = 0, 0
    while k < len(lines):
        if lines[k] not in is_furn:
            prev_end = lines[k][1]
            k += 1
            continue
        j = k
        while j < len(lines) and lines[j] in is_furn:
            j += 1
        next_start = lines[j][0] if j < len(lines) else len(raw)
        for i in range(prev_end, next_start):
            chars[i] = " "
        if prev_end > 0 and j < len(lines):
            chars[prev_end] = "\n"
        k = j
    return "".join(chars)


def split_sentences(raw: str, analyze: bool = True, regions=None) -> list[Sentence]:
    """Split raw text into sentences, breaking at paragraph-like blocks
    (headings, list items, paragraphs; soft line wraps are joined). With
    `analyze`, also marks headings, list items, clutter and language.
    Page furniture (page numbers, running headers and footers) is blanked first."""
    raw = mask_page_furniture(raw)
    out: list[Sentence] = []
    items: dict[int, str] = {}              # block -> its list marker ("•", "1.", "a)")
    for bi, (b_start, b_end, bkind) in enumerate(blocks_with_kinds(raw, regions)):
        btext = raw[b_start:b_end]
        if bkind != "text":                  # code block / table (one tick) or interface text (skipped)
            _add(out, raw, b_start, b_end)
            if out and out[-1].start >= b_start:
                out[-1].block, out[-1].kind, out[-1].block_end = bi, bkind, True
                out[-1].skip = bkind == "clutter"
            continue
        first = len(out)
        marker = _MARKER.match(btext)
        pos = marker.end() if marker else 0   # the bullet itself is neither read nor lit
        if marker:
            items[bi] = marker.group().strip()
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
# Interface text of chat apps and editors (seen in the Claude app's UI Automation text):
# button labels, relative times, tool-call summaries, task states.
_CLUTTER.update({
    "copy", "copy code", "copied", "fork from here", "pin as chapter", "read aloud", "show more", "show less",
    "load later messages", "load earlier messages", "load more messages", "retry", "regenerate", "edit",
    "thumbs up", "thumbs down", "good response", "bad response", "share", "new chat", "new", "hide sidebar",
    "show sidebar", "back", "forward", "terminal", "browser", "files", "changes", "navigation", "view options",
    "session rail", "group and sort", "done", "not done", "in progress", "pending", "stop", "send",
    "attach", "attach files", "scroll to bottom", "jump to latest",
})
_CLUTTER_LINE = re.compile(
    r"^(?:\d+\s*(?:s|sec|secs|seconds?|m|min|mins|minutes?|h|hrs?|hours?|d|days?)(?: ago)?"
    r"|(?:about |almost |over )?(?:an?|one|\d+) (?:second|minute|hour|day|week|month|year)s? ago"
    r"|yesterday|today|just now|edited|\d+ added, \d+ removed"
    r"|more options\b.*"
    r"|(?:ran|read|edited|created|searched|wrote|updated|deleted|viewed|fetched|listed|opened)\b.{0,80}"
    r"\b(?:commands?|files?|pages?|results?|lines?|tabs?|sites?)"
    r")$", re.I)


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


def _mark_structure(out: list[Sentence], items: dict[int, str]) -> None:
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
        if key in _CLUTTER or _CLUTTER_LINE.match(line.strip()) or (short and counts[key] >= 3) or any(_CLUTTER_SENTENCE.search(s.text) for s in sents):
            for s in sents:
                s.skip = True

    # Headings: a short single-sentence line with no closing punctuation, followed by more text.
    for n, b in enumerate(order):
        sents = blocks[b]
        if (b in items or len(sents) != 1 or sents[0].skip or n == len(order) - 1
                or sents[0].kind in ("code", "table")):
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
            number = re.match(r"(\d{1,3})[.)]", items[rb])
            if number:                        # "1. Form the possessive…" is read "1. Form…": the
                head.prefix = number.group(1) + "."   # author's numbering (rules, steps), not "First,"
                continue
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
