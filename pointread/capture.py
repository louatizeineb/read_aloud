"""Read on-screen text through Windows UI Automation (UIA).

Everything here touches COM objects, so all calls must happen on the same
thread, one that runs inside `uia_thread_context()`. The app keeps a dedicated
UIA worker thread for that (see app.py).

Strategy:
  1. ControlFromPoint(cursor) -> walk up to an ancestor that has TextPattern
     (Chrome/Edge/Electron documents, Word, Notepad, WordPad, Acrobat, ...).
  2. RangeFromPoint -> expand to the paragraph -> extend to the document end.
  3. Fallback for elements without TextPattern: use the element's Name/Value
     and highlight its whole bounding box.
"""
from __future__ import annotations

import bisect
import ctypes
import logging
import re
from dataclasses import dataclass, field

import uiautomation as auto
import uiautomation.uiautomation  # noqa: F401  (raw UIA client for FindAll)

log = logging.getLogger(__name__)

W = 0  # waitTime for uiautomation calls (its default sleeps 0.5 s after each)
Rect = tuple[int, int, int, int]  # left, top, right, bottom in physical pixels


def uia_thread_context():
    return auto.UIAutomationInitializerInThread(debug=False)


def cursor_pos() -> tuple[int, int]:
    return auto.GetCursorPos()


