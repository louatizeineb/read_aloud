"""Bench for issue #3: do pace words still work on top of a style instruction?

English pace words stop working after a Chinese style instruction (0.97x / 0.92x).
This compares English vs Chinese pace words, with and without a style, on Serena
(English text), 4 takes each, by speech duration.

    out\\bench\\fastqwen\\Scripts\\python spikes\\bench\\pace_chinese.py
"""
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import librosa  # noqa: E402
import numpy as np  # noqa: E402
from faster_qwen3_tts import FasterQwen3TTS  # noqa: E402

from pointread.styles import instruction  # noqa: E402
from style_matrix import SR, TEXTS  # noqa: E402

TAKES = 4
m = FasterQwen3TTS.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice")
m.warmup()


def dur(ins):
    out = []
    for _ in range(TAKES):
        a = np.concatenate([np.asarray(x).reshape(-1) for x, sr, _ in m.generate_custom_voice_streaming(
            text=TEXTS["en"][1], speaker="Serena", language="English", instruct=ins or None, chunk_size=8)])
        out.append(len(librosa.effects.trim(a, top_db=35)[0]) / SR)
    return statistics.median(out)


for style in ("neutral", "dreamy", "serious"):
    base_ins = instruction(style, 0.8) if style != "neutral" else ""
    base = dur(base_ins)
    print(f"{style}: {base:.2f} s without pace words", flush=True)
    for label, words in (("EN slow", "Speak slowly."), ("ZH slow", "语速放慢。"), ("ZH very slow", "语速非常慢。"),
                         ("EN fast", "Speak quickly."), ("ZH fast", "语速加快。"), ("ZH very fast", "语速非常快。")):
        d = dur(" ".join(x for x in (base_ins, words) if x))
        print(f"   {label:13s} {d / base:4.2f}x", flush=True)
