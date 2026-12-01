"""User settings, stored at %APPDATA%\\PointRead\\settings.json.

Unknown keys are ignored and bad values fall back to defaults, so a hand-edited
or older file never stops the app from starting. Saves are atomic (write to a
temp file, then replace).
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

log = logging.getLogger(__name__)

HOTKEYS = ("ctrl", "right_ctrl", "alt")
STYLES = ("neutral", "dreamy", "sexy", "serious", "engaging")
ENGINES = ("kokoro", "qwen")
SPEEDS = (0.8, 0.9, 1.0, 1.1, 1.25, 1.5)
CUSTOM = "custom"  # voice name meaning "the blend in custom_blend"

DEFAULT_COLORS = {
    "hover": "#5A96FF2D",     # RRGGBBAA
    "sentence": "#FFCD3C46",
    "word": "#FF96006E",
}


def settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "PointRead" / "settings.json"


@dataclass
class Settings:
    voice_en: str = "af_heart"
    voice_fr: str = "ff_siwis"
    speed: float = 1.0
    hotkey: str = "ctrl"
    colors: dict = field(default_factory=lambda: dict(DEFAULT_COLORS))
    # Kokoro can average voices: weight * a + (1 - weight) * b
    custom_blend: dict = field(default_factory=lambda: {"a": "af_heart", "b": "af_bella", "weight": 0.5})
    ocr_fallback: bool = True
    engine: str = "kokoro"
    style: str = "neutral"
    style_intensity: float = 0.5        # 0 = barely, 1 = strongly
    custom_style: str = ""              # free text, e.g. "like a bedtime story" (engines with instructions)
    show_window_at_start: bool = True
    qwen_voice: str = "qwen:Serena"     # "qwen:<speaker>" or "my:<recording>"
    qwen_python: str = ""               # interpreter of the Qwen environment ("" = find it)
    qwen_idle_minutes: float = 30       # stop the Qwen engine after this long idle (0 = never); a reload takes ~16 s
    kokoro_idle_minutes: float = 0      # same for Kokoro (0 = keep it loaded: instant reading)
    style_speakers: dict = field(default_factory=dict)   # style -> "qwen:<speaker>" (Qwen built-in voices)
    version: int = 2                    # settings format; older files are migrated in load()

    # -- persistence ----------------------------------------------------------
    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or settings_path()
        s = cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return s
        except Exception as e:
            log.warning("settings file unreadable (%s); using defaults", e)
            try:
                path.replace(path.with_suffix(".broken.json"))  # keep it for the user to inspect
            except OSError:
                pass
            return s
        if not isinstance(data, dict):
            return s
        known = {f.name for f in fields(cls)}
        if data.get("version", 1) < 2 and data.get("qwen_idle_minutes") == 10:
            data["qwen_idle_minutes"] = 30      # the old default: a ~16 s reload every 10 idle minutes was too often
        data["version"] = cls.version
        for k, v in data.items():
            if k in known:
                setattr(s, k, v)
        s._validate()
        return s

    def save(self, path: Path | None = None) -> None:
        path = path or settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(tmp, path)

    # -- validation -------------------------------------------------------------
    def _validate(self) -> None:
        d = Settings()
        if not isinstance(self.voice_en, str) or not re.fullmatch(r"[a-z]{2}_\w+|custom|my:.{1,40}", self.voice_en):
            self.voice_en = d.voice_en
        if not isinstance(self.voice_fr, str) or not re.fullmatch(r"[a-z]{2}_\w+", self.voice_fr):
            self.voice_fr = d.voice_fr
        try:
            self.speed = min(2.0, max(0.5, float(self.speed)))
        except (TypeError, ValueError):
            self.speed = d.speed
        if self.hotkey not in HOTKEYS:
            self.hotkey = d.hotkey
        colors = dict(DEFAULT_COLORS)
        if isinstance(self.colors, dict):
            for k, v in self.colors.items():
                if k in colors and isinstance(v, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", v):
                    colors[k] = v
        self.colors = colors
        b = self.custom_blend if isinstance(self.custom_blend, dict) else {}
        blend = dict(d.custom_blend)
        for k in ("a", "b"):
            if isinstance(b.get(k), str) and re.fullmatch(r"[a-z]{2}_\w+", b[k]):
                blend[k] = b[k]
        try:
            blend["weight"] = min(1.0, max(0.0, float(b.get("weight", 0.5))))
        except (TypeError, ValueError):
            pass
        self.custom_blend = blend
        self.ocr_fallback = bool(self.ocr_fallback)
        if self.engine not in ENGINES:
            self.engine = d.engine
        if self.style not in STYLES:
            self.style = d.style
        try:
            self.style_intensity = min(1.0, max(0.0, float(self.style_intensity)))
        except (TypeError, ValueError):
            self.style_intensity = d.style_intensity
        self.custom_style = str(self.custom_style or "")[:300]
        self.show_window_at_start = bool(self.show_window_at_start)
        if not isinstance(self.qwen_voice, str) or not re.fullmatch(r"(qwen|my):.{1,40}", self.qwen_voice):
            self.qwen_voice = d.qwen_voice
        self.qwen_python = str(self.qwen_python or "")
        ss = self.style_speakers if isinstance(self.style_speakers, dict) else {}
        self.style_speakers = {k: v for k, v in ss.items()
                               if k in STYLES and isinstance(v, str) and re.fullmatch(r"qwen:\w{1,30}", v)}
        for k in ("qwen_idle_minutes", "kokoro_idle_minutes"):
            try:
                setattr(self, k, min(240.0, max(0.0, float(getattr(self, k)))))
            except (TypeError, ValueError):
                setattr(self, k, getattr(d, k))


def rgba(hex_color: str) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    a = int(h[6:8], 16) if len(h) == 8 else 255
    return r, g, b, a
