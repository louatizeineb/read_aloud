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

import ctypes
import logging
from dataclasses import dataclass, field

import uiautomation as auto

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
    lang: str | None = None                                 # language hint (OCR engine)
    _cursor: object | None = field(default=None, repr=False)
    _cursor_off: int = 0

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
            r = self._range_at(start)
            r.MoveEndpointByRange(auto.TextPatternRangeEndpoint.End, r,
                                  auto.TextPatternRangeEndpoint.Start, waitTime=W)
            r.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.End, auto.TextUnit.Character,
                                 end - start, waitTime=W)
            return clip_rects(_rects(r), self._visible_box())
        except Exception as e:  # provider went away, page navigated, ...
            log.debug("rects failed: %s", e)
            return []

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
        if r.right > r.left and r.bottom > r.top:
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


def paragraph_at(x: int, y: int) -> list[Rect]:
    """Rectangles of the paragraph under (x, y), for the hover highlight."""
    ctrl = auto.ControlFromPoint(x, y)
    if ctrl is None:
        return []
    owner, pattern = _text_pattern_ancestor(ctrl)
    if pattern is None:
        r = ctrl.BoundingRectangle
        return [(r.left, r.top, r.right, r.bottom)] if _readable_name(ctrl) else []
    try:
        rng = pattern.RangeFromPoint(x, y)
        rng.ExpandToEnclosingUnit(auto.TextUnit.Paragraph, waitTime=W)
        return _rects(rng)
    except Exception as e:
        log.debug("paragraph_at failed: %s", e)
        return []


def read_from_point(x: int, y: int, max_chars: int = 30_000, ocr: bool = True) -> Target | None:
    """Text from the paragraph under (x, y) to the end of the document."""
    ctrl = auto.ControlFromPoint(x, y)
    if ctrl is None:
        return None
    owner, pattern = _text_pattern_ancestor(ctrl)
    if pattern is None:
        return _no_text(ctrl, x, y, ocr)
    try:
        rng = pattern.RangeFromPoint(x, y)
        rng.ExpandToEnclosingUnit(auto.TextUnit.Paragraph, waitTime=W)
        rng.MoveEndpointByRange(auto.TextPatternRangeEndpoint.End, pattern.DocumentRange,
                                auto.TextPatternRangeEndpoint.End, waitTime=W)
        text = rng.GetText(max_chars)
        if not text.strip():  # e.g. an image inside a browser document
            return _no_text(ctrl, x, y, ocr)
        return Target(text=text, pattern=pattern, base=rng, app=_app_name(owner),
                      owner=owner, hwnd=_top_hwnd(owner))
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
        return Target(text=rng.GetText(max_chars), pattern=pattern, base=rng, app=_app_name(owner),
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
        start = next((a for a, b, (l, t, r, bt) in page.paragraphs if l - 8 <= x <= r + 8 and t - 8 <= y <= bt + 8),
                     next((a for a, b, (l, t, r, bt) in page.paragraphs if bt >= y), 0))
    words = [ocr_mod.OcrWord(w.start - start, w.end - start, w.rect) for w in page.words if w.start >= start]
    log.info("OCR read %d chars (%s) from %s", len(page.text) - start, page.lang, region)
    return Target(text=page.text[start:], block_rect=region, app=app, hwnd=hwnd, ocr_words=words, lang=page.lang)
