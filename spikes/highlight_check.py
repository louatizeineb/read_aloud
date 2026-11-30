"""Spike: does the highlight land on the right pixels? (Day 3)

Opens a long test page in Chrome (throwaway profile), reads it through the real
capture path, draws the word box with the real Overlay, grabs the screen and
checks that the orange tint lands on the word and not beside it. Then:
  - overlay window styles: click-through, no-activate, not in Alt+Tab
  - focus: the browser keeps the foreground while the overlay shows
  - scrolling: boxes follow the text, then vanish when it scrolls away
  - minimizing: boxes vanish

Run it at each display scaling you care about (100 / 125 / 150 %).
Don't touch the mouse or keyboard while it runs.

    .venv\\Scripts\\python spikes\\highlight_check.py          # Chrome
    .venv\Scripts\python spikes\highlight_check.py word     # Word
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spikes"))

import uiautomation as auto  # noqa: E402
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import compat_probe as cp  # noqa: E402
from pointread import capture  # noqa: E402
from pointread.overlay import Overlay  # noqa: E402

PAGE = ROOT / "spikes" / "compat" / "long.html"
DOC = ROOT / "spikes" / "compat" / "long.rtf"
FILL_TXT = ("Filler paragraph {n}. It only exists so the page is long enough to scroll, "
            "and it says nothing about lighthouses at all.")
MARK_TXT = ("The marmalade lighthouse stood at the edge of the harbour. Its keeper counted ships "
            "every evening, and wrote their names in a small blue notebook.")
FILLER = ("<p>Filler paragraph {n}. It only exists so the page is long enough to scroll, "
          "and it says nothing about lighthouses at all.</p>")
MARKER = ("<p>The marmalade lighthouse stood at the edge of the harbour. Its keeper counted ships "
          "every evening, and wrote their names in a small blue notebook.</p>")

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def pump(qapp, secs=0.4):
    end = time.time() + secs
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.02)


def grab():
    return QGuiApplication.primaryScreen().grabWindow(0).toImage()


def px(img, x, y):
    c = img.pixelColor(x, y)
    return c.red(), c.green(), c.blue()


def tinted(a, b) -> bool:
    """The overlay changed this pixel. (Not "blue drops": Chrome's own orange
    find-match highlight may already be under the word after FindText.)"""
    return sum(abs(x - y) for x, y in zip(a, b)) > 20


def main():
    PAGE.write_text("<!doctype html><meta charset=utf-8><title>Highlight check</title>"
                    "<style>body{font:18px/1.6 Georgia,serif;max-width:40em;margin:3em auto}</style>"
                    + "".join(FILLER.format(n=i) for i in range(1, 4)) + MARKER
                    + "".join(FILLER.format(n=i) for i in range(4, 60)), encoding="utf-8")
    DOC.write_text(r"{\rtf1\ansi\deff0{\fonttbl{\f0 Calibri;}}\f0\fs24 "
                   + "".join(FILL_TXT.format(n=i) + r"\par\par " for i in range(1, 4))
                   + MARK_TXT + r"\par\par "
                   + "".join(FILL_TXT.format(n=i) + r"\par\par " for i in range(4, 60)) + "}",
                   encoding="ascii")
    app_name = sys.argv[1] if len(sys.argv) > 1 else "chrome"
    if app_name == "word":
        cmd, title = [cp.WORD, "/q", str(DOC)], "long.rtf"
    else:
        cmd, title = cp._browser(cp.CHROME, "highlight", PAGE), "Highlight check"
    print(f"app: {app_name}")
    qapp = QApplication(sys.argv[:1])
    scr = QGuiApplication.primaryScreen()
    print(f"screen {scr.geometry().getRect()} logical DPI {scr.logicalDotsPerInch():.0f} "
          f"(scaling {scr.logicalDotsPerInch() / 96:.0%})")
    overlay = Overlay()
    with capture.uia_thread_context():
        before = set(cp._windows())
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        win = cp._wait_window(before, title)
        if win is None:
            print("window not found")
            return 1
        try:
            hwnd = win.NativeWindowHandle
            win.SetActive(waitTime=0)
            win.GetWindowPattern().SetWindowVisualState(auto.WindowVisualState.Maximized)
            time.sleep(3)
            pt, _, _ = cp._find_mark(win)
            if pt is None:
                print("marker not found")
                return 1
            target = capture.read_from_point(*pt)
            i = target.text.find("marmalade")
            rects = target.rects(i, i + len("marmalade"))
            check("word box found", len(rects) == 1, str(rects))
            l, t, r, b = rects[0]

            # Pixels: tint inside the word box, none just outside it.
            clean = grab()
            overlay.set_layer("word", rects)
            pump(qapp)
            lit = grab()
            inside = [((l + r) // 2, (t + b) // 2), (l + 3, (t + b) // 2), (r - 3, (t + b) // 2)]
            outside = [(r + 8, (t + b) // 2), (l - 8, (t + b) // 2), ((l + r) // 2, t - 8), ((l + r) // 2, b + 8)]
            check("tint covers the word", all(tinted(px(clean, *p), px(lit, *p)) for p in inside),
                  f"{[(px(clean, *p), px(lit, *p)) for p in inside[:1]]}")
            check("no tint beside the word", not any(tinted(px(clean, *p), px(lit, *p)) for p in outside))

            # Styles and focus.
            u = ctypes.windll.user32
            fg = u.GetForegroundWindow()
            check("app keeps focus while overlay shows", fg == hwnd, f"fg={fg} chrome={hwnd}")
            get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
            for w in overlay._windows:
                if w.isVisible():
                    ex = get(int(w.winId()), -20)
                    check("overlay click-through (WS_EX_TRANSPARENT)", bool(ex & 0x20))
                    check("overlay never activates (WS_EX_NOACTIVATE)", bool(ex & 0x8000000))
                    check("overlay not in Alt+Tab (WS_EX_TOOLWINDOW)", bool(ex & 0x80))
            # Click-through: the window under the word is still Chrome, not the overlay.
            under = auto.ControlFromPoint((l + r) // 2, (t + b) // 2)
            check("hit-testing goes through the overlay", under is not None and
                  capture._top_hwnd(under) == hwnd, under.ControlTypeName if under else "None")

            # Scrolling: three small scrolls, then far away.
            box = target._visible_box()
            cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
            auto.MoveTo(cx, cy, waitTime=0.2)

            def wheel(n, up=False):
                (auto.WheelUp if up else auto.WheelDown)(wheelTimes=n, interval=0.05, waitTime=0.8)
            wheel(1)
            moved = target.rects(i, i + 9)
            check("box follows a small scroll", bool(moved) and moved[0][1] < t,
                  f"top {t} -> {moved[0][1] if moved else None}")
            wheel(25)
            time.sleep(1.5)
            fgw = u.GetForegroundWindow()
            print(f"    after long scroll: cursor={auto.GetCursorPos()} fg_is_chrome={fgw == hwnd} "
                  f"under={capture._app_name(auto.ControlFromPoint(cx, cy))!r}")
            gone = target.rects(i, i + 9)
            check("box vanishes when scrolled off-screen", gone == [], f"{gone} (visible area {box})")
            wheel(40, up=True)
            back = target.rects(i, i + 9)
            check("box comes back when scrolled back", len(back) == 1 and abs(back[0][1] - t) <= 2,
                  str(back))

            # Minimize.
            win.GetWindowPattern().SetWindowVisualState(auto.WindowVisualState.Minimized)
            time.sleep(0.8)
            check("box vanishes when minimized", target.rects(i, i + 9) == [],
                  f"iconic={bool(u.IsIconic(target.hwnd))} target.hwnd={target.hwnd} win={hwnd}")
            win.GetWindowPattern().SetWindowVisualState(auto.WindowVisualState.Maximized)
            win.SetActive(waitTime=0)
            time.sleep(0.8)

            # Visible? Another tab in front, or another window covering the text.
            u2 = ctypes.windll.user32
            word_now = target.rects(i, i + 9)
            check("visible when in front", target.is_shown(word_now))
            if app_name != "word":
                subprocess.Popen([cp.CHROME, f"--user-data-dir={cp.PROFILE / 'highlight'}",
                                  (cp.FIX / "structure.html").resolve().as_uri()],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                time.sleep(3)
                check("hidden when another tab is in front", not target.is_shown(target.rects(i, i + 9)),
                      f"boxes reported anyway: {target.rects(i, i + 9)}")
                win.SetActive(waitTime=0)
                auto.SendKeys("{Ctrl}w", waitTime=1.5)   # close that tab: ours is in front again
                check("visible again after closing that tab", target.is_shown(target.rects(i, i + 9)))
            before_np = set(cp._windows())
            subprocess.Popen(["notepad.exe"])
            np_win = cp._wait_window(before_np, ("Notepad", "Bloc-notes", "Untitled", "Sans titre"), timeout=10)
            time.sleep(1.5)
            try:
                covered = target.rects(i, i + 9)
                fg_root = u2.GetAncestor(u2.GetForegroundWindow(), 2)
                check("browser no longer counted as in front", fg_root != u2.GetAncestor(hwnd, 2))
                if np_win is not None:
                    r2 = np_win.BoundingRectangle
                    on_top = covered and r2.left <= covered[0][0] <= r2.right and r2.top <= covered[0][1] <= r2.bottom
                    if on_top:
                        check("hidden when another window covers it", not target.is_shown(covered))
            finally:
                if np_win is not None:
                    cp._close(np_win)
            time.sleep(1)

            # Speed of one re-query (sentence + word), as app.py does every 250 ms.
            a = target.text.find("The marmalade")
            t0 = time.perf_counter()
            for _ in range(20):
                target.rects(a, a + 60)
                target.rects(i, i + 9)
            ms = (time.perf_counter() - t0) / 20 * 1000
            check("re-query under 30 ms", ms < 30, f"{ms:.1f} ms")
        finally:
            overlay.clear()
            pump(qapp, 0.1)
            cp._close(win)
    print(f"\n{sum(ok for _, ok, _ in results)}/{len(results)} checks passed")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
