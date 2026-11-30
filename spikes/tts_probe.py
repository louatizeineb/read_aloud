"""Spike: voice quality, speed and word timings.

    .venv\\Scripts\\python spikes\\tts_probe.py            # speak + save wavs
    .venv\\Scripts\\python spikes\\tts_probe.py --no-play

Prints the real-time factor (RTF: synthesis time / audio length; below 1 is
faster than real time) and the word timings used for highlighting.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from pointread.text import clean_for_speech, split_sentences  # noqa: E402
from pointread.tts import Synth, align_words  # noqa: E402

SAMPLE = (
    "Dr. Smith arrived at 9:30, two hours late. \"Where were you?\" asked Maria [12]. "
    "He smiled, said nothing, and sat down.\n"
    "Le lendemain, elle est partie très tôt pour éviter la pluie. "
    "The report is at https://www.example.com/reports/2026, e.g. section 3."
)

OUT = Path(__file__).resolve().parents[1] / "out"


def main():
    OUT.mkdir(exist_ok=True)
    t0 = time.time()
    synth = Synth()
    print(f"model loaded on {synth.device} in {time.time() - t0:.1f}s")
    synth.synth("Warm up.", "en")

    all_audio = []
    for i, s in enumerate(split_sentences(SAMPLE)):
        clean = clean_for_speech(s.text, s.lang)
        t0 = time.time()
        audio, words = synth.synth(clean, s.lang)
        dt = time.time() - t0
        dur = len(audio) / 24_000
        print(f"\n[{s.lang}] {s.text!r}\n  spoken: {clean!r}\n"
              f"  {dur:.2f}s audio in {dt:.2f}s  RTF={dt / max(dur, 1e-6):.2f}  words={len(words)}")
        spans = align_words(s.text, words)
        print("  " + "  ".join(f"{s.text[a:b]}@{ts:.2f}" for a, b, ts, _ in spans[:12]))
        all_audio += [audio, np.zeros(4800, np.float32)]

    full = np.concatenate(all_audio)
    sf.write(OUT / "tts_probe.wav", full, 24_000)
    print(f"\nwrote {OUT / 'tts_probe.wav'}")
    if "--no-play" not in sys.argv:
        import sounddevice as sd
        sd.play(full, 24_000)
        sd.wait()


if __name__ == "__main__":
    main()
