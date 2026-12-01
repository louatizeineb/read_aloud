"""Spike: issue #2's bar. 5 minutes of continuous reading with Qwen in a style.

Reports time to first audio, gaps counted by the player over the whole reading,
and how close the estimated word timings land (estimated end of the last word vs
the real audio length, per sentence). Scratch settings folder; you'll hear it.

    .venv\\Scripts\\python spikes\\qwen_long_read.py [minutes]
"""
import logging
import os
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="pointread-longread-")
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LOG = Path(tempfile.gettempdir()) / "pointread_long_read.log"
logging.basicConfig(level=logging.DEBUG, filename=LOG, filemode="w", encoding="utf-8",
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
for noisy in ("httpx", "httpcore", "urllib3", "PyQt6"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

from PyQt6.QtWidgets import QApplication  # noqa: E402

from pointread import app as A  # noqa: E402

MINUTES = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
raw = (ROOT / "tests" / "torture.txt").read_text(encoding="utf-8")
english = "\n".join(line for line in raw.splitlines()[:40] if len(line) > 60)     # the English prose
text = english
while len(text) < MINUTES * 60 * 15:                                               # ~15 chars per second
    text += "\n" + english

qapp = QApplication(sys.argv[:1])
a = A.App(qapp)
a.window.hide()
a.set_setting("engine", "qwen")
a.set_setting("style", "engaging")
a.set_setting("qwen_voice", "qwen:Serena")


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.02)


def wait(cond, sec):
    end = time.time() + sec
    while time.time() < end:
        pump(0.1)
        if cond():
            return True
    return False


print(f"{len(text)} characters to read (about {MINUTES:.0f} min)", flush=True)
ok = wait(lambda: a.engines.ready and a.engines.name == "qwen", 240)
print("Qwen ready:", ok, flush=True)
t0 = time.time()
a.read_text(text)
wait(lambda: a.player.busy, 60)
ttfa = time.time() - t0
print(f"first audio after {ttfa:.2f} s", flush=True)
wait(lambda: a.session is None and not a.player.busy, MINUTES * 60 * 2 + 120)
total = time.time() - t0
a.quit()
pump(1)

log = LOG.read_text(encoding="utf-8", errors="replace")
fin = re.findall(r"reading finished: (\d+) sentences in (\d+) s, (\d+) gap\(s\) totalling ([\d.]+) s", log)
errs = [abs(float(e) - float(d)) for e, d in re.findall(r"last word ends at ([\d.]+) s, the sentence audio lasts ([\d.]+) s", log)]
firsts = [float(x) for x in re.findall(r"first audio from the engine after ([\d.]+) s", log)]
print(f"\nread for {total:.0f} s")
if fin:
    n, secs, gaps, gap_s = fin[-1]
    print(f"sentences: {n}, gaps: {gaps} (total {gap_s} s)")
print(f"engine first-chunk time per sentence: median {statistics.median(firsts):.2f} s, max {max(firsts):.2f} s")
if errs:
    print(f"word estimate error at sentence end: median {statistics.median(errs):.2f} s, "
          f"90th percentile {sorted(errs)[int(0.9 * (len(errs) - 1))]:.2f} s, over {len(errs)} sentences")
print(f"log: {LOG}")
sys.stdout.flush()
os._exit(0)