@dataclass
class Target:
    """A piece of text on screen we can read and highlight."""
    text: str
    pattern: object | None = None           # TextPattern (None = fallback mode)
    base: object | None = None              # TextRange starting at text[0]
    block_rect: Rect | None = None          # fallback: whole element box
    app: str = ""
    owner: object | None = field(default=None, repr=False)  # element whose box is the visible area
    hwnd: int = 0                                           # its top-level window
    ocr_words: list | None = field(default=None, repr=False)  # OCR mode: word boxes from a screenshot
    regions: list = field(default_factory=list)            # [(start, end, "table"|"code")] in text
    lang: str | None = None                                 # language hint (OCR engine)
    _cursor: object | None = field(default=None, repr=False)
    _cursor_off: int = 0
    _marks: list = field(default_factory=list, repr=False)   # [(offset, degenerate range)] found by search
    corrections: int = 0                                     # positions fixed by checking
    crlf_units: int = 2          # cursor steps for "\r\n": 2 in most apps, 1 in Chrome's PDF viewer (measured)
    _crlfs: list | None = field(default=None, repr=False)    # offsets of every "\r\n" in text

    def rects(self, start: int, end: int) -> list[Rect]:
        """Screen rectangles of text[start:end], clipped to the visible part of
        the document. Empty when scrolled off-screen or the window is minimized."""
        if self.hwnd and _is_minimized(self.hwnd):
            return []
        if self.ocr_words is not None:
            from .ocr import merge_line_rects
            hit = [w.rect for w in self.ocr_words if w.start < end and w.end > start]
            return clip_rects(merge_line_rects(hit), self.block_rect)
        if self.base is None:
            return [self.block_rect] if self.block_rect else []
        try:
            r = self._locate(start, end)
            return clip_rects(_rects(r), self._visible_box())
        except Exception as e:  # provider went away, page navigated, ...
            log.debug("rects failed: %s", e)
            return []

    def place(self, start: int, end: int) -> tuple[str, list[Rect]]:
        """Where text[start:end] is relative to the visible area, and its boxes (unclipped):
        "in", "below", "above", "off" (the app reports no boxes, i.e. scrolled out) or
        "unknown" (OCR / fallback / minimized / error: nothing to scroll)."""
        if self.base is None or self.ocr_words is not None or (self.hwnd and _is_minimized(self.hwnd)):
            return "unknown", []
        box = self._visible_box()
        try:
            raw = _rects(self._locate(start, end))
        except Exception as e:
            log.debug("place failed: %s", e)
            return "unknown", []
        if box is None:
            return "unknown", raw
        if not raw:
            return "off", raw
        bl, bt, br, bb = box
        if max(r[3] for r in raw) > bb + 2:
            return ("above" if min(r[1] for r in raw) < bt - 2 else "below"), raw
        if min(r[1] for r in raw) < bt - 2:
            return "above", raw
        return "in", raw

    def scroll_to(self, start: int, end: int, where: str) -> bool:
        """Turn the page towards text[start:end] (it is `where`: "below", "above" or "off").

        Uses the document's ScrollPattern (page down / page up) when it has one: in Chrome,
        TextRange.ScrollIntoView moves the page but then every text box reads as empty until
        a real wheel scroll, and it doesn't move at all for text far below (measured,
        spikes/follow_check.py). Page down keeps the boxes valid and turns the page the way a
        reader would: the line at the bottom ends up near the top. Apps without a
        ScrollPattern get ScrollIntoView. Only when the document itself is on screen (not a
        background tab: Chrome would scroll a page you aren't looking at)."""
        if self.base is None or self.ocr_words is not None:
            return False
        box = self._visible_box()
        if box is None or not self.is_shown([box]):
            return False
        try:
            side = where if where in ("above", "below") else self._side(start, end)
            scroller = self._scroller()
            if scroller is not None and side in ("above", "below"):
                amount = auto.ScrollAmount.LargeIncrement if side == "below" else auto.ScrollAmount.LargeDecrement
                scroller.Scroll(auto.ScrollAmount.NoAmount, amount, waitTime=0)
                log.debug("page %s towards offset %d", "down" if side == "below" else "up", start)
                return True
            self._locate(start, min(len(self.text), start + 1)).ScrollIntoView(True, waitTime=0)
            log.debug("scrolled offset %d into view", start)
            return True
        except Exception as e:
            log.debug("scroll failed: %s", e)
            return False

    def _side(self, start: int, end: int) -> str | None:
        """Is text[start:end] above or below the visible text? (For apps that give no
        boxes for text out of view, like Chrome.)"""
        try:
            vis = self.pattern.GetVisibleRanges()
            if not vis:
                return None
            r = self._locate(start, end)
            S, E = auto.TextPatternRangeEndpoint.Start, auto.TextPatternRangeEndpoint.End
            # raw COM calls: uiautomation's CompareEndpoints passes its wrapper, not the range
            if r.textRange.CompareEndpoints(E, vis[0].textRange, S) <= 0:
                return "above"
            if r.textRange.CompareEndpoints(S, vis[-1].textRange, E) >= 0:
                return "below"
            return None
        except Exception as e:
            log.debug("visible-range compare failed: %s", e)
            return None

    def _scroller(self):
        """The document (or its nearest ancestor) with a vertical ScrollPattern, or None."""
        if getattr(self, "_scroll_el", 0) != 0:
            return self._scroll_el
        self._scroll_el, c = None, self.owner
        for _ in range(6):
            if c is None:
                break
            try:
                sp = c.GetPattern(auto.PatternId.ScrollPattern)
                if sp and sp.VerticallyScrollable:
                    self._scroll_el = sp
                    break
                c = c.GetParentControl()
            except Exception:
                break
        return self._scroll_el

    # -- count, then check -----------------------------------------------------------
    # Positions are found by moving a text cursor N characters, which matches the
    # captured text exactly on a static page (measured in Chrome, spikes/drift_check.py).
    # But live pages change while being read (ads, lazy images, counters): text
    # inserted above shifts every later position. So each position is checked by
    # reading the characters actually there; on a mismatch the expected text is
    # looked up nearby and the correction is remembered ("marks") for what follows.

    def _locate(self, start: int, end: int):
        cur = self._checked_cursor(start)
        r = cur.Clone()
        r.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.End, auto.TextUnit.Character,
                             self.units(end) - self.units(start), waitTime=W)
        return r

    # -- characters vs cursor steps ----------------------------------------------------
    # The captured text and the app's text cursor don't always count the same way: Chrome's
    # PDF viewer gives a "\r\n" at the end of every visual line but moves over it in ONE
    # step, so counting characters drifted by one more character on every line (reported
    # 1 Dec: the highlight ended up a paragraph ahead). How "\r\n" counts is measured once.

    def units(self, off: int) -> int:
        """Cursor steps from text[0] to text[off]."""
        if self.crlf_units == 2:
            return off
        if self._crlfs is None:
            self._crlfs = [m.start() for m in re.finditer("\r\n", self.text)]
        return off - bisect.bisect_left(self._crlfs, off - 1)   # each "\r\n" fully before off: one step less

    def _measure_crlf(self) -> None:
        """Move the cursor just past the first "\r\n" and see which character is there."""
        i = self.text.find("\r\n")
        if i < 0 or i + 3 >= len(self.text):
            return
        after = self.text[i + 2:i + 10]
        try:
            for steps in (2, 1):
                c = _collapsed(self.base.Clone())
                c.Move(auto.TextUnit.Character, i + steps, waitTime=W)
                probe = c.Clone()
                probe.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.End, auto.TextUnit.Character, len(after),
                                         waitTime=W)
                if (probe.GetText(len(after) + 4) or "").startswith(after[:4]):
                    self.crlf_units = steps
                    if steps != 2:
                        log.info("this app moves over a line break (\\r\\n) in %d step", steps)
                    return
        except Exception as e:
            log.debug("line-break measure failed: %s", e)

    def _checked_cursor(self, start: int):
        off, mark = self._mark_before(start)
        cur = mark.Clone()
        if start != off:
            cur.Move(auto.TextUnit.Character, self.units(start) - self.units(off), waitTime=W)
        expect = _probe_key(self.text[start:start + 24])
        if not expect or _text_at(cur, len(expect) + 2).startswith(expect):
            if expect:
                self._add_mark(start, cur)
            return cur
        fixed = _relocate(cur, expect, crlf_units=self.crlf_units)
        if fixed is not None:
            self.corrections += 1
            log.debug("highlight position corrected at offset %d", start)
            self._add_mark(start, fixed)
            return fixed
        return cur

    def _mark_before(self, at: int):
        if not self._marks:
            self._marks = [(0, _collapsed(self.base.Clone()))]
            self._measure_crlf()
        i = bisect.bisect_right([m[0] for m in self._marks], at) - 1
        return self._marks[max(i, 0)]

    def _add_mark(self, off: int, rng) -> None:
        offs = [m[0] for m in self._marks]
        i = bisect.bisect_left(offs, off)
        if i < len(offs) and offs[i] == off:
            self._marks[i] = (off, _collapsed(rng.Clone()))
            return
        self._marks.insert(i, (off, _collapsed(rng.Clone())))
        if len(self._marks) > 400:
            del self._marks[1:200]

    def is_shown(self, rects: list[Rect]) -> bool:
        """Is this text really on screen at `rects`? Hit-tests the centre of the
        first box and checks it belongs to the document being read. Catches a
        background browser tab (Chrome keeps reporting boxes for it, at wrong
        positions, and doesn't flag it off-screen) and other windows covering it."""
        if not rects:
            return False
        l, t, r, b = rects[0]
        try:
            hit = auto.ControlFromPoint((l + r) // 2, (t + b) // 2)
        except Exception:
            return True   # can't tell: don't hide
        if hit is None:
            return False
        if self.owner is None:   # OCR / fallback: same top-level window is enough
            return not self.hwnd or _top_hwnd(hit) == self.hwnd
        c = hit
        for _ in range(30):
            if c is None:
                return False
            try:
                if auto.ControlsAreSame(c, self.owner):
                    return True
                c = c.GetParentControl()
            except Exception:
                return True
        return False

    def _visible_box(self) -> Rect | None:
        if self.owner is None:
            return None
        try:
            r = self.owner.BoundingRectangle
            return (r.left, r.top, r.right, r.bottom)
        except Exception:
            return None

    def _range_at(self, start: int):
        """Degenerate range at offset `start`, moved from a cached cursor
        (moving from the base each time is O(n) per call on long pages)."""
        if self._cursor is None:
            self._cursor = self.base.Clone()
            self._cursor.MoveEndpointByRange(auto.TextPatternRangeEndpoint.End, self._cursor,
                                             auto.TextPatternRangeEndpoint.Start, waitTime=W)
            self._cursor_off = 0
        delta = start - self._cursor_off
        if delta:
            moved = self._cursor.Move(auto.TextUnit.Character, delta, waitTime=W)
            self._cursor_off += moved if isinstance(moved, int) else delta
        return self._cursor.Clone()


def _probe_key(t: str) -> str:
    """The first few visible characters of `t` (no line breaks or placeholders), used
    to check that a cursor sits where we think it does."""
    t = re.sub(r"[\r\n￼­​]", "", t).lstrip()
    return t[:8]


def _text_at(cur, n: int) -> str:
    probe = cur.Clone()
    probe.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.End, auto.TextUnit.Character, n, waitTime=W)
    return _probe_key(probe.GetText(n + 8) or "") if n else ""


