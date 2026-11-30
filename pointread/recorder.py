"""Record the user's own voice for cloning, and check the recording is usable.

Recordings are kept on this PC only: %APPDATA%\\PointRead\\voices\\<name>\\<style>.wav,
plus voice.json with the text that was read (cloning models use it).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SR = 24_000
MIN_S, MAX_S, GOOD_S = 6.0, 40.0, 10.0

# What the user reads aloud. Varied sounds, a question and a pause, about 15 seconds.
READ_TEXT = {
    "en": ("Hello, this is my voice. I'm reading this short paragraph so the app can learn how I sound: "
           "the rhythm of my sentences, the colour of my voice, and the way I pause. "
           "Did you know that a lighthouse keeper once counted every ship that came home?"),
    "fr": ("Bonjour, ceci est ma voix. Je lis ce court paragraphe pour que l'application apprenne comment "
           "je parle : le rythme de mes phrases, la couleur de ma voix et ma façon de faire des pauses. "
           "Saviez-vous qu'un gardien de phare comptait chaque bateau qui rentrait au port ?"),
}

# Read in the style itself: cloning carries the way a reference is read over to the clone.
STYLE_HINTS = {
    "neutral": "Read normally, at your usual pace.",
    "dreamy": "Read softly and slowly, as if lost in a pleasant daydream.",
    "sexy": "Read in a low, warm, intimate voice, slowly, close to the microphone.",
    "serious": "Read calmly and seriously, steady and measured, like a news anchor.",
    "engaging": "Read like a lively storyteller: expressive, with energy and a smile.",
}


def voices_dir() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / "PointRead" / "voices"


# --- quality checks ---------------------------------------------------------------

@dataclass
class Quality:
    seconds: float
    peak: float              # 0..1
    rms_db: float            # loudness of the speech
    noise_db: float          # loudness of the quietest parts (room noise)
    clipped: float           # share of samples at full scale
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def check(audio: np.ndarray, sr: int = SR) -> Quality:
    """Is this recording good enough to clone from? Pure function, easy to test."""
    a = np.asarray(audio, dtype=np.float32).reshape(-1)
    seconds = len(a) / sr if sr else 0.0
    if not len(a):
        return Quality(0, 0, -120, -120, 0, ["Nothing was recorded."])
    peak = float(np.max(np.abs(a)))
    frames = a[: len(a) // 480 * 480].reshape(-1, 480) if len(a) >= 480 else a.reshape(1, -1)
    frame_db = 20 * np.log10(np.sqrt(np.mean(frames ** 2, axis=1)) + 1e-9)
    loud = frame_db[frame_db > np.percentile(frame_db, 50)]
    rms_db = float(np.mean(loud)) if len(loud) else -120.0
    noise_db = float(np.percentile(frame_db, 10))
    clipped = float(np.mean(np.abs(a) > 0.99))
    q = Quality(seconds, peak, rms_db, noise_db, clipped)
    if seconds < MIN_S:
        q.problems.append(f"Too short ({seconds:.0f} s): read the whole text, at least {MIN_S:.0f} seconds.")
    elif seconds > MAX_S:
        q.problems.append(f"Too long ({seconds:.0f} s): keep it under {MAX_S:.0f} seconds.")
    if peak < 0.05 or rms_db < -40:
        q.problems.append("Too quiet: move closer to the microphone or raise its volume in Windows.")
    if clipped > 0.001:
        q.problems.append("Too loud: the sound is distorted. Move back a little or lower the microphone volume.")
    if rms_db - noise_db < 15:
        q.problems.append("Too much background noise: find a quieter room or turn off fans and music.")
    return q


def trim_silence(audio: np.ndarray, sr: int = SR, threshold_db: float = -45, pad_s: float = 0.25) -> np.ndarray:
    """Cut silence at both ends (keeps a short pad), so the clone doesn't learn long pauses."""
    a = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not len(a):
        return a
    hop = max(1, sr // 100)
    n = len(a) // hop
    if n == 0:
        return a
    db = 20 * np.log10(np.sqrt(np.mean(a[: n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)
    voiced = np.flatnonzero(db > threshold_db)
    if not len(voiced):
        return a
    pad = int(pad_s * sr)
    start = max(0, voiced[0] * hop - pad)
    end = min(len(a), (voiced[-1] + 1) * hop + pad)
    return a[start:end]


# --- microphone ------------------------------------------------------------------

class MicRecorder:
    """Records mono audio from the default microphone. level() gives a live 0..1 meter."""

    def __init__(self, sr: int = SR):
        self.sr = sr
        self._chunks: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._stream = None
        self._level = 0.0
        self.started_at = 0.0

    @property
    def recording(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        import sounddevice as sd
        with self._lock:
            self._chunks = []
        self._stream = sd.InputStream(samplerate=self.sr, channels=1, dtype="float32", callback=self._cb)
        self._stream.start()
        self.started_at = time.monotonic()

    def _cb(self, indata, _frames, _time, _status):
        chunk = indata[:, 0].copy()
        with self._lock:
            self._chunks.append(chunk)
        self._level = float(min(1.0, np.sqrt(np.mean(chunk ** 2)) * 6))

    def level(self) -> float:
        return self._level

    def elapsed(self) -> float:
        return time.monotonic() - self.started_at if self.recording else 0.0

    def stop(self) -> np.ndarray:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        self._level = 0.0
        with self._lock:
            return np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)


# --- saved voices ----------------------------------------------------------------

def safe_name(name: str) -> str:
    name = re.sub(r"[^\w\- ]+", "", name).strip()
    return name[:40] or "My voice"


def save_clip(name: str, style: str, audio: np.ndarray, lang: str, sr: int = SR) -> Path:
    import soundfile as sf
    d = voices_dir() / safe_name(name)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{style}.wav"
    sf.write(path, trim_silence(audio, sr), sr)
    meta_path = d / "voice.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {
        "name": safe_name(name), "created": time.strftime("%Y-%m-%d"), "clips": {}}
    meta["clips"][style] = {"file": path.name, "text": READ_TEXT[lang], "lang": lang,
                            "recorded": time.strftime("%Y-%m-%d %H:%M")}
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def list_voices() -> list[dict]:
    out = []
    root = voices_dir()
    if not root.exists():
        return out
    for meta_path in sorted(root.glob("*/voice.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        meta["dir"] = str(meta_path.parent)
        out.append(meta)
    return out


def delete_voice(name: str) -> None:
    d = voices_dir() / safe_name(name)
    if d.is_dir() and d.parent == voices_dir():
        shutil.rmtree(d)
