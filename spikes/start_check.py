"""Spike: does reading start at the sentence under the pointer? Are wrapped lines joined?

Points at the word "keeper" in the middle of the 2nd sentence of a paragraph and
checks that read_from_point() starts at "Its keeper counted", and that the hover
highlight covers that sentence. Then checks a hard-wrapped text (a line break at
the end of every visual line, like PDF viewers give) is read without breaks mid-sentence.

    .venv\\Scripts\\python spikes\\start_check.py            # chrome, word, notepad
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

FIX = cp.FIX
FILLER = "Filler sentence number {n} only exists to make the page longer than one screen. "
PARA = ("The marmalade lighthouse stood at the edge of the harbour. Its keeper counted ships every "
        "evening, and wrote their names in a small blue notebook. Nobody knew why.")
WRAPPED = (
    "The marmalade lighthouse stood at the edge of the harbour, where the old\n"
    "keeper counted ships every evening and wrote their names in a small blue\n"
    "notebook that he kept in his coat. Nobody knew why he did it, and when\n"
    "Maria asked him one winter, he only smiled and kept on writing names.\n"
    "\n"
    "A final paragraph ends the file, so reading should stop here.\n"
)
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def make_fixtures():
    # Text in nested divs/spans with no <p>: the layout where an app's "paragraph" goes wrong.
    body = "<div class=a><div class=b>" + "".join(
        f"<span>{FILLER.format(n=i)}</span>" for i in range(1, 25)) + "</div><div class=b><span>" + \
        PARA.replace(". ", ".</span> <span>") + "</span></div><div>" + "".join(
        f"<span>{FILLER.format(n=i)}</span>" for i in range(25, 40)) + "</div></div>"
    (FIX / "start.html").write_text("<!doctype html><meta charset=utf-8><title>Start check</title>"
                                    "<style>body{font:18px/1.6 Georgia,serif;max-width:40em;margin:3em auto}</style>"
                                    + body, encoding="utf-8")
    (FIX / "start.rtf").write_text(r"{\rtf1\ansi\deff0{\fonttbl{\f0 Calibri;}}\f0\fs24 "
                                   + "".join(FILLER.format(n=i) for i in range(1, 8)) + r"\par\par "
                                   + PARA + r"\par\par " + "".join(FILLER.format(n=i) for i in range(8, 12))
                                   + r"\par}", encoding="ascii")
    (FIX / "wrapped.txt").write_text(WRAPPED, encoding="utf-8")


def point_at(win, needle):
    """Screen point in the middle of the first word of `needle`, found via TextPattern."""
    end = time.time() + 15
    while time.time() < end:
        for el in cp._text_elements(win):
            try:
                r = el.GetPattern(auto.PatternId.TextPattern).DocumentRange.FindText(needle, False, False)
                rects = capture._rects(r) if r else []
                if rects:
                    l, t, rr, b = rects[0]
                    return l + 8, (t + b) // 2
            except Exception:
                continue
        time.sleep(1)
    return None


def run(name, cmd, title, needle, expect_start, wrapped=False):
    print(f"--- {name}")
    before = set(cp._windows())
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    win = cp._wait_window(before, title)
    if win is None:
        check(f"{name}: window opens", False)
        return
    try:
        wp = win.GetWindowPattern()
        for _ in range(5):  # Notepad may come back minimized from its last session
            if wp.WindowVisualState == auto.WindowVisualState.Minimized:
                wp.SetWindowVisualState(auto.WindowVisualState.Normal)
                time.sleep(0.5)
            wp.SetWindowVisualState(auto.WindowVisualState.Maximized)
            win.SetActive(waitTime=0)
            time.sleep(1)
            if win.BoundingRectangle.left > -1000:
                break
        win.SetTopmost(True)
        time.sleep(2)
        pt = point_at(win, needle)
        if pt is None:
            check(f"{name}: found '{needle}'", False)
            return
        t = capture.read_from_point(*pt)
        start = t.text.lstrip()[:40].replace("\n", "|") if t else None
        check(f"{name}: starts at the sentence under the pointer", t is not None and t.text.lstrip().startswith(expect_start),
              repr(start))
        hover = capture.paragraph_at(*pt)
        check(f"{name}: hover lights up that sentence", bool(hover), f"{len(hover)} box(es), pointer {pt}")
        if t and wrapped:
            sents = [" ".join(s.text.split()) for s in split_sentences(t.text)]
            check(f"{name}: wrapped sentence read as one", sents[0].endswith("kept in his coat."), repr(sents[0][-40:]))
            check(f"{name}: no pause inside it", not split_sentences(t.text)[0].block_end)
    finally:
        try:
            win.SetTopmost(False)
        except Exception:
            pass
        cp._close(win)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    import logging
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("pointread.capture").setLevel(logging.DEBUG)
    qapp = QApplication(sys.argv[:1])  # noqa: F841
    make_fixtures()
    with capture.uia_thread_context():
        run("chrome (nested divs)", cp._browser(cp.CHROME, "start", FIX / "start.html"), "Start check",
            "keeper counted", "Its keeper counted")
        run("word", [cp.WORD, "/q", str(FIX / "start.rtf")], "start.rtf", "keeper counted", "Its keeper counted")
        run("notepad (hard-wrapped)", ["notepad.exe", str(FIX / "wrapped.txt")], "wrapped.txt",
            "keeper counted", "The marmalade lighthouse", wrapped=True)
    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
