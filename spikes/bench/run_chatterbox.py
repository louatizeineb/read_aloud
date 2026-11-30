"""Bench: Chatterbox Multilingual (cloning + exaggeration knobs). Runs in out\\bench\\chatterbox.

    out\\bench\\chatterbox\\Scripts\\python spikes\\bench\\run_chatterbox.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import torch  # noqa: E402
from chatterbox.mtl_tts import ChatterboxMultilingualTTS  # noqa: E402

from cases import CHATTERBOX_KNOBS, REFS, STYLES, TEXTS  # noqa: E402
from common import Recorder, gpu_peak_gb, timed  # noqa: E402

rec = Recorder("chatterbox")
torch.cuda.reset_peak_memory_stats()
model, load_s = timed(lambda: ChatterboxMultilingualTTS.from_pretrained(device="cuda"))
sr = model.sr
neutral = str(REFS / "ref_neutral.wav")
model.generate("Warm up.", language_id="en", audio_prompt_path=neutral)
for tid, (lang, text) in TEXTS.items():
    styles = STYLES if tid != "en_news" else ["neutral", "serious"]
    for style in styles:
        ex, cfg = CHATTERBOX_KNOBS[style]
        wav, s = timed(lambda: model.generate(text, language_id=lang, audio_prompt_path=neutral,
                                              exaggeration=ex, cfg_weight=cfg))
        rec.save(f"{tid}__clone-ref-neutral__{style}", wav.cpu().numpy(), sr, s, model="Chatterbox Multilingual",
                 voice="clone of ref_neutral", style=style, text_id=tid,
                 how=f"cloned; exaggeration {ex}, cfg {cfg}")
for ref_style in ("dreamy", "serious"):   # style by example: a reference read in that style
    ref = REFS / f"ref_{ref_style}.wav"
    if not ref.exists():
        continue
    for tid in ("en_story", "fr_story"):
        lang, text = TEXTS[tid]
        wav, s = timed(lambda: model.generate(text, language_id=lang, audio_prompt_path=str(ref)))
        rec.save(f"{tid}__clone-ref-{ref_style}__{ref_style}", wav.cpu().numpy(), sr, s,
                 model="Chatterbox Multilingual", voice=f"clone of {ref.stem}", style=ref_style, text_id=tid,
                 how=f"cloned from a reference read in a {ref_style} style")
rec.write(load_s=round(load_s, 1), gpu_peak_gb=gpu_peak_gb())
