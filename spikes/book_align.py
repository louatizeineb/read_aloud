"""Spike: does the highlight stay on the sentence being read through a whole book chapter?

Builds a ~30,000-character novel-like page (dialogue in curly quotes, em dashes,
ellipses, italics, chapter headings, scene breaks), opens it in Chrome or Edge
(or a PDF of it), captures it like a Ctrl-hold on the first paragraph, and for every
sentence compares the text the highlight range really covers with the sentence.

    .venv\\Scripts\\python spikes\\book_align.py [chrome|edge] [pdf]
"""
from __future__ import annotations

import random
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spikes"))

import uiautomation as auto  # noqa: E402

import compat_probe as cp  # noqa: E402
from pointread import capture  # noqa: E402
from pointread.text import split_sentences  # noqa: E402

PAGE = cp.FIX / "book.html"
PDF = cp.FIX / "book.pdf"
FIRST = "Opening line of the marmalade chapter"


def build() -> str:
    rnd = random.Random(7)
    names = ["Maysilee", "Haymitch", "Lenore", "Wyatt", "Louella", "Ampert"]
    bits = [
        lambda: f"“We can’t stay here,” {rnd.choice(names)} said, looking back at the square.",
        lambda: f"{rnd.choice(names)} didn’t answer — not right away — and the wind kept on.",
        lambda: "The fence hummed… then it went quiet, and nobody moved for a long time.",
        lambda: f"She had read it in <i>the old book</i>, the one {rnd.choice(names)} kept under the floor.",
        lambda: "“Run,” I whispered. “Now.”",
        lambda: "It was 6:45 a.m. when the first cannon sounded; by 7, there were three more.",
        lambda: f"{rnd.choice(names)}’s hands were shaking, but the knot held.",
        lambda: "There are 24 of us, and only one goes home — that’s the rule, isn’t it?",
        lambda: "The arena smelled of pine, of smoke, of something sweet and wrong.",
        lambda: f"“Don’t,” said {rnd.choice(names)}. “Please don’t.”",
    ]
    parts = [f"<p>{FIRST} sits at the top so the reading can start here. "
             "Everything after it is there to be read aloud for a long time.</p>"]
    n = 0
    chapter = 1
    while sum(len(re.sub(r"<[^>]+>", "", p)) for p in parts) < 30_000:
        if n % 18 == 0:
            parts.append(f"<h2>Chapter {chapter}</h2>")
            chapter += 1
        elif n % 9 == 0:
            parts.append("<p style='text-align:center'>* * *</p>")
        parts.append("<p>" + " ".join(rnd.choice(bits)() for _ in range(rnd.randint(1, 5))) + "</p>")
        n += 1
    return ("<!doctype html><meta charset=utf-8><title>Book check</title>"
            "<style>body{font:18px/1.6 Georgia,serif;max-width:40em;margin:3em auto}</style>" + "".join(parts))


def key(t: str, n: int = 24) -> str:
    return re.sub(r"[^\w]", "", t).lower()[:n]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    browser = "edge" if "edge" in args else "chrome"
    PAGE.write_text(build(), encoding="utf-8")
    page = PAGE
    if "pdf" in args:
        furniture = [] if "headers" in args else ["--no-pdf-header-footer"]   # headers: date, title, URL, page n/m
        subprocess.run([cp.CHROME, "--headless=new", "--disable-gpu", *furniture,
                        f"--print-to-pdf={PDF}", cp._uri(PAGE)], capture_output=True, timeout=60)
        page = PDF
    exe = cp.EDGE if browser == "edge" else cp.CHROME
    with capture.uia_thread_context():
        before = set(cp._windows())
        subprocess.Popen(cp._browser_fresh(cp._browser(exe, f"book-{browser}", page)), stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        win = None
        for _ in range(30):
            new = [w for h, w in cp._windows().items() if h not in before and w.Name.lower().startswith(("book check", "book.pdf"))]
            if new:
                win = new[0]
                break
            time.sleep(1)
        if win is None:
            print("window not found")
            return 1
        try:
            win.SetActive(waitTime=0)
            win.GetWindowPattern().SetWindowVisualState(auto.WindowVisualState.Maximized)
            if "headers" not in args:
                win.SetTopmost(True)
            time.sleep(4)
            pt = None
            for _ in range(25):
                r = win.BoundingRectangle
                win.SetActive(waitTime=0)
                auto.ControlFromPoint((r.left + r.right) // 2, (r.top + r.bottom) // 2)
                try:
                    els = cp._text_elements(win)
                except Exception:          # the PDF viewer is still building its tree
                    els = []
                for el in els:
                    try:
                        fr = el.GetPattern(auto.PatternId.TextPattern).DocumentRange.FindText(FIRST[:20], False, False)
                        rects = capture._rects(fr) if fr else []
                    except Exception:
                        rects = []
                    if rects:
                        pt = (rects[0][0] + 6, (rects[0][1] + rects[0][3]) // 2)
                        break
                if pt:
                    break
                time.sleep(1)
            if pt is None:
                print("first line not found in", [e.ControlTypeName for e in cp._text_elements(win)][:8])
                return 1
            t = capture.read_from_point(pt[0], pt[1], 30_000, False)
            print(f"captured {len(t.text)} chars from {t.app!r}")
            if "dump" in args:
                (cp.FIX / "book_capture.txt").write_text(t.text, encoding="utf-8")
            sents = [s for s in split_sentences(t.text, regions=t.regions) if not s.skip]
            if "units" in args:              # how does the viewer's cursor count characters?
                for i, s in enumerate(sents[:12]):
                    cur = capture._collapsed(t.base.Clone())
                    moved = cur.Move(auto.TextUnit.Character, s.start, waitTime=0)
                    probe = cur.Clone()
                    probe.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.End, auto.TextUnit.Character, 12, waitTime=0)
                    got = probe.GetText(40) or ""
                    whole = t.base.Clone().GetText(s.start + 400) or ""
                    pos = whole.find(s.text[:10], max(0, s.start - 40))
                    print(f"{i:3d} off={s.start:5d} moved={moved} crlf_before={t.text[:s.start].count(chr(13) + chr(10))} "
                          f"lf={t.text[:s.start].count(chr(10))} got={got!r} want={s.text[:12]!r}")
            bad, first_bad, t0 = 0, None, time.time()
            for i, s in enumerate(sents):
                try:
                    got = t._locate(s.start, s.end).GetText(len(s.text) + 50) or ""
                except Exception as e:
                    got = f"<{e}>"
                ok = key(got).startswith(key(s.text)[:12]) or key(s.text).startswith(key(got)[:12])
                if not ok:
                    bad += 1
                    if first_bad is None:
                        first_bad = i
                    if bad <= 8:
                        print(f"XX {i:3d} off={s.start:5d}\n   want {s.text[:60]!r}\n   got  {got[:60]!r}")
            print(f"\n{bad} of {len(sents)} sentences misplaced (first at {first_bad}); "
                  f"{t.corrections} corrections; {1000 * (time.time() - t0) / max(1, len(sents)):.0f} ms per sentence")
        finally:
            cp._close(win)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
