"""Click-through, always-on-top highlight layer: one window per monitor.

Qt high-DPI scaling is disabled in app.py, so Qt coordinates are physical
pixels, the same space UI Automation reports rectangles in. Each monitor gets
its own window: a single window spanning monitors with different scaling gets
resized by Windows (WM_DPICHANGED) and the boxes drift.
"""
from __future__ import annotations

import ctypes
import sys

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QPainter
from PyQt6.QtWidgets import QWidget

STYLES = {
    # kind: (fill RGBA, padding px, radius px)
    "hover": ((90, 150, 255, 45), 3, 4),
    "sentence": ((255, 205, 60, 70), 2, 3),
    "word": ((255, 150, 0, 110), 1, 3),
}

Rect = tuple[int, int, int, int]

_GWL_EXSTYLE = -20
_WS_EX_TRANSPARENT = 0x20
_WS_EX_TOOLWINDOW = 0x80
_WS_EX_LAYERED = 0x80000
_WS_EX_NOACTIVATE = 0x8000000


def _harden(hwnd: int) -> None:
    """Belt and braces on top of the Qt flags: never focus, never take clicks,
    never appear in Alt+Tab or the taskbar."""
    if sys.platform != "win32":
        return
    u = ctypes.windll.user32
    get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
    put = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
    style = get(hwnd, _GWL_EXSTYLE)
    put(hwnd, _GWL_EXSTYLE, style | _WS_EX_TRANSPARENT | _WS_EX_TOOLWINDOW | _WS_EX_LAYERED | _WS_EX_NOACTIVATE)


class _ScreenLayer(QWidget):
    def __init__(self, owner: "Overlay", geo: QRect):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._owner = owner
        self.setGeometry(geo)
        self._hardened = False

    def showEvent(self, e):
        super().showEvent(e)
        if not self._hardened:
            _harden(int(self.winId()))
            self._hardened = True

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        g = self.geometry()
        for kind, (rgba, pad, radius) in STYLES.items():
            p.setBrush(QColor(*rgba))
            for (l, t, r, b) in self._owner.layers[kind]:
                if r + pad < g.left() or l - pad > g.right() or b + pad < g.top() or t - pad > g.bottom():
                    continue
                p.drawRoundedRect(l - g.x() - pad, t - g.y() - pad, r - l + 2 * pad, b - t + 2 * pad,
                                  radius, radius)
        p.end()


class Overlay:
    """Same API as before (set_layer / clear), backed by one window per screen."""

    def set_colors(self, colors: dict[str, tuple[int, int, int, int]]) -> None:
        for kind, rgba in colors.items():
            if kind in STYLES:
                _, pad, radius = STYLES[kind]
                STYLES[kind] = (tuple(rgba), pad, radius)
        for w in self._windows:
            w.update()

    def __init__(self):
        self.layers: dict[str, list[Rect]] = {k: [] for k in STYLES}
        self._windows: list[_ScreenLayer] = []
        self._fit_screens()
        app = QGuiApplication.instance()
        app.screenAdded.connect(lambda *_: self._fit_screens())
        app.screenRemoved.connect(lambda *_: self._fit_screens())
        for s in app.screens():
            s.geometryChanged.connect(lambda *_: self._fit_screens())

    def _fit_screens(self):
        for w in self._windows:
            w.hide()
            w.deleteLater()
        self._windows = [_ScreenLayer(self, s.geometry()) for s in QGuiApplication.screens()]
        self._refresh()

    def set_layer(self, kind: str, rects) -> None:
        self.layers[kind] = [tuple(r) for r in (rects or [])]
        self._refresh()

    def clear(self, *kinds: str) -> None:
        for k in kinds or STYLES:
            self.layers[k] = []
        self._refresh()

    def isVisible(self) -> bool:
        return any(w.isVisible() for w in self._windows)

    def _refresh(self):
        for w in self._windows:
            g = w.geometry()
            hit = any(not (r < g.left() or l > g.right() or b < g.top() or t > g.bottom())
                      for rects in self.layers.values() for (l, t, r, b) in rects)
            if hit:
                if not w.isVisible():
                    w.show()
                w.update()
            elif w.isVisible():
                w.hide()
