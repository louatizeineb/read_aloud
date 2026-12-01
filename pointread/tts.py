"""Kokoro-82M wrapper: text -> (audio, word timings), English + French.

The model weights (~330 MB) are fetched from Hugging Face (hexgrad/Kokoro-82M)
on first use and cached. One model is shared by every language pipeline.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)

REPO = "hexgrad/Kokoro-82M"
LANG_CODES = {"en": "a", "fr": "f"}         # Kokoro: a=American English, f=French
DEFAULT_VOICES = {"en": "af_heart", "fr": "ff_siwis"}
EN_VOICES = ["af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "af_nova",
             "am_michael", "am_fenrir", "am_puck", "bf_emma", "bf_isabella", "bm_george", "bm_fable"]
FR_VOICES = ["ff_siwis"]
CUSTOM = "custom"
KOKORO_STYLE_PACE = {"neutral": 1.0, "dreamy": 0.85, "sexy": 0.88, "serious": 0.95, "engaging": 1.07}
PREVIEW = {"en": "Hello! This is how I sound when I read to you.",
           "fr": "Bonjour ! Voici ma voix quand je vous fais la lecture."}


@dataclass
class Word:
    text: str
    start: float  # seconds
    end: float


class Synth:
    def __init__(self, device: str | None = None):
        import torch
        from kokoro import KModel

        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        log.info("loading Kokoro on %s", self.device)
        self.model = KModel(repo_id=REPO).to(self.device).eval()
        self._pipelines: dict[str, object] = {}
        self._lock = threading.Lock()
        self.voices = dict(DEFAULT_VOICES)
        self.speed = 1.0
        self.blend = {"a": "af_heart", "b": "af_bella", "weight": 0.5}
        self.style = "neutral"
        self.style_intensity = 0.5
        self._blend_cache: tuple | None = None

    def _pipeline(self, lang: str):
        from kokoro import KPipeline
        lang = lang if lang in LANG_CODES else "en"
        if lang not in self._pipelines:
            self._pipelines[lang] = KPipeline(lang_code=LANG_CODES[lang], repo_id=REPO, model=self.model)
        return self._pipelines[lang]

    def effective_speed(self) -> float:
        """Kokoro has no tone control, so a style only changes its pace (dreamy and
        sexy slower, engaging faster). Intensity 0.5 = the base factor, 1 = twice the change."""
        base = KOKORO_STYLE_PACE.get(self.style, 1.0)
        factor = 1 + (base - 1) * (2 * self.style_intensity)
        return max(0.5, min(2.0, self.speed * factor))

    def _blend_voice(self, pipe):
        """weight * a + (1 - weight) * b, as a voice tensor Kokoro accepts directly."""
        key = (self.blend["a"], self.blend["b"], round(float(self.blend["weight"]), 3))
        if self._blend_cache is None or self._blend_cache[0] != key:
            a, b, w = key
            va, vb = pipe.load_single_voice(a), pipe.load_single_voice(b)
            self._blend_cache = (key, (w * va + (1 - w) * vb).float().cpu())
        return self._blend_cache[1]

    def synth(self, text: str, lang: str = "en") -> tuple[np.ndarray, list[Word]]:
        """Synthesize one sentence (or a few). Thread-safe."""
        with self._lock:
            pipe = self._pipeline(lang)
            voice = self.voices.get(lang, DEFAULT_VOICES["en"])
            if voice == CUSTOM:
                voice = self._blend_voice(pipe)
            chunks, words, offset = [], [], 0.0
            for r in pipe(text, voice=voice, speed=self.effective_speed(), split_pattern=None):
                if r.audio is None:
                    continue
                audio = r.audio.detach().cpu().numpy().astype(np.float32)
                for t in (r.tokens or []):
                    if getattr(t, "start_ts", None) is not None and re.search(r"\w", t.text):
                        words.append(Word(t.text, offset + t.start_ts, offset + (t.end_ts or t.start_ts)))
                chunks.append(audio)
                offset += len(audio) / 24_000
            audio = np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
            if not words and len(audio):
                words = estimate_words(text, audio)  # French: Kokoro gives no timings
            return audio, words


def _speech_bounds(audio: np.ndarray, sr: int = 24_000, thresh: float = 0.02) -> tuple[float, float]:
    """Start and end (seconds) of the audible part, ignoring silence padding."""
    loud = np.flatnonzero(np.abs(audio) > thresh * (np.abs(audio).max() or 1))
    if not len(loud):
        return 0.0, len(audio) / sr
    return loud[0] / sr, (loud[-1] + 1) / sr


def estimate_words(text: str, audio: np.ndarray, sr: int = 24_000) -> list[Word]:
    """Spread the audible duration across words by character count. A first pass:
    punctuation adds a short pause, so a comma counts as a few extra characters."""
    toks = list(re.finditer(r"[\w'’-]+[^\w\s]*", text))
    if not toks:
        return []
    start, end = _speech_bounds(audio, sr)
    weights = []
    for m in toks:
        w = m.group()
        core = re.match(r"[\w'’-]+", w).group()
        weights.append(len(core) + 1 + (4 if re.search(r"[,;:]$", w) else 6 if re.search(r"[.!?…]$", w) else 0))
    per = (end - start) / sum(weights)
    out, t = [], start
    for m, wt in zip(toks, weights):
        core = re.match(r"[\w'’-]+", m.group()).group()
        dur = wt * per
        speak = (len(core) + 1) * per
        out.append(Word(core, t, t + min(speak, dur)))
        t += dur
    return out


def align_words(raw: str, words: list[Word]) -> list[tuple[int, int, float, float]]:
    """Map spoken words back to character spans of the raw sentence.

    Returns (char_start, char_end, t_start, t_end). Words the cleaner rewrote
    (e.g. "Dr." -> "Doctor") simply don't match and are skipped.
    """
    out, cur, low = [], 0, raw.lower()
    for w in words:
        needle = w.text.lower()
        i = low.find(needle, cur, cur + len(needle) + 40)
        if i >= 0:
            out.append((i, i + len(needle), w.start, w.end))
            cur = i + len(needle)
    return out


# --- first-run download -----------------------------------------------------------

MODEL_FILES = ("config.json", "kokoro-v1_0.pth")


def needed_files(voices=()) -> list[str]:
    return list(MODEL_FILES) + [f"voices/{v}.pt" for v in voices if v and v != CUSTOM]


def missing_files(voices=()) -> list[str]:
    """Model/voice files not in the Hugging Face cache yet."""
    from huggingface_hub import try_to_load_from_cache
    out = []
    for f in needed_files(voices):
        hit = try_to_load_from_cache(REPO, f)
        if not isinstance(hit, str):
            out.append(f)
    return out


def download(files, on_progress=None) -> None:
    """Download files from the Kokoro repo, reporting "label 42%" style progress.
    on_progress(text) is called at most once per percent."""
    from huggingface_hub import hf_hub_download
    from tqdm import tqdm

    report = on_progress or (lambda _t: None)

    class _Progress(tqdm):
        def __init__(self, *a, **kw):
            kw["disable"] = False
            kw["file"] = _NullFile()
            super().__init__(*a, **kw)
            self._last = -1

        def update(self, n=1):
            r = super().update(n)
            if self.total:
                pct = int(100 * self.n / self.total)
                if pct != self._last:
                    self._last = pct
                    report(f"Downloading the voice model: {pct}% of {self.total / 1e6:.0f} MB")
            return r

    for i, f in enumerate(files):
        report(f"Downloading the voice model ({i + 1}/{len(files)})…")
        hf_hub_download(REPO, f, tqdm_class=_Progress)
    report("Voice model downloaded")


class _NullFile:
    def write(self, *_):
        pass

    def flush(self):
        pass


# --- estimated word timings (engines without timestamps, e.g. Qwen3-TTS) ----------------

DEFAULT_RATE_CPS = 15.0    # characters per second of a typical English reading voice
LEAD_S = 0.12              # silence a voice usually leaves before the first word


def estimated_spans(text: str, rate_cps: float, lead_s: float = LEAD_S) -> list[tuple[int, int, float, float]]:
    """(char_start, char_end, t_start, t_end) for every word of `text`, assuming the voice
    reads `rate_cps` characters per second after `lead_s` of silence. The app learns the
    rate from the sentences already read (per voice and style)."""
    rate = max(4.0, float(rate_cps))
    return [(m.start(), m.end(), lead_s + m.start() / rate, lead_s + m.end() / rate)
            for m in re.finditer(r"\w[\w'’-]*", text)]


def spans_in_chunk(spans, offset_s: float, dur_s: float):
    """The spans that start inside a chunk, with times relative to the chunk start."""
    return [(a, b, ts - offset_s, te - offset_s) for a, b, ts, te in spans if offset_s <= ts < offset_s + dur_s]


def refine_spans(chunks, raw_text: str, spoken_text: str, audio: np.ndarray, sr: int = 24_000) -> list:
    """Once a sentence's audio is complete, re-estimate its word timings from the real
    audio (length, speech bounds, pauses at punctuation) and write them into each
    chunk's span list in place, so audio already queued picks them up.
    Measured against Kokoro's true timings: word-start error median 0.18 s (90th pct
    0.54 s), against 0.33 s (1.34 s) for the speaking-rate guess.

    chunks: [(span_list, offset_s, dur_s)] as queued for playback."""
    spans = align_words(raw_text, estimate_words(spoken_text, audio, sr))
    for lst, offset, dur in chunks:
        lst[:] = spans_in_chunk(spans, offset, dur)
    return spans
