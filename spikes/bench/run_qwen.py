"""Bench: Qwen3-TTS (CustomVoice styles, VoiceDesign, Base cloning). Runs in out\\bench\\qwen.

    out\\bench\\qwen\\Scripts\\python spikes\\bench\\run_qwen.py [customvoice] [voicedesign] [base]
"""
import gc
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import soundfile as sf  # noqa: E402
import torch  # noqa: E402
from qwen_tts import Qwen3TTSModel  # noqa: E402

from cases import INSTRUCT, LANG_NAMES, REF_TEXT, REFS, STYLES, TEXTS, VOICE_DESIGNS  # noqa: E402
from common import Recorder, gpu_peak_gb, timed  # noqa: E402

which = sys.argv[1:] or ["customvoice", "voicedesign", "base"]
rec = Recorder("qwen")
loads = {}


def load(name):
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    m, s = timed(lambda: Qwen3TTSModel.from_pretrained(f"Qwen/{name}", device_map="cuda:0",
                                                       dtype=torch.bfloat16, attn_implementation="sdpa"))
    loads[name] = round(s, 1)
    print(f"loaded {name} in {s:.1f}s", flush=True)
    return m


def unload(name):
    """Free the model: the caller must drop its own reference first (m = None)."""
    loads[name + " (GPU GB)"] = gpu_peak_gb()
    gc.collect()
    torch.cuda.empty_cache()


if "customvoice" in which:
    name = "Qwen3-TTS-12Hz-1.7B-CustomVoice"
    m = load(name)
    m.generate_custom_voice(text="Warm up.", language="English", speaker="Ryan")
    for speaker in ("Ryan", "Serena"):
        for tid in ("en_story", "fr_story"):
            lang, text = TEXTS[tid]
            for style in STYLES:
                (wavs, sr), s = timed(lambda: m.generate_custom_voice(
                    text=text, language=LANG_NAMES[lang], speaker=speaker, instruct=INSTRUCT[style] or None))
                rec.save(f"{tid}__cv-{speaker}__{style}", wavs[0], sr, s, model="Qwen3 CustomVoice 1.7B",
                         voice=speaker, style=style, text_id=tid, how="built-in voice + written style")
    # Styled reference clips: what a user reading "dreamily" etc. would give a cloner.
    REFS.mkdir(parents=True, exist_ok=True)
    for style in ("dreamy", "serious"):
        wavs, sr = m.generate_custom_voice(text=REF_TEXT, language="English", speaker="Serena",
                                           instruct=INSTRUCT[style])
        sf.write(REFS / f"ref_{style}.wav", wavs[0], sr)
    m = None   # drop the model before loading the next one (8 GB card)
    unload(name)

if "voicedesign" in which:
    name = "Qwen3-TTS-12Hz-1.7B-VoiceDesign"
    m = load(name)
    for vid, desc in VOICE_DESIGNS.items():
        for tid in ("en_story", "fr_story"):
            lang, text = TEXTS[tid]
            for style in ("neutral", "dreamy", "engaging"):
                instruct = (desc + " " + INSTRUCT[style]).strip()
                (wavs, sr), s = timed(lambda: m.generate_voice_design(text=text, language=LANG_NAMES[lang],
                                                                      instruct=instruct))
                rec.save(f"{tid}__vd-{vid}__{style}", wavs[0], sr, s, model="Qwen3 VoiceDesign 1.7B",
                         voice=vid, style=style, text_id=tid, how="voice described in words + style")
    m = None   # drop the model before loading the next one (8 GB card)
    unload(name)

if "base" in which:
    name = "Qwen3-TTS-12Hz-1.7B-Base"
    m = load(name)
    refs = {"neutral": REFS / "ref_neutral.wav", "dreamy": REFS / "ref_dreamy.wav",
            "serious": REFS / "ref_serious.wav"}
    for ref_style, ref in refs.items():
        if not ref.exists():
            print("missing reference", ref)
            continue
        prompt = m.create_voice_clone_prompt(ref_audio=str(ref), ref_text=REF_TEXT)
        tids = list(TEXTS) if ref_style == "neutral" else ["en_story", "fr_story"]
        for tid in tids:
            lang, text = TEXTS[tid]
            (wavs, sr), s = timed(lambda: m.generate_voice_clone(text=text, language=LANG_NAMES[lang],
                                                                 voice_clone_prompt=prompt))
            how = "cloned from a 10 s reference"
            if ref_style != "neutral":
                how += f", the reference read in a {ref_style} style"
            rec.save(f"{tid}__clone-ref-{ref_style}__{ref_style}", wavs[0], sr, s,
                     model="Qwen3 Base 1.7B (clone)", voice=f"clone of {ref.stem}", style=ref_style,
                     text_id=tid, how=how)
    m = None   # drop the model before loading the next one (8 GB card)
    unload(name)

rec.write(loads=loads)