def _relocate(cur, expect: str, reach: int = 400, crlf_units: int = 2):
    """Find `expect` near `cur` and return a cursor at it (the occurrence closest
    to where we expected it), or None."""
    span = cur.Clone()
    back = -(span.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.Start, auto.TextUnit.Character, -reach,
                                     waitTime=W) or 0)
    span.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.End, auto.TextUnit.Character, reach + 30, waitTime=W)
    chunk = span.GetText(2 * reach + 200) or ""
    hits, i = [], chunk.find(expect)
    while i >= 0:
        hits.append(i)
        i = chunk.find(expect, i + 1)
    steps = (lambda i: i) if crlf_units == 2 else (lambda i: i - chunk.count("\r\n", 0, i))
    for i in sorted(hits, key=lambda h: abs(steps(h) - back)):
        for nudge in (0, -1, 1, -2, 2):   # chunk indices can be off by one around line breaks
            c = cur.Clone()
            c.Move(auto.TextUnit.Character, steps(i) - back + nudge, waitTime=W)
            if _text_at(c, len(expect) + 2).startswith(expect):
                return c
    return None


def _collapsed(rng):
    rng.MoveEndpointByRange(auto.TextPatternRangeEndpoint.End, rng,
                            auto.TextPatternRangeEndpoint.Start, waitTime=W)
    return rng


