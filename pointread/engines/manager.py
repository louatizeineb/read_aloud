"""Which engine runs, what each request contains, and when an engine is unloaded.

Policy (issue #1):
- one engine process at a time: on an 8 GB GPU, Qwen and anything else together
  cause audible gaps (measured), so switching stops the previous engine;
- an engine idle for longer than its setting is stopped (the only way to give all
  of its RAM and GPU memory back); the next reading starts it again;
- if Qwen isn't installed or fails to start, fall back to Kokoro.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from . import registry
from .client import FAILED, READY, STARTING, STOPPED, EngineClient

log = logging.getLogger(__name__)


class EngineManager:
    def __init__(self, settings, on_event: Callable[[str, dict], None], log_dir: Path):
        self.settings = settings
        self.on_event = on_event
        self.log_dir = Path(log_dir)
        self.client: EngineClient | None = None

    # -- state ---------------------------------------------------------------------
    @property
    def name(self) -> str | None:
        return self.client.name if self.client else None

    @property
    def state(self) -> str:
        return self.client.state if self.client else STOPPED

    @property
    def ready(self) -> bool:
        return self.state == READY

    @property
    def usable(self) -> bool:
        """Ready, loading, or unloaded-but-restartable: reading may go ahead (it waits)."""
        return self.client is not None and self.state in (READY, STARTING, STOPPED)

    # -- lifecycle -------------------------------------------------------------------
    def start(self, name: str | None = None) -> str:
        """Start `name` (default: the setting), stopping any other engine. Returns the engine started."""
        name = name or self.settings.engine
        if not registry.available(name, self.settings.qwen_python):
            log.warning("%s engine is not installed; using kokoro", name)
            self.on_event("fallback", {"wanted": name, "message": f"{name} is not installed"})
            name = "kokoro"
        if self.client and self.client.name == name:
            if self.client.state in (STOPPED, FAILED):
                self.client.start()
            return name
        self.stop()
        self.client = EngineClient(name, registry.python_for(name, self.settings.qwen_python),
                                   on_event=lambda ev, msg, n=name: self._event(n, ev, msg),
                                   log_path=self.log_dir / f"engine-{name}.log")
        self.client.start()
        return name

    def stop(self) -> None:
        if self.client:
            self.client.stop()

    def _event(self, name: str, ev: str, msg: dict) -> None:
        if self.client is None or self.client.name != name:
            return                              # an engine we already switched away from
        self.on_event(ev, {**msg, "engine": name})

    def idle_limit_s(self) -> float:
        minutes = self.settings.qwen_idle_minutes if self.name == "qwen" else self.settings.kokoro_idle_minutes
        return float(minutes) * 60

    def check_idle(self) -> bool:
        """Stop the engine if it has been idle too long. True if it was stopped."""
        limit = self.idle_limit_s()
        if self.client and self.client.state == READY and limit > 0 and self.client.idle_seconds() > limit:
            log.info("%s engine idle for %.0f s: stopping it to free memory", self.name, limit)
            self.client.stop()
            self.on_event("unloaded", {"engine": self.name})
            return True
        return False

    # -- requests ---------------------------------------------------------------------
    def request(self, text: str, lang: str, voice: str | None = None) -> dict:
        from ..styles import instruction, pace_words
        st = self.settings
        if self.name == "qwen":
            v = voice or st.qwen_voice
            if not voice and v.startswith("qwen:") and st.style_speakers.get(st.style):
                v = st.style_speakers[st.style]          # a speaker chosen for this style
            req = {"text": text, "lang": lang, "voice": v, "style": st.style}
            if not v.startswith("my:"):         # built-in speakers follow written instructions
                # always the strongest wording: Qwen's milder wordings aren't reliably milder (issue #3)
                parts = (instruction(st.style, 1.0, st.custom_style), pace_words(st.speed))
                req["instruct"] = " ".join(p for p in parts if p)
            return req
        v = voice or (st.voice_en if lang == "en" else st.voice_fr)
        return {"text": text, "lang": lang, "voice": v, "speed": st.speed, "style": st.style,
                "intensity": st.style_intensity, "blend": dict(st.custom_blend)}

    def stream(self, req: dict, cancelled: Callable[[], bool] = lambda: False):
        if self.client is None:
            self.start()
        return self.client.stream(req, cancelled=cancelled)

    def synth(self, req: dict):
        if self.client is None:
            self.start()
        return self.client.synth(req)
