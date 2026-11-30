"""OCR fallback for apps that expose no text through UI Automation
(Kindle, images, some PDF viewers, canvas apps).

Captures a screen region with GDI (layered windows such as our own overlay are
not captured), runs the built-in Windows OCR (Windows.Media.Ocr, via the
`winrt-Windows.Media.Ocr` packages), groups lines into paragraphs and keeps a
screen box for every word so the highlight still works.

Boxes come from a screenshot, so they don't follow the text if it scrolls.
"""
from __future__ import annotations

import asyncio
import ctypes
import logging
import statistics
import threading
from ctypes import wintypes
from dataclasses import dataclass

log = logging.getLogger(__name__)

Rect = tuple[int, int, int, int]


@dataclass
class OcrWord:
    start: int  # offset in the OCR text
    end: int
    rect: Rect  # screen pixels


@dataclass
class OcrPage:
    text: str
    words: list[OcrWord]
    paragraphs: list[tuple[int, int, Rect]]  # (start, end, screen box) of each paragraph
    lang: str


# --- screen capture (GDI) -------------------------------------------------------

class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


_GDI = None


def _gdi():
    """user32/gdi32 with 64-bit-safe signatures (handles are pointers, not ints)."""
    global _GDI
    if _GDI is None:
        u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        H = wintypes.HANDLE
        u.GetDC.argtypes, u.GetDC.restype = [wintypes.HWND], wintypes.HDC
        u.ReleaseDC.argtypes, u.ReleaseDC.restype = [wintypes.HWND, wintypes.HDC], ctypes.c_int
        g.CreateCompatibleDC.argtypes, g.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
        g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        g.SelectObject.argtypes, g.SelectObject.restype = [wintypes.HDC, H], H
        g.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
        g.BitBlt.restype = wintypes.BOOL
        g.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        g.GetDIBits.restype = ctypes.c_int
        g.DeleteObject.argtypes, g.DeleteObject.restype = [H], wintypes.BOOL
        g.DeleteDC.argtypes, g.DeleteDC.restype = [wintypes.HDC], wintypes.BOOL
        _GDI = (u, g)
    return _GDI


def grab(rect: Rect) -> tuple[bytes, int, int]:
    """BGRA pixels of a screen rectangle (physical pixels), top-down."""
    l, t, r, b = rect
    w, h = r - l, b - t
    user32, gdi32 = _gdi()
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        # SRCCOPY without CAPTUREBLT: layered windows (our overlay) are left out
        if not gdi32.BitBlt(mem, 0, 0, w, h, screen, l, t, 0x00CC0020):
            raise OSError("BitBlt failed")
        bi = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0) != h:
            raise OSError("GetDIBits failed")
        return buf.raw, w, h
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)


# --- Windows OCR -------------------------------------------------------------------

_engines: dict[str, object] = {}


def available() -> bool:
    try:
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401
        return True
    except Exception:
        return False


def _engine(lang: str | None):
    from winrt.windows.globalization import Language
    from winrt.windows.media.ocr import OcrEngine
    key = lang or "profile"
    if key not in _engines:
        e = None
        if lang:
            tag = {"en": "en-US", "fr": "fr-FR"}.get(lang, lang)
            if OcrEngine.is_language_supported(Language(tag)):
                e = OcrEngine.try_create_from_language(Language(tag))
        _engines[key] = e or OcrEngine.try_create_from_user_profile_languages()
    return _engines[key]


def _run(coro_factory, timeout: float = 10.0):
    """Run a WinRT coroutine on its own thread (the UIA worker is an STA thread)."""
    box: dict = {}

    def target():
        try:
            box["result"] = asyncio.run(coro_factory())
        except Exception as e:  # pragma: no cover - surfaced below
            box["error"] = e
    th = threading.Thread(target=target, daemon=True)
    th.start()
    th.join(timeout)
    if "error" in box:
        raise box["error"]
    if "result" not in box:
        raise TimeoutError("OCR timed out")
    return box["result"]


def _recognize(pixels: bytes, w: int, h: int, lang: str | None):
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter

    engine = _engine(lang)
    if engine is None:
        raise RuntimeError("no Windows OCR language installed")

    async def go():
        writer = DataWriter()
        writer.write_bytes(pixels)
        bmp = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8,
                                                     w, h, BitmapAlphaMode.PREMULTIPLIED)
        return await engine.recognize_async(bmp)
    result = _run(go)
    tag = engine.recognizer_language.language_tag
    lines = []
    for line in result.lines:
        words = []
        for wd in line.words:
            r = wd.bounding_rect
            words.append((wd.text, (r.x, r.y, r.x + r.width, r.y + r.height)))
        if words:
            lines.append(words)
    return lines, tag[:2]


Line = list  # [(word, (l, t, r, b)), ...] in image pixels


