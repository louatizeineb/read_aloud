"""A model-free engine for tests: beeps instead of speech.

Request options: "chunks" (how many chunks, default 3), "chunk_s" (seconds each,
default 0.2), "delay" (seconds of fake work per chunk). Text "CRASH" kills the
process mid-request; text "FAIL" raises an error for that request only.
"""
from __future__ import annotations

import os
import time

import numpy as np

from .base import Engine


class FakeEngine(Engine):
    name = "fake"

    def __init__(self, progress):
        super().__init__(progress)
        progress("fake engine loading")
        if os.environ.get("POINTREAD_FAKE_FAIL_START"):
            raise RuntimeError("fake engine refused to start")
        if os.environ.get("POINTREAD_FAKE_HANG"):
            time.sleep(120)                   # never answers: the app must kill it

    def info(self):
        return {"device": "cpu", "voices": ["beep"], "styles": False, "clone": False, "word_timings": True}

    def stream(self, req):
        text = req.get("text", "")
        if text == "FAIL":
            raise ValueError("fake failure")
        n, chunk_s, delay = int(req.get("chunks", 3)), float(req.get("chunk_s", 0.2)), float(req.get("delay", 0))
        words = text.split()
        per = (n * chunk_s) / max(1, len(words))
        for k in range(n):
            if text == "CRASH" and k == 1:
                os._exit(3)
            time.sleep(delay)
            t = np.arange(int(self.sample_rate * chunk_s)) / self.sample_rate
            audio = (0.1 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
            lo, hi = k * chunk_s, (k + 1) * chunk_s
            ws = [(w, i * per, (i + 1) * per) for i, w in enumerate(words) if lo <= i * per < hi]
            yield audio, ws
