"""PointRead: hold Ctrl and point at text, release to hear it.

Threads:
  main (Qt)     overlay, tray, timers, all state
  uia worker    every UI Automation call (COM objects stay on that thread)
  synth         Kokoro synthesis, a few sentences ahead of playback
  audio         sounddevice callback (player.py)
  hotkey        pynput hooks -> Qt signals
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")  # Qt px == physical px == UIA px
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # Windows without Developer Mode: harmless

import ctypes
import logging
import queue
import sys
import threading
import time
import winsound
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import capture, startup
from .hotkey import CtrlGestures
from .overlay import Overlay
from .player import Player, chime
from .settings import CUSTOM, Settings, rgba, settings_path
from .text import clean_for_speech, looks_like_code, pause_after, split_sentences

HOTKEY_LABELS = {"ctrl": "Ctrl", "right_ctrl": "Right Ctrl", "alt": "Alt"}
COLOR_PRESETS = {  # sentence + word colours, RRGGBBAA
    "Amber": {"sentence": "#FFCD3C46", "word": "#FF96006E"},
    "Blue": {"sentence": "#5AA0FF40", "word": "#1E6EFF66"},
    "Green": {"sentence": "#7ED95740", "word": "#2EA84466"},
    "Pink": {"sentence": "#FF8CC840", "word": "#F0469666"},
}
INSTANCE_KEY = f"PointRead-{os.environ.get('USERNAME', 'user')}"  # one instance per Windows user
REFRESH_S = 0.25  # how often highlight boxes are re-queried when no word changes
LOG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PointRead" / "logs"
log = logging.getLogger("pointread")


# ---------------------------------------------------------------------------
class UiaWorker:
    """Runs UI Automation jobs on one thread; results come back on the Qt thread.

    A provider that hangs (a frozen app, a busy browser) would block every later
    job, so `check()` (called by a Qt timer) abandons a job that runs past its
    timeout and starts a fresh worker thread. The stuck thread is left behind as a
    daemon; its result, if it ever comes, is dropped. Callbacks of abandoned and
    queued jobs get None, so callers never wait forever.
    """

    HANG_S = 2.0

    def __init__(self, bridge: "Bridge"):
        self._bridge = bridge
        self._gen = 0
        self._lock = threading.Lock()
        self._current = None          # (gen, name, on_done, started, timeout)
        self.restarts = 0
        self._start()

    def _start(self):
        self._gen += 1
        self._q: queue.Queue = queue.Queue()
        threading.Thread(target=self._run, args=(self._gen, self._q), name=f"uia-{self._gen}",
                         daemon=True).start()

    def submit(self, fn, *args, on_done=None, timeout: float | None = None):
        self._q.put((fn, args, on_done, timeout or self.HANG_S))

    def _run(self, gen: int, q: queue.Queue):
        with capture.uia_thread_context():
            while True:
                fn, args, on_done, timeout = q.get()
                name = getattr(fn, "__name__", repr(fn))
                with self._lock:
                    if gen != self._gen:
                        return
                    self._current = (gen, name, on_done, time.monotonic(), timeout)
                try:
                    result = fn(*args)
                except Exception:
                    log.exception("uia job %s failed", name)
                    result = None
                with self._lock:
                    if gen != self._gen:
                        log.warning("abandoned uia job %s finished late; result dropped", name)
                        return
                    self._current = None
                if on_done:
                    self._bridge.call.emit(lambda r=result, f=on_done: f(r))

    def check(self) -> bool:
        """Restart the worker if the current job is stuck. True if it restarted."""
        with self._lock:
            cur = self._current
            if not cur or time.monotonic() - cur[3] < cur[4]:
                return False
            _, name, on_done, started, _ = cur
            log.error("uia job %s hung for %.1fs; starting a new UIA worker", name, time.monotonic() - started)
            old_q, self._current = self._q, None
            self.restarts += 1
            self._start()
        callbacks = [on_done]
        while True:
            try:
                callbacks.append(old_q.get_nowait()[2])
            except queue.Empty:
                break
        for cb in callbacks:
            if cb:
                cb(None)
        return True


class Bridge(QObject):
    call = pyqtSignal(object)            # run a callable on the Qt thread
    hold_start = pyqtSignal()
    hold_end = pyqtSignal()
    hold_cancel = pyqtSignal()
    tap = pyqtSignal()
    double_tap = pyqtSignal()
    media_play_pause = pyqtSignal()
    voice_ready = pyqtSignal(object)
    progress = pyqtSignal(str)           # first-run download status


# ---------------------------------------------------------------------------
class Session:
    def __init__(self, sid: int, target: capture.Target):
        self.sid = sid
        self.target = target
        self.sentences = [x for x in split_sentences(target.text) if not x.skip]  # clutter dropped
        self.current = -1
        self.word_span: tuple[int, int] | None = None
        self.last_refresh = 0.0           # monotonic time of the last box re-query
        self.done_synth = False


class App:
    def __init__(self, qapp: QApplication):
        self.qapp = qapp
        self.settings = Settings.load()
        log.info("settings: %s", self.settings)
        self.bridge = Bridge()
        self.overlay = Overlay()
        self.overlay.set_colors({k: rgba(v) for k, v in self.settings.colors.items()})
        self.uia = UiaWorker(self.bridge)
        self.player = Player()
        self.synth = None                 # set when the voice has loaded
        self._voice_failed = False
        self.quitting = False
        self.session: Session | None = None
        self._sid = 0
        self._hover_busy = False
        self._word_busy = False
        self._holding = False

        b = self.bridge
        b.call.connect(lambda f: f())
        b.hold_start.connect(self.on_hold_start)
        b.hold_end.connect(self.on_hold_end)
        b.hold_cancel.connect(self.on_hold_cancel)
        b.tap.connect(self.on_tap)
        b.double_tap.connect(self.on_double_tap)
        b.voice_ready.connect(self.on_voice_ready)
        b.media_play_pause.connect(self.on_media_play_pause)
        b.progress.connect(self.on_progress)

        self.hover_timer = QTimer(interval=80, timeout=self.update_hover)
        self.tick_timer = QTimer(interval=30, timeout=self.tick)   # runs only while reading
        self.watchdog = QTimer(interval=500, timeout=self._check_uia)
        self.watchdog.start()

        self.gestures = CtrlGestures(
            on_hold_start=b.hold_start.emit, on_hold_end=b.hold_end.emit,
            on_tap=b.tap.emit, on_double_tap=b.double_tap.emit,
            on_hold_cancel=b.hold_cancel.emit, hotkey=self.settings.hotkey,
            on_media_play_pause=b.media_play_pause.emit)
        self.gestures.start()
        self._build_tray()
        from .window import MainWindow
        self.window = MainWindow(self, _icon())
        if self.settings.show_window_at_start or "--show" in sys.argv:
            self.window.show()
        self._listen_for_second_launch()
        qapp.aboutToQuit.connect(self._shutdown)   # also covers Windows logoff
        threading.Thread(target=self._load_voice, daemon=True).start()

    # -- single instance --------------------------------------------------------
    def _listen_for_second_launch(self):
        self._server = QLocalServer()
        QLocalServer.removeServer(INSTANCE_KEY)   # stale socket after a crash
        self._server.newConnection.connect(self._on_second_launch)
        if not self._server.listen(INSTANCE_KEY):
            log.warning("single-instance server failed: %s", self._server.errorString())

    def _on_second_launch(self):
        conn = self._server.nextPendingConnection()
        msg = b""
        if conn:
            if conn.waitForReadyRead(300):
                msg = bytes(conn.readAll())
            conn.disconnectFromServer()
        if msg.strip() == b"quit":       # `python -m pointread --quit`
            log.info("quit requested by another launch")
            self.quit()
            return
        self.open_window()   # starting it again just brings the window up

    # -- robustness ---------------------------------------------------------------
    def _check_uia(self):
        if self.uia.check():
            # callbacks got None; make sure no flag is left waiting for them
            self._hover_busy = self._word_busy = False

    def on_media_play_pause(self):
        if self.session:
            self.on_tap()

    # -- voice loading ------------------------------------------------------
    def _load_voice(self):
        t0 = time.time()
        try:
            from . import tts
            st = self.settings
            voices = {st.voice_en, st.voice_fr, st.custom_blend["a"], st.custom_blend["b"]}
            missing = tts.missing_files(sorted(voices))
            if missing:   # first run: ~330 MB, show progress instead of a silent wait
                log.info("downloading %s", missing)
                self.bridge.progress.emit("first-run")
                tts.download(missing, on_progress=self.bridge.progress.emit)
            s = tts.Synth()
            s.synth("Ready.", "en")          # warm up
            log.info("voice ready on %s in %.1fs", s.device, time.time() - t0)
            self.bridge.voice_ready.emit(s)
            try:  # load the French pipeline now, not on the first French sentence (~0.6 s)
                s.synth("Prêt.", "fr")
            except Exception:
                log.warning("French warm-up failed", exc_info=True)
        except Exception:
            log.exception("voice failed to load")
            self._voice_failed = True
            self.bridge.voice_ready.emit(None)

    def on_voice_ready(self, synth):
        self.synth = synth
        if synth:
            self._apply_voice_settings()
        self._update_status()

    def on_progress(self, text: str):
        if text == "first-run":
            self.tray.showMessage("PointRead: first run",
                                  "Downloading the voice model (about 330 MB, only once). "
                                  "Progress is shown in the tray icon's tooltip.",
                                  QSystemTrayIcon.MessageIcon.Information, 6000)
            return
        self.status_action.setText(text)
        self.tray.setToolTip(f"PointRead: {text}")
        self.window.set_status(text, False)

    def _apply_voice_settings(self):
        st, s = self.settings, self.synth
        s.voices["en"], s.voices["fr"] = st.voice_en, st.voice_fr
        s.speed = st.speed
        s.blend = dict(st.custom_blend)
        s.style, s.style_intensity = st.style, st.style_intensity

    def _update_status(self):
        key = HOTKEY_LABELS[self.settings.hotkey]
        self.status_action.setText(f"Ready: hold {key} and point" if self.synth
                                   else "Loading voice…" if self.synth is None and not self._voice_failed
                                   else "Voice failed: see log")
        self.tray.setToolTip("PointRead" if self.synth else f"PointRead: {self.status_action.text()}")
        if getattr(self, "window", None):
            self.window.set_status(self.status_action.text(), bool(self.synth))

    # -- gestures -------------------------------------------------------------
    def on_hold_start(self):
        if not self.synth:
            winsound.MessageBeep(winsound.MB_OK)
            return
        self._holding = True
        self.hover_timer.start()
        self.update_hover()

    def on_hold_cancel(self):
        self._holding = False
        self.hover_timer.stop()
        self.overlay.clear("hover")

    def on_hold_end(self):
        if not self._holding:
            return
        self._holding = False
        self.hover_timer.stop()
        self.overlay.clear("hover")
        x, y = capture.cursor_pos()
        self.uia.submit(capture.read_from_point, x, y, 30_000, self.settings.ocr_fallback,
                        on_done=self.start_reading, timeout=self._read_timeout())

    def on_tap(self):
        if self.session:
            self.player.set_paused(not self.player.paused)
            log.info("paused" if self.player.paused else "resumed")

    def on_double_tap(self):
        if self.session:
            self.stop(chime_=True)
        elif self.synth:
            x, y = capture.cursor_pos()
            self.uia.submit(capture.read_visible, x, y, 30_000, self.settings.ocr_fallback,
                            on_done=self.start_reading, timeout=self._read_timeout())

    def _read_timeout(self) -> float:
        # OCR (two passes on a big window) can take a second or two; plain UIA can't.
        return 8.0 if self.settings.ocr_fallback else UiaWorker.HANG_S

    def update_hover(self):
        if self._hover_busy:
            return
        self._hover_busy = True
        x, y = capture.cursor_pos()

        def done(rects):
            self._hover_busy = False
            if self._holding:
                self.overlay.set_layer("hover", rects)
        self.uia.submit(capture.paragraph_at, x, y, on_done=done)

    # -- reading --------------------------------------------------------------
    def start_reading(self, target: capture.Target | None):
        self.stop(chime_=False)
        if not target or not target.text.strip():
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
            log.info("nothing readable under the pointer")
            return
        self._sid += 1
        s = self.session = Session(self._sid, target)
        log.info("reading %d sentences (%d chars) from %r", len(s.sentences), len(target.text), target.app)
        threading.Thread(target=self._synth_loop, args=(s,), daemon=True).start()
        self.tick_timer.start()

    def _synth_loop(self, s: Session):
        from .tts import align_words
        sr = self.player.sr
        for i, sent in enumerate(s.sentences):
            while self._sid == s.sid and self._queued_ahead(s, i) > 3:
                time.sleep(0.05)
            if self._sid != s.sid:
                return
            pause = pause_after(s.sentences, i)
            if looks_like_code(sent.text):
                audio, spans = _tick(sr), []
            else:
                t0 = time.time()
                spoken = clean_for_speech(sent.text, sent.lang)
                if sent.prefix:               # "First, …" for list items
                    spoken = f"{sent.prefix} {spoken}"
                audio, words = self.synth.synth(spoken, sent.lang)
                spans = align_words(sent.text, words)
                log.debug("synth %d chars in %.2fs -> %.2fs audio", len(sent.text),
                          time.time() - t0, len(audio) / sr)
            audio = np.concatenate([audio, np.zeros(int(sr * pause), np.float32)])
            if self._sid != s.sid:
                return
            self.player.enqueue(audio, meta=(s.sid, i, spans))
        if self._sid == s.sid:
            self.player.enqueue(chime(sr), meta=(s.sid, "end", []))

    def _queued_ahead(self, s: Session, i: int) -> int:
        return i - max(s.current, 0)

    def stop(self, chime_: bool):
        had = self.session is not None
        self._sid += 1
        self.session = None
        self.player.clear()
        self.overlay.clear("sentence", "word")
        if had and chime_:
            self.player.enqueue(chime(self.player.sr), meta=None)

    def tick(self):
        """Process player events and move the highlight (every 30 ms while reading)."""
        if self.session is None and not self.player.busy:
            self.tick_timer.stop()       # idle: no wake-ups 33 times a second
            self._release_gpu_cache()
            return
        if self.session and not self._target_in_front() and (
                self.overlay.layers["sentence"] or self.overlay.layers["word"]):
            self.overlay.clear("sentence", "word")   # back in front: the next refresh redraws it
        for kind, meta in self.player.poll_events():
            if not meta or not self.session or meta[0] != self.session.sid:
                continue
            s, idx = self.session, meta[1]
            if idx == "end":
                if kind == "start":
                    self.overlay.clear("sentence", "word")
                if kind == "end":
                    self.session = None
                continue
            if kind == "start":
                s.current = idx
                s.word_span = None
                s.last_refresh = 0.0          # re-query boxes right away
                self.overlay.clear("word")
        self._update_word()

    def _update_word(self):
        s = self.session
        pos = self.player.position()
        if not s or not pos or self._word_busy or not pos[0] or pos[0][0] != s.sid:
            return
        _, idx, spans = pos[0]
        if not isinstance(idx, int):
            return  # end chime
        t = pos[1]
        span = next(((a, b) for a, b, ts, te in spans if ts <= t < te + 0.05), None)
        now = time.monotonic()
        # Re-query on every new word, and at least every REFRESH_S so the boxes
        # follow the text when it scrolls (or vanish when it scrolls away).
        if span == s.word_span and now - s.last_refresh < REFRESH_S:
            return
        s.word_span, s.last_refresh = span, now
        sent = s.sentences[idx]
        self._word_busy = True

        def job(target=s.target, a=sent.start, b=sent.end, span=span):
            sentence = target.rects(a, b)
            word = target.rects(a + span[0], a + span[1]) if span else []
            # another tab, or a window covering the text: draw nothing (reading goes on)
            if not target.is_shown(word or sentence):
                return [], []
            return sentence, word

        def done(res, sid=s.sid):
            self._word_busy = False
            if res and self._target_in_front():
                self._set_if(sid, "sentence", res[0])
                self._set_if(sid, "word", res[1])
        self.uia.submit(job, on_done=done)

    def _target_in_front(self) -> bool:
        """Is the window being read the foreground window? Cheap (one user32 call),
        so tick() checks it every 30 ms and hides the highlight at once on Alt+Tab."""
        s = self.session
        if not s or not s.target.hwnd:
            return True
        try:
            u = ctypes.windll.user32
            fg = u.GetForegroundWindow()
            return u.GetAncestor(fg, 2) == u.GetAncestor(s.target.hwnd, 2)   # GA_ROOT
        except Exception:
            return True

    def _set_if(self, sid, kind, rects):
        if self.session and self.session.sid == sid:
            self.overlay.set_layer(kind, rects)

    # -- tray (small: the window holds the settings) -------------------------------
    def _build_tray(self):
        self.tray = QSystemTrayIcon(_icon(), self.qapp)
        self.tray.setToolTip("PointRead")
        m = QMenu()
        self.status_action = QAction("Loading voice…", m, enabled=False)
        m.addAction(self.status_action)
        m.addSeparator()
        open_action = m.addAction("Open PointRead", self.open_window)
        m.setDefaultAction(open_action)
        self.pause_action = m.addAction("Pause / resume reading", self.on_tap)
        m.addAction("Stop reading", lambda: self.stop(chime_=False))
        m.addSeparator()
        m.addAction("Quit", self.quit)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(self._tray_clicked)
        self.tray.show()
        self._menu = m

    def _tray_clicked(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_window()

    def open_window(self):
        self.window.refresh()
        self.window.bring_up()

    def notify(self, title: str, text: str, warning: bool = False):
        icon = QSystemTrayIcon.MessageIcon.Warning if warning else QSystemTrayIcon.MessageIcon.Information
        self.tray.showMessage(title, text, icon, 5000)

    # -- settings API (used by the window) ------------------------------------------
    def set_setting(self, name, value, preview: str | None = None):
        if getattr(self.settings, name) == value and not preview:
            return
        setattr(self.settings, name, value)
        self._save_settings()
        if self.synth:
            self._apply_voice_settings()
        if name in ("engine", "style"):
            self.window.refresh()
        if preview:
            self.preview(preview)

    _set = set_setting   # older name

    def set_blend(self, key, value):
        self.settings.custom_blend[key] = value
        self._save_settings()
        if self.synth:
            self._apply_voice_settings()
        self._preview("en", force_custom=True)

    def set_hotkey(self, hotkey):
        self.settings.hotkey = hotkey
        self._save_settings()
        self.gestures.set_hotkey(hotkey)
        self._update_status()

    def set_colors(self, colors: dict):
        self.settings.colors.update(colors)
        self._save_settings()
        self.overlay.set_colors({k: rgba(v) for k, v in self.settings.colors.items()})

    def _save_settings(self):
        try:
            self.settings.save()
        except OSError:
            log.exception("could not save settings")

    def open_settings(self):
        self._save_settings()
        os.startfile(settings_path())

    def open_logs(self):
        os.startfile(LOG_DIR)

    def preview(self, lang: str):
        self._preview(lang, force_custom=False)

    def read_text(self, text: str):
        """Read text typed in the window (no highlight: it isn't on the page)."""
        if not text.strip():
            return
        if not self.synth:
            winsound.MessageBeep(winsound.MB_OK)
            return
        self.start_reading(capture.Target(text=text, app="PointRead window"))

    def _release_gpu_cache(self):
        """Give back GPU memory PyTorch kept cached during a reading (~100-150 MB)."""
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def play_audio(self, audio):
        """Play a clip (a voice recording) through the reading player."""
        import numpy as np
        self.stop(chime_=False)
        self.player.enqueue(np.asarray(audio, dtype=np.float32).reshape(-1), meta=None)
        self.tick_timer.start()

    def _preview(self, lang: str, force_custom: bool = False):
        """Say a short sample sentence in the chosen voice."""
        if not self.synth:
            winsound.MessageBeep(winsound.MB_OK)
            return
        from .tts import PREVIEW
        self.stop(chime_=False)
        synth, sid = self.synth, self._sid

        def work():
            old = synth.voices.get(lang)
            try:
                if force_custom:
                    synth.voices[lang] = CUSTOM
                audio, _ = synth.synth(PREVIEW[lang], lang)
            except Exception:
                log.exception("voice preview failed")
                return
            finally:
                if force_custom:
                    synth.voices[lang] = old
            if self._sid == sid:      # nothing started reading meanwhile
                self.player.enqueue(audio, meta=None)
                self.bridge.call.emit(self.tick_timer.start)
        threading.Thread(target=work, daemon=True).start()

    def set_start_at_login(self, on: bool):
        try:
            if on:
                path = startup.enable()
                log.info("start at login: on (%s)", path)
            else:
                startup.disable()
                log.info("start at login: off")
        except Exception:
            log.exception("could not change start at login")
            self.notify("PointRead", "Couldn't change the Startup shortcut. See the log.", warning=True)

    def quit(self):
        # Qt 6 asks every window to close before quitting, and the main window
        # refuses (it hides to the tray), which silently cancelled the quit.
        self.quitting = True
        self.qapp.quit()   # _shutdown runs from aboutToQuit

    def _shutdown(self):
        """Stop everything that could outlive the event loop: hooks, audio, timers, tray."""
        if getattr(self, "_down", False):
            return
        self._down = True
        log.info("quitting")
        for step in (lambda: self.stop(chime_=False), self.hover_timer.stop, self.tick_timer.stop,
                     self.watchdog.stop, self.overlay.clear, self.gestures.stop, self.player.close,
                     self.tray.hide, self._server.close):
            try:
                step()
            except Exception:
                log.exception("error while quitting")


def _tick(sr: int) -> np.ndarray:
    """Soft double tick marking skipped code/table content."""
    t = np.arange(int(sr * 0.03)) / sr
    click = 0.08 * np.sin(2 * np.pi * 1500 * t) * np.exp(-t * 150)
    return np.concatenate([click, np.zeros(int(sr * 0.08)), click]).astype(np.float32)


def _icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(255, 190, 40))
    p.setPen(QColor(0, 0, 0, 0))
    p.drawRoundedRect(4, 4, 56, 56, 14, 14)
    p.setBrush(QColor(30, 30, 30))
    for i, h in enumerate((18, 34, 26, 40, 22)):
        p.drawRoundedRect(12 + i * 9, 32 - h // 2, 5, h, 2, 2)
    p.end()
    return QIcon(pm)


def main():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    level = logging.DEBUG if "--debug" in sys.argv else logging.INFO
    logging.basicConfig(
        level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(LOG_DIR / "pointread.log", encoding="utf-8"),
                  logging.StreamHandler()])
    for noisy in ("httpx", "httpx2", "httpcore", "httpcore2", "huggingface_hub", "urllib3", "filelock"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _install_exception_logging()
    qapp = QApplication(sys.argv)
    qapp.setQuitOnLastWindowClosed(False)
    if "--quit" in sys.argv:
        ok = _tell_running_instance(b"quit")
        log.info("asked the running instance to quit" if ok else "--quit: nothing running")
        return 0
    if _tell_running_instance(b"show"):
        log.info("already running; told the running instance to show its window")
        return 0
    app = App(qapp)  # noqa: F841  (keep a reference for the event loop's lifetime)
    log.info("started; logs in %s", LOG_DIR)
    sys.exit(qapp.exec())


def _tell_running_instance(msg: bytes) -> bool:
    """Send `msg` ("show" or "quit") to a PointRead already running for this user.
    False if none is running."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_KEY)
    if not sock.waitForConnected(500):
        return False
    sock.write(msg)
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def _install_exception_logging():
    """Log every unhandled exception. PyQt6 would otherwise abort the whole app on
    an exception raised inside a slot; with a hook installed it just logs it."""
    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        log.critical("unhandled exception", exc_info=(exc_type, exc, tb))

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        log.critical("unhandled exception in thread %s", args.thread.name if args.thread else "?",
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    sys.excepthook = hook
    threading.excepthook = thread_hook


if __name__ == "__main__":
    main()
