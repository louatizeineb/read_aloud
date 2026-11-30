"""Spike: the reading-quality torture test (Day 4).

Runs tests/torture.txt through the same pipeline the app uses (split, clutter,
headings, list prefixes, language, normalize) and prints what will be spoken.
Then renders it all to out/torture.wav, with the app's pauses, for listening
end to end.

    .venv\\Scripts\\python spikes\\torture_render.py            # print + render
    .venv\\Scripts\\python spikes\\torture_render.py --no-audio
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from pointread.text import clean_for_speech, pause_after, split_sentences  # noqa: E402

SR = 24_000


def spoken_lines(raw: str):
    sents = split_sentences(raw)
    kept = [s for s in sents if not s.skip]
    for s in sents:
        if s.skip:
            yield s, None, 0.0
    for i, s in enumerate(kept):
        text = clean_for_speech(s.text, s.lang)
        if s.prefix:
            text = f"{s.prefix} {text}"
        yield s, text, pause_after(kept, i)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    raw = (ROOT / "tests" / "torture.txt").read_text(encoding="utf-8")
    lines = list(spoken_lines(raw))
    print("SKIPPED:", " | ".join(s.text for s, t, _ in lines if t is None))
    print()
    for s, text, pause in lines:
        if text is not None:
            print(f"[{s.lang} {s.kind:7s} {pause:.2f}s] {text}")
    if "--no-audio" in sys.argv:
        return
    from pointread.tts import Synth
    synth = Synth()
    chunks = []
    for s, text, pause in lines:
        if text is None:
            continue
        audio, _ = synth.synth(text, s.lang)
        chunks += [audio, np.zeros(int(SR * pause), np.float32)]
    import soundfile as sf
    out = ROOT / "out" / "torture.wav"
    out.parent.mkdir(exist_ok=True)
    audio = np.concatenate(chunks)
    sf.write(out, audio, SR)
    print(f"\nwrote {out} ({len(audio) / SR / 60:.1f} min)")


if __name__ == "__main__":
    main()
