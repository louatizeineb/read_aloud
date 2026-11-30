"""The main window builds, reflects the settings, and sends changes to the app."""
import os

import pytest

os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")
QtWidgets = pytest.importorskip("PyQt6.QtWidgets")

from pointread.settings import Settings  # noqa: E402


class FakeApp:
    def __init__(self):
        self.settings = Settings(style="serious", speed=1.25, voice_en="custom")
        self.quitting = False
        self.calls = []
        self.synth = None

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, a))


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_window_reflects_settings_and_reports_changes(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from pointread.window import MainWindow
    app = FakeApp()
    w = MainWindow(app)
    assert w.PAGES == ["Voice", "Style", "My voice", "Reading", "About"]
    assert w.style_page.buttons["serious"].isChecked()
    assert w.voice.pace.value() == 125 and w.voice.pace_label.text() == "1.25×"
    assert not w.voice.blend_card.isHidden()              # custom voice -> blend controls
    assert "only change the pace" in w.style_page.note.text()   # honest about Kokoro
    w.style_page.buttons["dreamy"].click()
    w.voice.pace.setValue(90)
    assert ("set_setting", ("style", "dreamy")) in app.calls
    assert ("set_setting", ("speed", 0.9)) in app.calls
    # recording needs consent first
    assert not w.my_voice.rec_btn.isEnabled()
    w.my_voice.consent.setChecked(True)
    assert w.my_voice.rec_btn.isEnabled()
    assert not w.my_voice.save_btn.isEnabled()            # nothing recorded yet


def test_close_hides_but_quitting_really_closes(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from PyQt6.QtGui import QCloseEvent
    from pointread.window import MainWindow
    app = FakeApp()
    w = MainWindow(app)
    e = QCloseEvent()
    w.closeEvent(e)
    assert not e.isAccepted()            # normal close: hide to the tray
    app.quitting = True
    e = QCloseEvent()
    w.closeEvent(e)
    assert e.isAccepted()                # quitting: the window must not block Qt's quit