def _box(items) -> tuple:
    return (min(b[0] for b in items), min(b[1] for b in items), max(b[2] for b in items), max(b[3] for b in items))


def group_paragraphs(lines: list[Line]) -> list[list[Line]]:
    """A new paragraph starts where the gap above a line is larger than ~0.8 line height."""
    if not lines:
        return []
    boxes = [_box([b for _, b in ln]) for ln in lines]
    height = statistics.median(b[3] - b[1] for b in boxes) or 1
    paras: list[list[Line]] = [[lines[0]]]
    for i in range(1, len(lines)):
        if boxes[i][1] - boxes[i - 1][3] > 0.8 * height:
            paras.append([])
        paras[-1].append(lines[i])
    return paras


def compose(paras: list[list[Line]], origin: tuple[int, int], lang: str) -> OcrPage:
    """Paragraphs of lines -> one text ("\n" between paragraphs, " " between lines)
    with a screen box for every word and paragraph."""
    ox, oy = origin
    text: list[str] = []
    words: list[OcrWord] = []
    spans = []
    pos = 0
    for pi, para in enumerate(paras):
        if pi:
            text.append("\n")
            pos += 1
        start, pbox = pos, None
        for li, ln in enumerate(para):
            for wi, (w, b) in enumerate(ln):
                if li or wi:
                    text.append(" ")
                    pos += 1
                rect = (int(b[0] + ox), int(b[1] + oy), int(b[2] + ox + 0.5), int(b[3] + oy + 0.5))
                words.append(OcrWord(pos, pos + len(w), rect))
                text.append(w)
                pos += len(w)
                pbox = rect if pbox is None else (min(pbox[0], rect[0]), min(pbox[1], rect[1]),
                                                  max(pbox[2], rect[2]), max(pbox[3], rect[3]))
        spans.append((start, pos, pbox))
    return OcrPage("".join(text), words, spans, lang)


def layout(lines: list[Line], origin: tuple[int, int], lang: str) -> OcrPage:
    return compose(group_paragraphs(lines), origin, lang)


def _para_text(para: list[Line]) -> str:
    return " ".join(w for ln in para for w, _ in ln)


def _overlap(a: tuple, b: tuple) -> float:
    """Intersection over the smaller box."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1
    return w * h / small


def read_region(rect: Rect, lang: str | None = None) -> OcrPage:
    """OCR a screen rectangle. Without `lang` it starts with the user's Windows
    language, then re-reads the paragraphs written in the other language (EN/FR)
    with that language's engine, so French accents and English words both survive."""
    from .text import guess_lang
    pixels, w, h = grab(rect)
    lines, used = _recognize(pixels, w, h, lang)
    paras = group_paragraphs(lines)
    if lang is None and paras:
        langs = [guess_lang(_para_text(p), default=used, min_words=4) for p in paras]
        for other in sorted(set(langs) - {used}):
            try:
                lines2, used2 = _recognize(pixels, w, h, other)
            except Exception as e:
                log.debug("second OCR pass (%s) failed: %s", other, e)
                continue
            if used2 != other:
                continue  # no engine for that language
            paras2 = group_paragraphs(lines2)
            for i, (p, pl) in enumerate(zip(paras, langs)):
                if pl != other:
                    continue
                pb = _box([b for ln in p for _, b in ln])
                best = max(paras2, key=lambda q: _overlap(pb, _box([b for ln in q for _, b in ln])), default=None)
                if best is not None and _overlap(pb, _box([b for ln in best for _, b in ln])) > 0.6:
                    paras[i] = best
        used = max(set(langs), key=langs.count)
    return compose(paras, (rect[0], rect[1]), used)


def merge_line_rects(rects: list[Rect]) -> list[Rect]:
    """Join word boxes that sit on the same line into one box per line.
    Words are grouped by vertical overlap first (tops differ by a pixel or two
    between words), then joined left to right unless the gap looks like a column break."""
    lines: list[list[Rect]] = []
    for rect in sorted(rects, key=lambda x: (x[1] + x[3]) / 2):
        l, t, r, b = rect
        for line in lines:
            T, B = min(x[1] for x in line), max(x[3] for x in line)
            if min(b, B) - max(t, T) > 0.5 * min(b - t, B - T):
                line.append(rect)
                break
        else:
            lines.append([rect])
    out: list[Rect] = []
    for line in lines:
        cur: list[int] | None = None
        for l, t, r, b in sorted(line):
            if cur is not None and l - cur[2] < 3 * (b - t):
                cur = [cur[0], min(cur[1], t), max(cur[2], r), max(cur[3], b)]
            else:
                if cur is not None:
                    out.append(tuple(cur))
                cur = [l, t, r, b]
        out.append(tuple(cur))
    return sorted(out, key=lambda x: (x[1], x[0]))
