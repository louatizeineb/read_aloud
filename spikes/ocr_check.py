"""Spike: the OCR fallback, end to end (Day 5).

Opens sources where UI Automation gives no text, in Chrome (throwaway profile):
  pdf    spikes/compat/sample.pdf   (Chrome's PDF viewer exposes no text)
  image  spikes/compat/sample.png   (an image of text, generated here)
and checks that read_from_point() falls back to OCR: right paragraph, reads to
the end, French accents kept, word boxes on the word.

    .venv\\Scripts\\python spikes\\ocr_check.py            # both
    .venv\\Scripts\\python spikes\\ocr_check.py image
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
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import compat_probe as cp  # noqa: E402
from pointread import capture, ocr  # noqa: E402

PNG = cp.FIX / "sample.png"
PARAS = [
    "Read Aloud OCR test. The first paragraph is only filler.",
    "The marmalade lighthouse stood at the edge of the harbour. Its keeper counted ships every evening.",
    "Le lendemain, elle est partie très tôt pour éviter la pluie.",
    "A final paragraph ends the image, so reading should stop here.",
]
results: list[tuple[str, bool, str]] = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def make_png():
    img = QImage(1100, 520, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setPen(QColor("black"))
    p.setFont(QFont("Georgia", 15))
    y = 40
    for para in PARAS:
        rect = p.boundingRect(40, y, 1020, 400, Qt.TextFlag.TextWordWrap, para)
        p.drawText(rect, Qt.TextFlag.TextWordWrap, para)
        y = rect.bottom() + 40
    p.end()
    img.save(str(PNG))


def run(name, path, title):
    print(f"--- {name}")
    before = set(cp._windows())
    subprocess.Popen(cp._browser(cp.CHROME, f"ocr-{name}", path),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    win = cp._wait_window(before, title)
    if win is None:
        check(f"{name}: window opens", False)
        return
    try:
        win.SetActive(waitTime=0)
        win.GetWindowPattern().SetWindowVisualState(auto.WindowVisualState.Maximized)
        win.SetTopmost(True)
        time.sleep(7)  # let the PDF viewer finish loading and zooming
        r = win.BoundingRectangle
        t0 = time.perf_counter()
        page = ocr.read_region((r.left, r.top, r.right, r.bottom))
        check(f"{name}: OCR of the whole window", "marmalade" in page.text,
              f"{(time.perf_counter() - t0) * 1000:.0f} ms, {len(page.words)} words, lang {page.lang}")
        mark = next((w for w in page.words if page.text[w.start:w.end].lower().startswith("marmalade")), None)
        if mark is None:
            return
        x, y = (mark.rect[0] + mark.rect[2]) // 2, (mark.rect[1] + mark.rect[3]) // 2
        t0 = time.perf_counter()
        target = capture.read_from_point(x, y)
        ms = (time.perf_counter() - t0) * 1000
        check(f"{name}: read_from_point uses OCR", target is not None and target.ocr_words is not None,
              f"{ms:.0f} ms")
        if not target or target.ocr_words is None:
            return
        text = target.text
        check(f"{name}: starts at the paragraph under the pointer", text.startswith("The marmalade"),
              repr(text[:40]))
        check(f"{name}: reads to the end", "stop here" in text, f"{len(text)} chars")
        check(f"{name}: French accents kept", "très tôt" in text and "éviter" in text,
              repr(text[text.find("Le lendemain"):][:60]))
        i = text.find("marmalade")
        boxes = target.rects(i, i + 9)
        check(f"{name}: word box on the word", len(boxes) == 1 and abs(boxes[0][0] - mark.rect[0]) <= 2
              and abs(boxes[0][1] - mark.rect[1]) <= 2, f"{boxes} vs OCR {mark.rect}")
        j = text.find("The marmalade")
        k = text.find("\n", j)  # end of the paragraph: it wraps onto a second line
        boxes = target.rects(j, k)
        check(f"{name}: text spanning two lines gets a box per line", len(boxes) == 2, str(boxes))
    finally:
        try:
            win.SetTopmost(False)
        except Exception:
            pass
        cp._close(win)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    qapp = QApplication(sys.argv[:1])  # noqa: F841  keep a reference; sets DPI awareness like the app
    make_png()
    which = sys.argv[1:] or ["pdf", "image"]
    with capture.uia_thread_context():
        if "pdf" in which:
            run("pdf", cp.FIX / "sample.pdf", ("sample.pdf", "Read Aloud compat page"))
        if "image" in which:
            run("image", PNG, "sample.png")
    print(f"\n{sum(ok for _, ok, _ in results)}/{len(results)} checks passed")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
