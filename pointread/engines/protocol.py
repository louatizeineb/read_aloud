"""Framed messages between the app and an engine process.

A frame is: 8-byte header `<II` (JSON length, payload length), the JSON object
(UTF-8), then the binary payload (raw float32 PCM for audio chunks, else empty).

App -> engine
    {"op": "synth", "id": 7, "text": "...", "lang": "en", "voice": "af_heart", ...}
    {"op": "cancel", "id": 7}
    {"op": "ping"}            -> {"ev": "pong"}
    {"op": "shutdown"}
Engine -> app
    {"ev": "ready", "engine": "kokoro", "sr": 24000, "info": {...}}
    {"ev": "progress", "text": "Downloading ... 42%"}
    {"ev": "chunk", "id": 7, "sr": 24000, "words": [[text, start_s, end_s], ...]}  + float32 PCM
    {"ev": "done", "id": 7}
    {"ev": "error", "id": 7, "message": "..."}
    {"ev": "fatal", "message": "..."}       (engine could not start; it exits next)
"""
from __future__ import annotations

import json
import struct
import threading

_HEAD = struct.Struct("<II")
MAX_JSON = 1 << 20          # 1 MB of JSON is far more than any message needs
MAX_PAYLOAD = 1 << 28       # 256 MB


class ProtocolError(Exception):
    pass


def _read_exact(stream, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None if not buf else bytes(buf)
        buf += chunk
    return bytes(buf)


def read_frame(stream) -> tuple[dict, bytes] | None:
    """Next (message, payload), or None at end of stream."""
    head = _read_exact(stream, _HEAD.size)
    if head is None:
        return None
    if len(head) < _HEAD.size:
        raise ProtocolError("truncated frame header")
    jlen, plen = _HEAD.unpack(head)
    if jlen > MAX_JSON or plen > MAX_PAYLOAD:
        raise ProtocolError(f"frame too large ({jlen}, {plen})")
    body = _read_exact(stream, jlen + plen)
    if body is None or len(body) < jlen + plen:
        raise ProtocolError("truncated frame body")
    try:
        msg = json.loads(body[:jlen].decode("utf-8"))
    except ValueError as e:
        raise ProtocolError(f"bad JSON: {e}") from e
    return msg, body[jlen:]


class FrameWriter:
    """Thread-safe frame writer (several threads may send)."""

    def __init__(self, stream):
        self._stream = stream
        self._lock = threading.Lock()

    def send(self, msg: dict, payload: bytes = b"") -> None:
        data = json.dumps(msg, ensure_ascii=False).encode("utf-8")
        with self._lock:
            self._stream.write(_HEAD.pack(len(data), len(payload)))
            self._stream.write(data)
            if payload:
                self._stream.write(payload)
            self._stream.flush()
