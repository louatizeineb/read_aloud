"""The real App builds and shuts down (engine, audio and keyboard hooks stubbed)."""
import os

import pytest

os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")
QtWidgets = pytest.importorskip("PyQt6.QtWidgets")


class DummyPlayer:
    sr = 24_000
    paused = False
    busy = False
    expect_more = False
    gaps = 0
    gap_s = 0.0

    def reset_gaps(self):
        self.gaps, self.gap_s = 0, 0.0

    def __init__(self, *a, **k):
        self.clips = []

    def enqueue(self, audio, meta=None):
        self.clips.append((audio, meta))

    def clear(self):
        self.clips.clear()

    def poll_events(self):
        return []

    def position(self):
        return None

    def set_paused(self, p):
        self.paused = p

    def close(self):
        pass


def test_app_constructs_and_shuts_down(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from pointread import app as A
    from pointread.engines import manager

    started = []
    monkeypatch.setattr(manager.EngineManager, "start", lambda self, name=None: started.append(name) or "kokoro")
    monkeypatch.setattr(manager.EngineManager, "stop", lambda self: None)
    monkeypatch.setattr(A, "Player", DummyPlayer)
    monkeypatch.setattr(A.CtrlGestures, "start", lambda self: None)
    monkeypatch.setattr(A.CtrlGestures, "stop", lambda self: None)
    qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    a = A.App(qapp)
    try:
        assert started == [None]                 # the configured engine is started at launch
        assert a.window is not None and a.engines.state == "stopped"
        a._update_status()                       # every engine state renders a status line
        assert a.status_action.text()
        a.set_setting("style", "dreamy")         # settings flow through without an engine
        assert a.settings.style == "dreamy"
    finally:
        a.window.hide()
        a._shutdown()


def _app(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from pointread import app as A
    from pointread.engines import manager
    monkeypatch.setattr(manager.EngineManager, "start", lambda self, name=None: "kokoro")
    monkeypatch.setattr(manager.EngineManager, "stop", lambda self: None)
    monkeypatch.setattr(A, "Player", DummyPlayer)
    monkeypatch.setattr(A.CtrlGestures, "start", lambda self: None)
    monkeypatch.setattr(A.CtrlGestures, "stop", lambda self: None)
    qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    return A, A.App(qapp)


def test_one_failing_sentence_does_not_stop_the_reading(tmp_path, monkeypatch):
    import numpy as np
    from pointread import capture
    A, a = _app(tmp_path, monkeypatch)
    try:
        spoken = []

        def stream(req, cancelled=lambda: False):
            spoken.append(req["text"])
            if "Broken" in req["text"]:
                raise RuntimeError("engine choked on this sentence")
            yield np.zeros(2400, np.float32), [(w, 0.0, 0.1) for w in req["text"].split()]

        a.engines.stream = stream
        a.engines.request = lambda text, lang, voice=None: {"text": text, "lang": lang}
        text = "First sentence here.\nBroken sentence here.\n| a | b |\nLast sentence here."
        s = A.Session(1, capture.Target(text=text))
        a._sid = 1
        a._queued_ahead = lambda s, i: 0
        a._synth_loop(s)
        assert spoken == ["First sentence here.", "Broken sentence here.", "Last sentence here."]
        metas = [m for _, m in a.player.clips if m]
        assert metas[-1][1] == "end"                             # the reading reached its end
        assert {m[1] for m in metas if isinstance(m[1], int)} >= {0, 2, 3}   # tick for the table (2), last (3)
    finally:
        a.window.hide()
        a._shutdown()


def test_three_failures_in_a_row_stop_the_reading(tmp_path, monkeypatch):
    from pointread import capture
    A, a = _app(tmp_path, monkeypatch)
    try:
        calls = []

        def stream(req, cancelled=lambda: False):
            calls.append(req["text"])
            raise RuntimeError("engine is gone")
            yield  # pragma: no cover

        a.engines.stream = stream
        a.engines.request = lambda text, lang, voice=None: {"text": text, "lang": lang}
        s = A.Session(1, capture.Target(text="One. Two. Three. Four. Five."))
        a._sid = 1
        a._queued_ahead = lambda s, i: 0
        a._synth_loop(s)
        assert calls == ["One.", "Two.", "Three."]               # gave up after three in a row
    finally:
        a.window.hide()
        a._shutdown()
