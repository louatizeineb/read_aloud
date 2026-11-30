"""Spike: time to first sound = synthesis time of the first sentence.

The app warms up English at startup ("Ready."), then on Ctrl release captures
the text (8-80 ms, see docs/compat.md) and synthesizes sentence 1 before any audio
plays. This measures that synthesis for short/medium/long first sentences, and
the one-time cost of the first French sentence.

    .venv\\Scripts\\python spikes\\latency_probe.py
"""
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pointread.tts import Synth  # noqa: E402

CASES = [
    ("en short (6 words)", "en", "The keeper counted ships every evening."),
    ("en medium (25 words)", "en", "The marmalade lighthouse stood at the edge of the harbour, and its keeper "
     "counted ships every evening, writing their names in a small blue notebook he kept."),
    ("en long (55 words)", "en", "In the years after the war, when the harbour was rebuilt and the old wooden "
     "piers were replaced with concrete, the marmalade lighthouse remained exactly as it had always been, "
     "a little crooked and a little faded, and the keeper, who refused every offer to retire, kept counting "
     "the ships and writing their names in his blue notebook every evening."),
    ("fr medium (17 words)", "fr", "Le lendemain, elle est partie très tôt pour éviter la pluie, "
     "et personne ne l'a vue partir."),
]


def timed(s: Synth, text: str, lang: str) -> tuple[float, float]:
    t = time.perf_counter()
    audio, _ = s.synth(text, lang)
    return time.perf_counter() - t, len(audio) / 24_000


def main():
    s = Synth()
    print(f"device: {s.device}")
    timed(s, "Ready.", "en")  # same warm-up as the app
    fr_cold, _ = timed(s, CASES[3][2], "fr")
    print(f"first French sentence ever (pipeline load): {fr_cold * 1000:.0f} ms")
    for name, lang, text in CASES:
        runs = [timed(s, text, lang) for _ in range(5)]
        ms = statistics.median(r[0] for r in runs) * 1000
        print(f"{name:22s} {ms:6.0f} ms for {runs[0][1]:.1f}s of audio")


if __name__ == "__main__":
    main()
