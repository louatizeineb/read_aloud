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
