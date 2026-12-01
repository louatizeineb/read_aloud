"""Kokoro-82M as an engine process (runs in the app's own environment)."""
from __future__ import annotations

import logging

from .base import Engine

log = logging.getLogger(__name__)


class KokoroEngine(Engine):
    name = "kokoro"

    def __init__(self, progress):
        super().__init__(progress)
        # Not forced offline: Kokoro fetches extra voices on demand when you pick them.
        from .. import tts
        voices = ["af_heart", "ff_siwis", "af_bella"]
        missing = tts.missing_files(voices)
        if missing:  # first run: ~330 MB
            progress("first-run")
            tts.download(missing, on_progress=progress)
        self.tts = tts
        self.synth = tts.Synth()
        self.synth.synth("Ready.", "en")       # warm up English
        try:
            self.synth.synth("Prêt.", "fr")    # and French (~0.6 s otherwise on the first French sentence)
        except Exception:
            log.warning("French warm-up failed", exc_info=True)

    def info(self):
        return {"device": self.synth.device, "voices": self.tts.EN_VOICES + self.tts.FR_VOICES + ["custom"],
                "styles": False, "clone": False, "word_timings": True, "streaming": False}

    def stream(self, req):
        s, lang = self.synth, req.get("lang", "en")
        voice = req.get("voice")
        if voice:
            s.voices[lang] = voice
        s.speed = float(req.get("speed", 1.0))
        s.style = req.get("style", "neutral")             # Kokoro: style only changes pace
        s.style_intensity = float(req.get("intensity", 0.5))
        if req.get("blend"):
            s.blend = dict(req["blend"])
        audio, words = s.synth(req["text"], lang)
        yield audio, [(w.text, w.start, w.end) for w in words]

    def idle(self):
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()      # give cached GPU memory back between readings
        except Exception:
            pass
