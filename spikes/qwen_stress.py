"""Spike: how sensitive is live Qwen reading to other load on this laptop?

Reads ~60 s of text sentence by sentence through the real engine process (like
the app), simulates playback from the chunk arrival times and counts gaps.
Scenarios: normal, busy CPU (most cores spinning), busy GPU (another process
doing GPU work at the same time), heavy GPU (the same, almost without breaks).
Each run is played back twice in simulation: chunks played as they arrive, and
with the player's rebuffer (after a gap, wait for 0.8 s of audio).

    .venv\\Scripts\\python spikes\\qwen_stress.py [normal] [cpu] [gpu] [gpuheavy]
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
    time.sleep(float(sys.argv[2]))   # 4 ms: a moderate load, like a video or a light game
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
    audio_s = sum(d for _, d in arrivals)
    return arrivals, arrivals[0][0], audio_s / (arrivals[-1][0]), audio_s


def playback(arrivals, rebuffer=0.0):
    """Gaps heard: (count, seconds). After a gap, play resumes once `rebuffer` s are queued."""
    play, gaps, gap_s, i = arrivals[0][0], 0, 0.0, 0
    while i < len(arrivals):
        t, d = arrivals[i]
        if t > play + 1e-3:                       # starved
            j, have = i, d
            while have < rebuffer and j + 1 < len(arrivals):
                j += 1
                have += arrivals[j][1]
            gaps, gap_s = gaps + 1, gap_s + (arrivals[j][0] - play)
            play = arrivals[j][0] + have
            i = j + 1
            continue
        play += d
        i += 1
    return gaps, gap_s


def main():
    which = sys.argv[1:] or ["normal", "cpu", "gpu", "gpuheavy"]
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
        if sc in ("gpu", "gpuheavy"):
            burner = subprocess.Popen([str(registry.python_for("qwen")), "-c", GPU_BURN, "300",
                                       "0.004" if sc == "gpu" else "0.0005"])
            time.sleep(3)
        try:
            arrivals, ttfa, speed, audio_s = read_all(c)
            (g0, s0), (g1, s1) = playback(arrivals), playback(arrivals, 0.8)
            print(f"{sc:8s} first audio {ttfa:.2f} s | {speed:.2f}x real time | over {audio_s:.0f} s of audio: "
                  f"gaps as they arrive {g0} ({s0:.1f} s), with rebuffer {g1} ({s1:.1f} s)", flush=True)
        finally:
            stop.set()
            for p in procs:
                p.join(2)
            if burner:
                burner.kill()
    c.stop()


if __name__ == "__main__":
    main()
