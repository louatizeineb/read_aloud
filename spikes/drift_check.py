"""Spike: does the highlight drift away from the text in a browser?

Opens a page full of things that make "character offsets" disagree between the
captured text and the browser's own text cursor (links, bold, inline images,
emoji, lists, <br>, soft hyphens, hidden text), reads it from the first
paragraph, and for every sentence compares:
  - where Target.rects() puts the sentence (what the app highlights), and
  - where the browser's own FindText finds that sentence (the truth).

    .venv\\Scripts\\python spikes\\drift_check.py            # chrome
    .venv\\Scripts\\python spikes\\drift_check.py edge       # close Edge first
"""
from __future__ import annotations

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
from PyQt6.QtWidgets import QApplication  # noqa: E402

import compat_probe as cp  # noqa: E402
from pointread import capture  # noqa: E402
from pointread.text import split_sentences  # noqa: E402

PAGE = cp.FIX / "drift.html"
HTML = """<!doctype html><meta charset=utf-8><title>Drift check</title>
<style>body{font:18px/1.6 Georgia,serif;max-width:42em;margin:2em auto} img{width:18px;height:18px}</style>
<p>Alpha sentence opens the page and has nothing special in it at all.</p>
<p>Bravo sentence has <a href="#">a link</a> in the middle of it. Charlie sentence has <b>bold words</b> and <i>italics</i> too.</p>
<p>Delta sentence has an image <img alt="" src="data:image/gif;base64,R0lGODlhAQABAAAAACw="> right here. Echo sentence comes after the image.</p>
<p>Foxtrot sentence has an emoji 😀 and another one 🎉 inside. Golf sentence follows the emoji.</p>
<ul><li>Hotel item is the first bullet.</li><li>India item is the second bullet.</li></ul>
<p>Juliet sentence ends with a line break.<br>Kilo sentence starts after the break.</p>
<p>Lima sentence has a soft&shy;hyphen and a <span style="display:none">hidden phrase</span> hidden span. Mike sentence follows.</p>
<p>November sentence has a <a href="#">link</a>, an <img alt="" src="data:image/gif;base64,R0lGODlhAQABAAAAACw="> image and <code>code</code> together.</p>
<p>Oscar sentence is near the end of the page. Papa sentence is the very last one.</p>
<script>setTimeout(function(){var p=document.createElement("p");p.textContent="Inserted paragraph appears above everything after the page has loaded, the way an advert or a cookie notice does.";var d=location.hash=="#top"?document.body.firstChild:document.getElementsByTagName("p")[2];d.parentNode.insertBefore(p, d);}, 20000);</script>
"""
LANDMARKS = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel", "India",
             "Juliet", "Kilo", "Lima", "Mike", "November", "Oscar", "Papa"]


def leaf_truth(win, words):
    """Box of each word from the smallest text element containing it: its own short
    TextPattern range, so no long-distance counting is involved."""
    out = {}
    for e in cp._text_elements(win):
        if e.ControlTypeName == "DocumentControl":
            continue
        try:
            tp = e.GetPattern(auto.PatternId.TextPattern)
            text = tp.DocumentRange.GetText(500)
        except Exception:
            continue
        for w in words:
            if w not in out and (w + " ") in text:
                r = tp.DocumentRange.FindText(w, False, False)
                rects = capture._rects(r) if r else []
                if rects:
                    out[w] = rects[0][:2]
    return out


def counted_only(target, start, n):
    """The old way: move N characters from the start, no checking."""
    r = target._range_at(start)
    r.MoveEndpointByRange(auto.TextPatternRangeEndpoint.End, r, auto.TextPatternRangeEndpoint.Start)
    r.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.End, auto.TextUnit.Character, n)
    rects = capture._rects(r)
    return rects[0][:2] if rects else None


def compare(target, win, title):
    truth = leaf_truth(win, LANDMARKS)
    print(f"\n{title}")
    print(f"{'sentence':10s} {'true box':14s} {'counted only':14s} {'counted+checked':16s}")
    bad_old = bad_new = 0
    for s in split_sentences(target.text, analyze=False):
        word = s.text.split()[0].strip("•").strip()
        if word not in LANDMARKS or word not in truth:
            continue
        t = truth[word]
        old = counted_only(target, s.start, len(word))
        got = target.rects(s.start, s.start + len(word))
        new = got[0][:2] if got else None
        near = lambda b: bool(b) and abs(b[0] - t[0]) <= 3 and abs(b[1] - t[1]) <= 3
        bad_old += not near(old)
        bad_new += not near(new)
        print(f"{word:10s} {str(t):14s} {str(old):14s}{'' if near(old) else '✗'} {str(new):16s}{'' if near(new) else '✗'}")
    print(f"off by more than 3 px: counted only {bad_old}, counted+checked {bad_new}")
    return bad_new


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    import logging
    logging.basicConfig(level=logging.WARNING, format='%(name)s %(message)s')
    logging.getLogger('pointread.capture').setLevel(logging.DEBUG)
    qapp = QApplication(sys.argv[:1])  # noqa: F841
    PAGE.write_text(HTML, encoding="utf-8")
    args = sys.argv[1:]
    browser = "edge" if "edge" in args else "chrome"
    top = "top" in args   # insert the late paragraph at the very top instead of mid-text
    exe = cp.EDGE if browser == "edge" else cp.CHROME
    bad = 0
    with capture.uia_thread_context():
        before = set(cp._windows())
        cmd = cp._browser(exe, f"drift-{browser}", PAGE)
        if top:
            cmd[-1] += "#top"
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        win = cp._wait_window(before, "Drift check")
        if win is None:
            print("window not found")
            return 1
        try:
            win.SetActive(waitTime=0)
            win.GetWindowPattern().SetWindowVisualState(auto.WindowVisualState.Maximized)
            win.SetTopmost(True)
            time.sleep(3)
            doc = None
            for _ in range(30):  # Chrome exposes page text only after a point query (as on hover)
                wr = win.BoundingRectangle
                win.SetActive(waitTime=0)
                auto.ControlFromPoint((wr.left + wr.right) // 2, (wr.top + wr.bottom) // 2)
                doc = next((el for el in cp._text_elements(win) if el.ControlTypeName == "DocumentControl"
                            and "Alpha" in el.GetPattern(auto.PatternId.TextPattern).DocumentRange.GetText(200)), None)
                if doc:
                    break
                time.sleep(1)
            if doc is None:
                print('page text never appeared:', [e.ControlTypeName for e in cp._text_elements(win)][:5])
                return 1
            dp = doc.GetPattern(auto.PatternId.TextPattern)
            ar = dp.DocumentRange.FindText("Alpha", False, False)
            a = capture._rects(ar)[0]
            target = capture.read_from_point(a[0] + 5, (a[1] + a[3]) // 2)
            t0 = time.time()
            bad += compare(target, win, "static page")
            time.sleep(max(0.0, 21.5 - (time.time() - t0)))   # the page inserts a paragraph mid-text at 20 s
            bad += compare(target, win, "after a paragraph was inserted mid-text (like an ad loading)")
            print(f"\npositions corrected by checking: {target.corrections}")
        finally:
            win.SetTopmost(False)
            cp._close(win)
    print(f"\n{bad} misplaced box(es) with counted+checked")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
