"""Spike: does the highlight follow the reading through a long page, and leave the user alone?

Opens the book page (spikes/book_align.py builds it) in Chrome or Edge, or its PDF, and
steps through the sentences like a reading (one refresh every 0.15 s, several per sentence),
doing what the app's highlight refresh does: Target.place -> Follower -> scroll_to.
Checks:
  1. every sentence is in view and highlighted while it is "read" (the page scrolls by itself);
  2. a mouse-wheel scroll mid-reading hides the highlight, and the page isn't pulled back;
  3. coming back to the reading (scrolling it into view) brings the highlight back;
  4. a minimized window reports "unknown" (no boxes, no scrolling).

    .venv\\Scripts\\python spikes\\follow_check.py [chrome|edge] [pdf]
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spikes"))

import uiautomation as auto  # noqa: E402

import book_align as ba  # noqa: E402
import compat_probe as cp  # noqa: E402
from pointread import capture  # noqa: E402
from pointread.follow import Follower  # noqa: E402
from pointread.text import split_sentences  # noqa: E402

TICK = 0.15


def wheel(x, y, notches):
    u = ctypes.windll.user32
    u.SetCursorPos(x, y)
    for _ in range(abs(notches)):
        u.mouse_event(0x0800, 0, 0, -120 if notches > 0 else 120, 0)   # MOUSEEVENTF_WHEEL
        time.sleep(0.03)


def step(t, f, s, idx):
    """One highlight refresh, as App._update_word's job does it."""
    where, raw = t.place(s.start, s.end)
    if where == "unknown" and not getattr(t, "_diag", False):
        t._diag = True
        fg = ctypes.windll.user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(200)
        ctypes.windll.user32.GetWindowTextW(fg, buf, 200)
        print(f"   [diag] sentence {idx}: minimized={capture._is_minimized(t.hwnd)} box={t._visible_box()} "
              f"foreground={buf.value!r}", flush=True)
    show, scroll = f.observe(time.monotonic(), idx, raw[0][1] if raw else None, where)
    if scroll and t.scroll_to(s.start, s.end, where):
        f.scrolled(time.monotonic())
        return where, False, True
    return where, show and bool(t.rects(s.start, s.end)), False


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    import logging
    logging.basicConfig(level=logging.WARNING, format="%(name)s %(message)s")
    logging.getLogger("pointread.capture").setLevel(logging.DEBUG)
    args = sys.argv[1:]
    browser = "edge" if "edge" in args else "chrome"
    ba.PAGE.write_text(ba.build(), encoding="utf-8")
    page = ba.PAGE
    if "pdf" in args:
        subprocess.run([cp.CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={ba.PDF}", cp._uri(ba.PAGE)], capture_output=True, timeout=60)
        page = ba.PDF
    exe = cp.EDGE if browser == "edge" else cp.CHROME
    failures = []
    with capture.uia_thread_context():
        before = set(cp._windows())
        subprocess.Popen(cp._browser_fresh(cp._browser(exe, f"follow-{browser}", page)), stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        win = None
        for _ in range(30):
            new = [w for h, w in cp._windows().items() if h not in before and w.Name.lower().startswith(("book check", "book.pdf"))]
            if new:
                win = new[0]
                break
            time.sleep(1)
        try:
            win.SetActive(waitTime=0)
            win.GetWindowPattern().SetWindowVisualState(auto.WindowVisualState.Maximized)
            win.SetTopmost(True)
            time.sleep(4)
            pt = None
            for _ in range(25):
                r = win.BoundingRectangle
                win.SetActive(waitTime=0)
                auto.ControlFromPoint((r.left + r.right) // 2, (r.top + r.bottom) // 2)
                try:
                    els = cp._text_elements(win)
                except Exception:
                    els = []
                for el in els:
                    try:
                        fr = el.GetPattern(auto.PatternId.TextPattern).DocumentRange.FindText(ba.FIRST[:20], False, False)
                        rects = capture._rects(fr) if fr else []
                    except Exception:
                        rects = []
                    if rects:
                        pt = (rects[0][0] + 6, (rects[0][1] + rects[0][3]) // 2)
                        break
                if pt:
                    break
                time.sleep(1)
            t = capture.read_from_point(pt[0], pt[1], 30_000, False)
            sents = [s for s in split_sentences(t.text, regions=t.regions) if not s.skip]
            box = t._visible_box()
            cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
            f = Follower()
            print(f"{len(sents)} sentences; visible area {box}; hwnd {t.hwnd} minimized {capture._is_minimized(t.hwnd)}; first place {t.place(sents[0].start, sents[0].end)[0]}")

            # 1. read 60 sentences: each must end up shown
            scrolls = 0
            for i, s in enumerate(sents[:60]):
                shown = False
                for _ in range(6):
                    where, shown_now, scrolled = step(t, f, s, i)
                    scrolls += scrolled
                    shown = shown or shown_now
                    time.sleep(TICK)
                if not shown:
                    failures.append(f"sentence {i} never shown (last: {where})")
            print(f"1. read 60 sentences: {60 - len(failures)} shown, page scrolled {scrolls} times by itself")

            # 2. the user scrolls away mid-reading
            i = 60
            step(t, f, sents[i], i)
            time.sleep(TICK)
            wheel(cx, cy, 15)
            hidden = []
            for k in range(14):                       # 2 s of refreshes, moving on through sentences
                j = i + k // 4
                where, shown_now, scrolled = step(t, f, sents[j], j)
                hidden.append(not shown_now)
                if scrolled:
                    failures.append("pulled the page back after the user scrolled away")
                time.sleep(TICK)
            print(f"2. after a wheel scroll: hidden in {sum(hidden)}/{len(hidden)} refreshes, away={f.away}")
            if not all(hidden[1:4]):                  # the first look may beat Chrome's smooth scroll
                failures.append("highlight not hidden while the user scrolled")

            # 3. the user comes back to the reading
            j = i + 4
            wheel(cx, cy, -15)                         # the user scrolls back up to the reading
            time.sleep(0.2)
            back = False
            for _ in range(20):
                where, shown_now, _ = step(t, f, sents[j], j)
                back = back or shown_now
                time.sleep(TICK)
            print(f"3. back at the reading: shown={back}, away={f.away}")
            if not back:
                failures.append("highlight did not come back")

            # 4. minimized
            u = ctypes.windll.user32
            u.ShowWindow(t.hwnd, 6)                    # SW_MINIMIZE
            time.sleep(0.8)
            where, _ = t.place(sents[j].start, sents[j].end)
            print(f"4. minimized: place -> {where}, rects -> {t.rects(sents[j].start, sents[j].end)}")
            if where != "unknown":
                failures.append("minimized window still reports a position")
            u.ShowWindow(t.hwnd, 9)                    # SW_RESTORE
        finally:
            win.SetTopmost(False)
            cp._close(win)
    print("\n" + ("all good" if not failures else "FAILURES:\n  " + "\n  ".join(failures[:12])))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