def clip_rects(rects: list[Rect], box: Rect | None) -> list[Rect]:
    """Intersect each rect with `box`; drop the ones fully outside it."""
    if box is None:
        return rects
    bl, bt, br, bb = box
    if br <= bl or bb <= bt:
        return []
    out = []
    for l, t, r, b in rects:
        l, t, r, b = max(l, bl), max(t, bt), min(r, br), min(b, bb)
        if r > l and b > t:
            out.append((l, t, r, b))
    return out


def _is_minimized(hwnd: int) -> bool:
    try:
        return bool(ctypes.windll.user32.IsIconic(hwnd))
    except Exception:
        return False


def _top_hwnd(ctrl) -> int:
    try:
        top = ctrl.GetTopLevelControl()
        return top.NativeWindowHandle if top else 0
    except Exception:
        return 0


def _rects(text_range) -> list[Rect]:
    out = []
    for r in text_range.GetBoundingRectangles() or []:
        # > 2 px wide: a range starting at a line break also reports a 1 px sliver at the
        # end of the previous line, which would draw a stray blob there
        if r.right - r.left > 2 and r.bottom > r.top:
            out.append((r.left, r.top, r.right, r.bottom))
    return out


def _text_pattern_ancestor(ctrl, max_up: int = 12):
    """The element whose TextPattern covers the most text around `ctrl`.

    Chromium (Chrome, Edge, Opera, Electron) gives every paragraph its own
    TextPattern, so the nearest one would stop reading at the paragraph end.
    Prefer the outermost Document with TextPattern; else the nearest one.
    """
    c, nearest, doc = ctrl, None, None
    for _ in range(max_up):
        if c is None:
            break
        try:
            p = c.GetPattern(auto.PatternId.TextPattern)
            if p is not None:
                nearest = nearest or (c, p)
                if c.ControlType == auto.ControlType.DocumentControl:
                    doc = (c, p)
        except Exception:
            pass
        try:
            c = c.GetParentControl()
        except Exception:
            break
    return doc or nearest or (None, None)


def _app_name(ctrl) -> str:
    try:
        top = ctrl.GetTopLevelControl()
        return (top.Name or "")[:60] if top else ""
    except Exception:
        return ""


LOOK_BACK, LOOK_AHEAD = 1500, 800  # characters read around the pointer to find its sentence


def _collapse(rng):
    rng.MoveEndpointByRange(auto.TextPatternRangeEndpoint.End, rng,
                            auto.TextPatternRangeEndpoint.Start, waitTime=W)
    return rng


def sentence_at(pattern, x: int, y: int):
    """(degenerate range at the start of the sentence under (x, y), its length).

    Doesn't trust the app's own "paragraph" unit: Edge's PDF viewer and many
    web pages expand it to a huge block or the whole page, so reading started
    at the top. Instead we read the text around the pointer and find the
    sentence with our own splitter, the same one that splits what gets read.
    """
    from .text import split_sentences
    pt = _collapse(pattern.RangeFromPoint(x, y))
    back = pt.Clone()
    back.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.Start, auto.TextUnit.Character, -LOOK_BACK, waitTime=W)
    before = back.GetText(LOOK_BACK + 50)
    ahead = pt.Clone()
    ahead.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.End, auto.TextUnit.Character, LOOK_AHEAD, waitTime=W)
    after = ahead.GetText(LOOK_AHEAD + 50)
    window, k = before + after, len(before)
    sents = split_sentences(window, analyze=False)
    hit = next((s for s in sents if s.end > k), None)   # the sentence under the pointer, or the next one
    if hit is None:
        return pt, 0
    start = pt.Clone()
    if hit.start != k:
        # move from the pointer, not from the window start: shorter distance, less drift
        start.Move(auto.TextUnit.Character, hit.start - k, waitTime=W)
    return start, hit.end - hit.start


