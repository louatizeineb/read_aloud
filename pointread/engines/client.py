"""App side: start an engine process, stream audio from it, cancel, stop.

No Qt here; events go to a plain callback (the app forwards them to its UI
thread). Thread-safe: the app's synthesis thread streams while the UI thread may
cancel or stop.
"""
from __future__ import annotations

import itertools
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

from .protocol import FrameWriter, ProtocolError, read_frame
from .registry import ROOT

log = logging.getLogger(__name__)

STARTING, READY, STOPPED, FAILED = "starting", "ready", "stopped", "failed"


class EngineError(Exception):
    pass


class EngineDied(EngineError):
    pass


class EngineClient:
    def __init__(self, name: str, python: Path, on_event: Callable[[str, dict], None] | None = None,
                 log_path: Path | None = None, extra_env: dict | None = None):
        self.name = name
        self.python = Path(python)
        self.on_event = on_event or (lambda ev, msg: None)
        self.log_path = log_path
        self.extra_env = extra_env or {}
        self.state = STOPPED
        self.info: dict = {}
        self.sr = 24_000
        self.error = ""
        self.last_used = time.monotonic()
        self._proc: subprocess.Popen | None = None
        self._w: FrameWriter | None = None
        self._ids = itertools.count(1)
        self._streams: dict[int, queue.Queue] = {}
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._stopping = False

    # -- lifecycle ---------------------------------------------------------------
    def start(self) -> None:
        with self._lock:
            if self.state in (STARTING, READY):
                return
            self.state, self.error, self._stopping = STARTING, "", False
            self._ready.clear()
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        env.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        env["PYTHONIOENCODING"] = "utf-8"
        env.update(self.extra_env)
        err = open(self.log_path, "ab") if self.log_path else subprocess.DEVNULL
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        log.info("starting %s engine: %s", self.name, self.python)
        self._proc = subprocess.Popen([str(self.python), "-m", "pointread.engines.host", self.name],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                      cwd=str(ROOT), env=env, creationflags=flags)
        if err is not subprocess.DEVNULL:
            err.close()
        self._w = FrameWriter(self._proc.stdin)
        threading.Thread(target=self._reader, args=(self._proc,), name=f"{self.name}-engine-reader",
                         daemon=True).start()

    def wait_ready(self, timeout: float) -> bool:
        self._ready.wait(timeout)
        return self.state == READY

    def stop(self, timeout: float = 3.0) -> None:
        """Ask the engine to exit (frees all its memory); kill it if it doesn't."""
        proc = self._proc
        self._stopping = True
        if proc is None:
            self.state = STOPPED
            return
        try:
            self._w.send({"op": "shutdown"})
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout)
        except subprocess.TimeoutExpired:
            log.warning("%s engine didn't exit: killing it", self.name)
            _kill_tree(proc)
        self._proc = None
        self.state = STOPPED
        self._fail_all(EngineDied(f"{self.name} engine stopped"))

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    # -- requests ----------------------------------------------------------------
    def stream(self, req: dict, ready_timeout: float = 180.0,
               cancelled: Callable[[], bool] = lambda: False) -> Iterator[tuple[np.ndarray, list]]:
        """Yield (audio at self.sr, words) chunks for one request. Starts the engine if needed.
        Stops early (and tells the engine) when `cancelled()` becomes true."""
        if self.state in (STOPPED, FAILED):
            self.start()
        if not self.wait_ready(ready_timeout):
            raise EngineError(self.error or f"{self.name} engine did not become ready")
        rid = next(self._ids)
        q: queue.Queue = queue.Queue()
        with self._lock:
            self._streams[rid] = q
        self.last_used = time.monotonic()
        try:
            self._w.send({**req, "op": "synth", "id": rid})
            while True:
                try:
                    item = q.get(timeout=0.1)
                except queue.Empty:
                    if cancelled():
                        self.cancel(rid)
                        return
                    continue
                if item is None:
                    return
                if isinstance(item, Exception):
                    raise item
                self.last_used = time.monotonic()
                yield item
                if cancelled():
                    self.cancel(rid)
                    return
        finally:
            with self._lock:
                self._streams.pop(rid, None)
            self.last_used = time.monotonic()

    def synth(self, req: dict, **kw) -> tuple[np.ndarray, list]:
        """Whole result at once (previews). Word times are already relative to the request start."""
        chunks, words = [], []
        for audio, ws in self.stream(req, **kw):
            words += list(ws)
            chunks.append(audio)
        return (np.concatenate(chunks) if chunks else np.zeros(0, np.float32)), words

    def cancel(self, rid: int) -> None:
        try:
            self._w.send({"op": "cancel", "id": rid})
        except Exception:
            pass

    def idle_seconds(self) -> float:
        with self._lock:
            busy = bool(self._streams)
        return 0.0 if busy else time.monotonic() - self.last_used

    # -- reader thread --------------------------------------------------------------
    def _reader(self, proc: subprocess.Popen) -> None:
        try:
            while True:
                frame = read_frame(proc.stdout)
                if frame is None:
                    break
                msg, payload = frame
                ev = msg.get("ev")
                if ev == "ready":
                    self.info, self.sr = msg.get("info", {}), int(msg.get("sr", 24_000))
                    self.state = READY
                    self._ready.set()
                    self.on_event("ready", msg)
                elif ev == "chunk":
                    q = self._streams.get(msg.get("id"))
                    if q is not None:
                        audio = np.frombuffer(payload, dtype=np.float32).copy()
                        sr = int(msg.get("sr", self.sr))
                        if sr != 24_000:
                            audio = _resample(audio, sr, 24_000)
                        q.put((audio, [tuple(w) for w in msg.get("words", [])]))
                elif ev == "done":
                    q = self._streams.get(msg.get("id"))
                    if q is not None:
                        q.put(None)
                elif ev == "error":
                    q = self._streams.get(msg.get("id"))
                    if q is not None:
                        q.put(EngineError(msg.get("message", "engine error")))
                elif ev == "fatal":
                    self.error = msg.get("message", "engine failed to start")
                    self.on_event("fatal", msg)
                elif ev in ("progress", "pong"):
                    self.on_event(ev, msg)
        except (ProtocolError, OSError, ValueError) as e:
            log.warning("%s engine stream broke: %s", self.name, e)
        try:
            code = proc.wait(5)          # stdout closed: the process is exiting
        except subprocess.TimeoutExpired:
            code = None
        if self._proc is proc or self._proc is None:
            expected = self._stopping
            self.state = STOPPED if expected else FAILED
            if not expected and not self.error:
                self.error = f"{self.name} engine exited (code {code})"
            self._ready.set()            # wake anyone waiting for "ready"
            self._fail_all(EngineDied(self.error or f"{self.name} engine stopped"))
            self.on_event("stopped" if expected else "died", {"code": code, "message": self.error})

    def _fail_all(self, exc: Exception) -> None:
        with self._lock:
            streams = list(self._streams.values())
        for q in streams:
            q.put(exc)


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the engine and its children. A venv's python.exe is a launcher that starts
    the real interpreter as a child: killing only the launcher would orphan the engine
    (and its GPU memory)."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        proc.kill()
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        pass


def process_tree_rss_mb(pid: int | None) -> float:
    """RAM of a process and its children (the venv launcher + the real interpreter)."""
    try:
        import psutil
        p = psutil.Process(pid)
        return sum(x.memory_info().rss for x in [p, *p.children(recursive=True)]) / 2**20
    except Exception:
        return 0.0


def _resample(a: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    if sr_from == sr_to or not len(a):
        return a
    idx = np.linspace(0, len(a) - 1, int(len(a) * sr_to / sr_from))
    return np.interp(idx, np.arange(len(a)), a).astype(np.float32)
