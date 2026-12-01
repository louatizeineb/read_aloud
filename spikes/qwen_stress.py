"""Spike: how sensitive is live Qwen reading to other load on this laptop?

Reads ~60 s of text sentence by sentence through the real engine process (like
the app), simulates playback from the chunk arrival times and counts gaps.
Scenarios: normal, busy CPU (most cores spinning), busy GPU (another process
doing GPU work at the same time).

    .venv\\Scripts\\python spikes\\qwen_stress.py [normal] [cpu] [gpu]
"""
import multiprocessing as mp
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pointread.engines import registry  # noqa: E402
from pointread.engines.client import EngineClient  # noqa: E402
from pointread.text import split_sentences  # noqa: E402

SR = 24000
TEXT = (ROOT / "tests" / "torture.txt").read_text(encoding="utf-8")
SENTS = [s.text for s in split_sentences("\n".join(l for l in TEXT.splitlines()[:30] if len(l) > 60))
         if not s.skip][:16]
GPU_BURN = r'''
import torch, time, sys
a = torch.randn(3000, 3000, device="cuda", dtype=torch.float16)
end = time.time() + float(sys.argv[1])
while time.time() < end:
    b = a @ a
    torch.cuda.synchronize()
    time.sleep(0.004)          # leaves gaps: a moderate load, like a video or a light game
'''


def spin(stop):
    while not stop.is_set():
        pass


def read_all(c):
    """Like the app: one request per sentence, playback starts at the first chunk."""
    t0 = time.perf_counter()
    arrivals = []                      # (arrival time, audio seconds)
    for text in SENTS:
        for audio, _ in c.stream({"text": text, "lang": "en", "voice": "qwen:Serena", "style": "neutral"}):
            arrivals.append((time.perf_counter() - t0, len(audio) / SR))
        arrivals.append((time.perf_counter() - t0, 0.15))   # the app's pause after a sentence
    play, gaps, gap_s = arrivals[0][0], 0, 0.0
    for t, d in arrivals:
        if t > play + 1e-3:
            gaps, gap_s = gaps + 1, gap_s + (t - play)
            play = t
        play += d
    audio_s = sum(d for _, d in arrivals)
    return arrivals[0][0], audio_s / (arrivals[-1][0]), gaps, gap_s, audio_s


def main():
    which = sys.argv[1:] or ["normal", "cpu", "gpu"]
    c = EngineClient("qwen", registry.python_for("qwen"), log_path=Path(tempfile.gettempdir()) / "qwen_stress.log")
    c.start()
    assert c.wait_ready(240), c.error
    list(c.stream({"text": "Warm up.", "lang": "en", "voice": "qwen:Serena"}))
    print(f"{len(SENTS)} sentences per run; CPU threads: {os.cpu_count()}", flush=True)
    for sc in which:
        stop, procs, burner = mp.Event(), [], None
        if sc == "cpu":
            procs = [mp.Process(target=spin, args=(stop,), daemon=True) for _ in range(max(1, os.cpu_count() - 2))]
            for p in procs:
                p.start()
        if sc == "gpu":
            burner = subprocess.Popen([str(registry.python_for("qwen")), "-c", GPU_BURN, "300"])
            time.sleep(3)
        try:
            ttfa, speed, gaps, gap_s, audio_s = read_all(c)
            print(f"{sc:7s} first audio {ttfa:.2f} s | {speed:.2f}x real time | gaps {gaps} ({gap_s:.1f} s) "
                  f"over {audio_s:.0f} s of audio", flush=True)
        finally:
            stop.set()
            for p in procs:
                p.join(2)
            if burner:
                burner.kill()
    c.stop()


if __name__ == "__main__":
    main()
