"""Bench: two Qwen tuning questions for issue #2. Runs in out\\bench\\fastqwen.

1. Warm-up: is the first request after loading slower, and does one dummy
   generation at load time fix it?
2. Pace: Qwen has no speed parameter. Do pace words in the instruction change
   the length of the speech, reliably?

    out\\bench\\fastqwen\\Scripts\\python spikes\\bench\\qwen_tuning.py
"""
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np  # noqa: E402
import torch  # noqa: E402
from faster_qwen3_tts import FasterQwen3TTS  # noqa: E402

from pointread.styles import instruction  # noqa: E402

TEXT = "The old keeper climbed the stairs every evening and counted the ships that came home."


def run(model, text, instruct):
    t0 = time.perf_counter()
    first, chunks = None, []
    for audio, sr, _ in model.generate_custom_voice_streaming(text=text, speaker="Serena", language="English",
                                                              instruct=instruct or None, chunk_size=8):
        first = first if first is not None else time.perf_counter() - t0
        chunks.append(np.asarray(audio).reshape(-1))
    return first, sum(len(c) for c in chunks) / 24000, time.perf_counter() - t0


def load():
    m = FasterQwen3TTS.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice")
    m.warmup()
    return m


print("== 1. first request after loading")
for label, dummy in (("without a dummy generation", False), ("with a dummy generation at load", True)):
    m = load()
    if dummy:
        run(m, "Ready.", instruction("dreamy"))
    firsts = [run(m, TEXT, instruction("dreamy"))[0] for _ in range(4)]
    print(f"  {label:34s} first audio: " + ", ".join(f"{f:.2f}s" for f in firsts), flush=True)
    m = None
    torch.cuda.empty_cache()

print("== 2. pace words in the instruction (5 runs each, Serena, neutral style)")
m = load()
run(m, "Ready.", "")
base = None
for label, words in (("no pace words", ""), ("slowly", "Speak slowly."), ("very slowly", "Speak very slowly."),
                     ("quickly", "Speak quickly."), ("very quickly", "Speak very quickly.")):
    durs = [run(m, TEXT, words)[1] for _ in range(5)]
    med = statistics.median(durs)
    base = base or med
    print(f"  {label:14s} median {med:5.2f}s ({med / base:4.2f}x)  spread {min(durs):.2f}-{max(durs):.2f}s", flush=True)
