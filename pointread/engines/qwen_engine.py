"""Qwen3-TTS as an engine process, through faster-qwen3-tts (CUDA graphs, streaming).

Runs in its own environment (scripts/setup_qwen.ps1): torch 2.11.0+cu128,
transformers 5.15.1 (5.24 breaks Qwen's audio tokenizer), faster-qwen3-tts.

Voices:
    "qwen:<Speaker>"  built-in speaker, 1.7B CustomVoice: follows style instructions
    "my:<name>"       a recording from the My voice page, 0.6B Base: clones it; a clip
                      recorded in the requested style is used when there is one
Only one model is kept in GPU memory; switching voice kind swaps it.
Measured on an RTX 4060 Laptop: 1.7B CustomVoice 1.2x real time, 0.6 s to first audio.
"""
from __future__ import annotations

import gc
import json
import logging
import os
from pathlib import Path

import numpy as np

from .base import Engine

log = logging.getLogger(__name__)

MODELS = {
    "custom": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
    "clone": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
}
LANGS = {"en": "English", "fr": "French"}
SPEAKERS = ["Ryan", "Aiden", "Serena", "Vivian", "Uncle_Fu", "Dylan", "Eric", "Ono_Anna", "Sohee"]
CHUNK = 8          # codec frames per chunk (~0.67 s): first audio ~0.5 s
NEEDS_GB = 4.8     # measured peak with the 1.7B model: 4.5 GB, plus headroom
# Every file a model needs: only when all are on disk is it safe to load offline.
MODEL_FILES = ["config.json", "generation_config.json", "merges.txt", "model.safetensors",
               "preprocessor_config.json", "tokenizer_config.json", "vocab.json",
               "speech_tokenizer/config.json", "speech_tokenizer/configuration.json",
               "speech_tokenizer/model.safetensors", "speech_tokenizer/preprocessor_config.json"]


def voices_dir() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / "PointRead" / "voices"


class QwenEngine(Engine):
    name = "qwen"
    sample_rate = 24_000

    def __init__(self, progress):
        super().__init__(progress)
        from .base import offline_if_cached
        if offline_if_cached({repo: MODEL_FILES for repo in MODELS.values()}):
            log.info("models are on disk: loading without asking huggingface.co")
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("Qwen3-TTS needs an NVIDIA GPU with CUDA (torch.cuda is not available)")
        # With too little free GPU memory, Windows silently spills into system RAM and
        # Qwen slows down 10-50x (measured: 40 s to first audio with two engines loaded).
        # Better to refuse clearly: the app then falls back to Kokoro and says why.
        free, total = torch.cuda.mem_get_info()
        if free < NEEDS_GB * 1e9:
            raise RuntimeError(f"not enough free GPU memory: {free / 1e9:.1f} GB free of {total / 1e9:.1f} GB, "
                               f"Qwen3-TTS needs about {NEEDS_GB} GB. Close other GPU apps (or another "
                               "PointRead) and try again")
        self.torch = torch
        self.kind = None
        self.model = None
        self._prompts: dict[tuple, object] = {}
        self._load("custom")                     # styles are the common case

    def _load(self, kind: str) -> None:
        if self.kind == kind:
            return
        from faster_qwen3_tts import FasterQwen3TTS
        if self.model is not None:              # one model at a time on an 8 GB GPU
            self.model = None
            self._prompts.clear()
            gc.collect()
            self.torch.cuda.empty_cache()
        self.progress(f"Loading Qwen3-TTS ({kind})…")
        self.model = FasterQwen3TTS.from_pretrained(MODELS[kind])
        self.model.warmup()
        if kind == "custom":
            # One real generation now, so the first sentence you hear doesn't pay for the
            # remaining one-time setup: first audio 0.83 s -> 0.44 s (spikes/bench/qwen_tuning.py).
            for _ in self.model.generate_custom_voice_streaming(text="Ready.", speaker="Serena",
                                                                language="English", chunk_size=CHUNK):
                pass
        self.kind = kind
        log.info("loaded %s", MODELS[kind])

    def info(self):
        return {"device": "cuda", "voices": [f"qwen:{s}" for s in SPEAKERS], "styles": True, "clone": True,
                "word_timings": False, "streaming": True, "models": MODELS}

    def _clip(self, name: str, style: str) -> tuple[str, str]:
        d = voices_dir() / name
        meta = json.loads((d / "voice.json").read_text(encoding="utf-8"))
        clips = meta.get("clips", {})
        clip = clips.get(style) or clips.get("neutral") or next(iter(clips.values()))
        return str(d / clip["file"]), clip["text"]

    def stream(self, req):
        voice = req.get("voice") or "qwen:Serena"
        lang = LANGS.get(req.get("lang", "en"), "English")
        text = req["text"]
        instruct = req.get("instruct") or None
        if voice.startswith("my:"):
            self._load("clone")
            ref, ref_text = self._clip(voice[3:], req.get("style", "neutral"))
            gen = self.model.generate_voice_clone_streaming(text=text, language=lang, ref_audio=ref,
                                                            ref_text=ref_text, chunk_size=CHUNK)
        else:
            self._load("custom")
            speaker = voice.split(":", 1)[-1] if voice.startswith("qwen:") else "Serena"
            gen = self.model.generate_custom_voice_streaming(text=text, speaker=speaker, language=lang,
                                                             instruct=instruct, chunk_size=CHUNK)
        for audio, sr, _timing in gen:
            a = np.asarray(audio, dtype=np.float32).reshape(-1)
            if sr != self.sample_rate:          # not expected (Qwen outputs 24 kHz); keep it safe
                idx = np.linspace(0, len(a) - 1, int(len(a) * self.sample_rate / sr))
                a = np.interp(idx, np.arange(len(a)), a).astype(np.float32)
            yield a, []

    def idle(self):
        self.torch.cuda.empty_cache()