def paragraph_at(x: int, y: int) -> list[Rect]:
    """Rectangles of the sentence under (x, y), for the hover highlight: what
    lights up is exactly where reading will start."""
    ctrl = auto.ControlFromPoint(x, y)
    if ctrl is None:
        return []
    owner, pattern = _text_pattern_ancestor(ctrl)
    if pattern is None:
        r = ctrl.BoundingRectangle
        return [(r.left, r.top, r.right, r.bottom)] if _readable_name(ctrl) else []
    try:
        start, n = sentence_at(pattern, x, y)
        start.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.End, auto.TextUnit.Character, n, waitTime=W)
        return clip_rects(_rects(start), _box(owner))
    except Exception as e:
        log.debug("paragraph_at failed: %s", e)
        return []


def _box(ctrl) -> Rect | None:
    try:
        r = ctrl.BoundingRectangle
        return (r.left, r.top, r.right, r.bottom)
    except Exception:
        return None


def read_from_point(x: int, y: int, max_chars: int = 30_000, ocr: bool = True) -> Target | None:
    """Text from the sentence under (x, y) to the end of the document."""
    ctrl = auto.ControlFromPoint(x, y)
    if ctrl is None:
        return None
    owner, pattern = _text_pattern_ancestor(ctrl)
    if pattern is None:
        return _no_text(ctrl, x, y, ocr)
    try:
        rng, _ = sentence_at(pattern, x, y)
        rng.MoveEndpointByRange(auto.TextPatternRangeEndpoint.End, pattern.DocumentRange,
                                auto.TextPatternRangeEndpoint.End, waitTime=W)
        text = rng.GetText(max_chars)
        if not text.strip():  # e.g. an image inside a browser document
            return _no_text(ctrl, x, y, ocr)
        return Target(text=text, pattern=pattern, base=rng, app=_app_name(owner),
                      owner=owner, hwnd=_top_hwnd(owner), regions=structure_regions(owner, pattern, rng, text))
    except Exception as e:
        log.warning("read_from_point failed: %s", e)
        return _no_text(ctrl, x, y, ocr)


def read_visible(x: int, y: int, max_chars: int = 30_000, ocr: bool = True) -> Target | None:
    """Text from the top of the visible part of the document under (x, y)."""
    ctrl = auto.ControlFromPoint(x, y)
    owner, pattern = _text_pattern_ancestor(ctrl) if ctrl else (None, None)
    if pattern is None:
        return _no_text(ctrl, x, y, ocr, from_top=True) if ctrl else None
    try:
        visible = pattern.GetVisibleRanges()
        if not visible:
            return None
        rng = visible[0].Clone()
        rng.MoveEndpointByRange(auto.TextPatternRangeEndpoint.End, pattern.DocumentRange,
                                auto.TextPatternRangeEndpoint.End, waitTime=W)
        text = rng.GetText(max_chars)
        return Target(text=text, pattern=pattern, base=rng, app=_app_name(owner), regions=structure_regions(owner, pattern, rng, text),
                      owner=owner, hwnd=_top_hwnd(owner))
    except Exception as e:
        log.warning("read_visible failed: %s", e)
        return None


def _readable_name(ctrl) -> str:
    text = ""
    try:
        p = ctrl.GetPattern(auto.PatternId.ValuePattern)
        if p is not None:
            text = p.Value or ""
    except Exception:
        pass
    return text or ctrl.Name or ""


def _fallback(ctrl) -> Target | None:
    text = _readable_name(ctrl)
    if not text.strip():
        return None
    r = ctrl.BoundingRectangle
    return Target(text=text, block_rect=(r.left, r.top, r.right, r.bottom), app=_app_name(ctrl),
                  hwnd=_top_hwnd(ctrl))


# --- OCR fallback ----------------------------------------------------------------

OCR_MIN_W, OCR_MIN_H = 200, 100  # smaller elements are buttons/labels: read their name


def _ocr_region(ctrl) -> Rect | None:
    """The element under the pointer if it's a big content area, else its window."""
    for c in (ctrl, _top_control(ctrl)):
        try:
            r = c.BoundingRectangle
        except Exception:
            continue
        if r.right - r.left >= OCR_MIN_W and r.bottom - r.top >= OCR_MIN_H:
            u = ctypes.windll.user32  # clip to the virtual screen
            vl, vt = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
            vr, vb = vl + u.GetSystemMetrics(78), vt + u.GetSystemMetrics(79)
            box = (max(r.left, vl), max(r.top, vt), min(r.right, vr), min(r.bottom, vb))
            if box[2] - box[0] >= OCR_MIN_W and box[3] - box[1] >= OCR_MIN_H:
                return box
    return None


