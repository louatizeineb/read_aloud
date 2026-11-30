"""Bench: Kokoro (the current voice). Also makes the reference clip the cloners copy.

    .venv\\Scripts\\python spikes\\bench\\run_kokoro.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import soundfile as sf  # noqa: E402

from cases import REF_TEXT, REFS, TEXTS  # noqa: E402
from common import Recorder, gpu_peak_gb, timed  # noqa: E402
from pointread.tts import Synth  # noqa: E402

rec = Recorder("kokoro")
synth, load_s = timed(lambda: Synth())
synth.synth("Warm up.", "en")
REFS.mkdir(parents=True, exist_ok=True)
# Stand-in for "your voice": a synthetic Kokoro voice, so no real person is cloned in tests.
ref, _ = synth.synth(REF_TEXT, "en")
sf.write(REFS / "ref_neutral.wav", ref, 24_000)
print(f"reference clip: {len(ref) / 24000:.1f}s")
for tid, (lang, text) in TEXTS.items():
    voice = "af_heart" if lang == "en" else "ff_siwis"
    synth.voices[lang] = voice
    (audio, _), s = timed(lambda: synth.synth(text, lang))
    rec.save(f"{tid}__{voice}__neutral", audio, 24_000, s, model="Kokoro-82M", voice=voice, style="neutral",
             text_id=tid, how="built-in voice")
rec.write(load_s=round(load_s, 1), gpu_peak_gb=gpu_peak_gb())
