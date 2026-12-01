"""Gapless audio player with pause/resume and position reporting.

Clips (one per sentence) are queued as they are synthesized. The audio callback
runs on a realtime thread, so it only copies samples and records events; the
app polls `poll_events()` / `position()` from its own thread.
"""
from __future__ import annotations

import collections
import threading
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 24_000


@dataclass
class Clip:
    audio: np.ndarray            # float32 mono
    meta: Any = None             # e.g. sentence index + word timings
    pos: int = field(default=0)  # samples played


class Player:
    def __init__(self, samplerate: int = SAMPLE_RATE):
        self.sr = samplerate
        self._lock = threading.Lock()
        self._queue: collections.deque[Clip] = collections.deque()
        self._current: Clip | None = None
        self._events: collections.deque[tuple[str, Any]] = collections.deque()
        self.paused = False
        # Gap counting: while a reading is in progress (expect_more), every audio callback
        # that runs out of samples is a gap you can hear.
        self.expect_more = False
        self.gaps = 0
        self.gap_s = 0.0
        self._in_gap = False
        # After a gap, wait for this much audio before playing again: when the engine is only
        # just faster than real time (a busy or throttled GPU), playing each chunk the moment it
        # arrives turns one pause into a stutter of many short ones.
        self.rebuffer_s = 0.8
        self._stream = sd.OutputStream(
            samplerate=samplerate, channels=1, dtype="float32",
            blocksize=512, callback=self._callback, latency="low",
        )
        self._stream.start()

    # -- control ----------------------------------------------------------
    def enqueue(self, audio: np.ndarray, meta: Any = None) -> None:
        with self._lock:
            self._queue.append(Clip(np.asarray(audio, dtype=np.float32).reshape(-1), meta))

    def clear(self) -> None:
        with self._lock:
            self._queue.clear()
            self._current = None
            self._events.clear()
            self.paused = False

    def reset_gaps(self) -> None:
        self.gaps, self.gap_s, self._in_gap = 0, 0.0, False

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._current is not None or bool(self._queue)

    def position(self) -> tuple[Any, float] | None:
        """(meta of the playing clip, seconds into it) or None."""
        with self._lock:
            c = self._current
            return (c.meta, c.pos / self.sr) if c else None

    def poll_events(self) -> list[tuple[str, Any]]:
        out = []
        while self._events:
            out.append(self._events.popleft())
        return out

    def close(self) -> None:
        self._stream.stop()
        self._stream.close()

    # -- realtime callback -----------------------------------------------
    def _callback(self, outdata, frames, _time, _status):
        outdata.fill(0)
        if self.paused:
            return
        written = 0
        with self._lock:
            while written < frames:
                if self._current is None:
                    if self._in_gap and self.expect_more and                             sum(len(c.audio) - c.pos for c in self._queue) < self.rebuffer_s * self.sr:
                        self.gap_s += (frames - written) / self.sr    # still refilling after a gap
                        break
                    if not self._queue:
                        if self.expect_more:          # starved mid-reading: a gap
                            if not self._in_gap:
                                self.gaps += 1
                                self._in_gap = True
                            self.gap_s += (frames - written) / self.sr
                        break
                    self._current = self._queue.popleft()
                    self._events.append(("start", self._current.meta))
                self._in_gap = False
                c = self._current
                n = min(frames - written, len(c.audio) - c.pos)
                outdata[written:written + n, 0] = c.audio[c.pos:c.pos + n]
                c.pos += n
                written += n
                if c.pos >= len(c.audio):
                    self._events.append(("end", c.meta))
                    self._current = None


def chime(sr: int = SAMPLE_RATE) -> np.ndarray:
    """Soft two-note chime played when reading ends."""
    def note(freq, dur, vol):
        t = np.arange(int(sr * dur)) / sr
        env = np.exp(-t * 6) * np.minimum(1, t * 200)
        return vol * env * (np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(4 * np.pi * freq * t))
    a, b = note(880, 0.35, 0.12), note(1318.5, 0.6, 0.10)
    out = np.zeros(int(sr * 0.12) + len(b))
    out[:len(a)] += a
    out[int(sr * 0.12):] += b
    return out.astype(np.float32)