def _top_control(ctrl):
    try:
        return ctrl.GetTopLevelControl()
    except Exception:
        return None


def _no_text(ctrl, x: int, y: int, ocr: bool, from_top: bool = False) -> Target | None:
    """No TextPattern here. Big content area -> OCR it; small control -> its name."""
    if ocr:
        region = _ocr_region(ctrl)
        if region is not None:
            t = read_ocr(region, x, y, from_top=from_top, hwnd=_top_hwnd(ctrl), app=_app_name(ctrl))
            if t is not None:
                return t
    return _fallback(ctrl)


def read_ocr(region: Rect, x: int, y: int, from_top: bool = False, hwnd: int = 0, app: str = "") -> Target | None:
    """OCR `region` and return the text from the paragraph under (x, y) to the end."""
    from . import ocr as ocr_mod
    if not ocr_mod.available():
        return None
    try:
        page = ocr_mod.read_region(region)
    except Exception as e:
        log.warning("OCR failed: %s", e)
        return None
    if not page.text.strip():
        return None
    start = 0
    if not from_top:
        start = ocr_sentence_start(page, x, y)
    words = [ocr_mod.OcrWord(w.start - start, w.end - start, w.rect) for w in page.words if w.start >= start]
    log.info("OCR read %d chars (%s) from %s", len(page.text) - start, page.lang, region)
    return Target(text=page.text[start:], block_rect=region, app=app, hwnd=hwnd, ocr_words=words, lang=page.lang)


def ocr_sentence_start(page, x: int, y: int) -> int:
    """Offset in page.text of the sentence under (x, y): the word under the
    pointer (or the nearest one below/after it), then the start of its sentence."""
    from .text import split_sentences
    if not page.words:
        return 0

    def dist(w):
        l, t, r, b = w.rect
        dx = max(l - x, 0, x - r)
        dy = max(t - y, 0, y - b)
        return (dy * 4 + dx, w.start)  # same line first
    word = min(page.words, key=dist)
    sents = split_sentences(page.text, analyze=False)
    hit = next((s for s in sents if s.end > word.start), None)
    return hit.start if hit else word.start


# --- structure: tables and code blocks inside the captured text --------------------------

MAX_CODE_ELEMENTS = 300


def structure_regions(owner, pattern, rng, text: str) -> list[tuple[int, int, str]]:
    """Where tables and code blocks sit in `text`, from the app's own structure (Chromium
    exposes <table> as a Table element and <pre><code> as a group holding only a "code"
    element). The splitter turns each into one block skipped with a soft tick, so reading
    goes on after it. Inline code inside a sentence is kept. Best effort: [] on any error."""
    found: list[tuple[int, int, str]] = []
    try:
        elements = [(c, "table") for c in (rng.GetChildren() or []) if c.ControlTypeName == "TableControl"]
        uia = auto.uiautomation._AutomationClient.instance().IUIAutomation
        cond = uia.CreatePropertyCondition(auto.PropertyId.LocalizedControlTypeProperty, "code")
        arr = owner.Element.FindAll(4, cond)          # TreeScope_Descendants
        for i in range(min(arr.Length if arr else 0, MAX_CODE_ELEMENTS)):
            code = auto.Control.CreateControlFromElement(arr.GetElement(i))
            parent = code.GetParentControl()
            if parent is None:
                continue
            kids = parent.GetChildren()
            if kids and all((k.LocalizedControlType or "") == "code" for k in kids):
                elements.append((parent, "code"))     # a code block, not inline code
    except Exception as e:
        log.debug("structure scan failed: %s", e)
        return found
    seen = set()
    for el, kind in elements:
        try:
            sub = _range_from_child(pattern, el).GetText(200_000)
        except Exception:
            continue
        sub = sub.strip()
        if len(sub) < 2 or sub in seen:
            continue
        seen.add(sub)
        start = text.find(sub)
        if start >= 0:
            found.append((start, start + len(sub), kind))
    return sorted(found)


def _range_from_child(pattern, el):
    """TextPattern.RangeFromChild. uiautomation's own wrapper passes the class's Element
    property instead of the child's (AttributeError), so call the raw COM method."""
    return auto.TextRange(textRange=pattern.pattern.RangeFromChild(el.Element))
