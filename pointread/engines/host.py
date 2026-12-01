"""Engine process: `python -m pointread.engines.host <engine>`.

Loads one engine, then serves synth requests from stdin and streams audio back
on stdout. stdout carries only protocol frames: anything libraries print is
redirected to stderr (the app writes that to a log file). The process exits
when stdin closes, so an engine never outlives the app.
"""
from __future__ import annotations

import logging

log = logging.getLogger("pointread.engines.host")
import os
import queue
import sys
import threading
import traceback

ENGINES = {
    "kokoro": ("pointread.engines.kokoro_engine", "KokoroEngine"),
    "qwen": ("pointread.engines.qwen_engine", "QwenEngine"),
    "fake": ("pointread.engines.fake_engine", "FakeEngine"),
}


def load_engine_class(name: str):
    import importlib
    module, cls = ENGINES[name]
    return getattr(importlib.import_module(module), cls)


def serve(name: str, inp, out) -> int:
    from .protocol import FrameWriter, ProtocolError, read_frame

    class _Writer(FrameWriter):
        """If the app has gone away, writing fails: exit quietly instead of tracebacks."""
        def send(self, msg, payload=b""):
            try:
                super().send(msg, payload)
            except (OSError, ValueError):
                sys.stderr.flush()
                os._exit(0)

    w = _Writer(out)
    try:
        engine = load_engine_class(name)(progress=lambda text: w.send({"ev": "progress", "text": str(text)}))
    except Exception as e:  # tell the app why, then exit
        traceback.print_exc()
        w.send({"ev": "fatal", "message": f"{type(e).__name__}: {e}"})
        return 2
    w.send({"ev": "ready", "engine": name, "sr": engine.sample_rate, "info": engine.info(), "pid": os.getpid()})

    jobs: queue.Queue = queue.Queue()
    cancelled: set[int] = set()
    lock = threading.Lock()

    def worker():
        while True:
            req = jobs.get()
            if req is None:
                return
            rid = req.get("id")
            with lock:
                skip = rid in cancelled
            if not skip:
                import time
                t0, first, n, audio_s, how = time.perf_counter(), None, 0, 0.0, "done"
                try:
                    for audio, words in engine.stream(req):
                        with lock:
                            if rid in cancelled:
                                how = "cancelled"
                                break
                        import numpy as np
                        a = np.asarray(audio, dtype=np.float32).reshape(-1)
                        first = first if first is not None else time.perf_counter() - t0
                        n, audio_s = n + 1, audio_s + len(a) / engine.sample_rate
                        w.send({"ev": "chunk", "id": rid, "sr": engine.sample_rate,
                                "words": [[t, round(float(x), 3), round(float(y), 3)] for t, x, y in words]},
                               a.tobytes())
                    w.send({"ev": "done", "id": rid})
                    took = time.perf_counter() - t0
                    log.info("request %s %s: %d chars, first audio after %.2f s, %d chunks, %.1f s of audio "
                             "in %.1f s", rid, how, len(req.get("text", "")), first or -1, n, audio_s, took)
                except Exception as e:
                    traceback.print_exc()
                    w.send({"ev": "error", "id": rid, "message": f"{type(e).__name__}: {e}"})
            with lock:
                cancelled.discard(rid)
            if jobs.empty():
                try:
                    engine.idle()
                except Exception:
                    traceback.print_exc()

    t = threading.Thread(target=worker, name="engine-worker", daemon=True)
    t.start()
    while True:
        try:
            frame = read_frame(inp)
        except ProtocolError:
            traceback.print_exc()
            return 1
        if frame is None:          # the app went away
            return 0
        msg, _ = frame
        op = msg.get("op")
        if op == "synth":
            jobs.put(msg)
        elif op == "cancel":
            with lock:
                cancelled.add(msg.get("id"))
        elif op == "ping":
            w.send({"ev": "pong"})
        elif op == "shutdown":
            return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in ENGINES:
        print(f"usage: python -m pointread.engines.host <{'|'.join(ENGINES)}>", file=sys.stderr)
        return 64
    out = sys.stdout.buffer
    inp = sys.stdin.buffer
    sys.stdout = sys.stderr            # keep stdout clean for frames
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format=f"%(asctime)s [{argv[0]} engine] %(levelname)s %(name)s: %(message)s")
    from .base import raise_priority
    raise_priority()
    code = serve(argv[0], inp, out)
    sys.stderr.flush()
    os._exit(code)                     # don't wait for library threads


if __name__ == "__main__":
    main()
