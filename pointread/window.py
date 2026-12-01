"""PointRead's main window: voice, pace, style, your own voice, reading options.

It opens when PointRead starts (unless turned off) and hides to the tray when
closed. Every control writes straight to the settings (through App), so the
window and the hotkey reader always agree.
"""
from __future__ import annotations

import os
import time
import webbrowser
from typing import TYPE_CHECKING

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QStackedWidget, QStyleFactory, QVBoxLayout,
    QWidget,
)

from . import __version__, recorder, startup
from .settings import STYLES, rgba

if TYPE_CHECKING:
    from .app import App

STYLE_INFO = {
    "neutral": ("Neutral", "Clear and natural"),
    "dreamy": ("Dreamy", "Soft, slow and airy"),
    "sexy": ("Sexy", "Low, warm and intimate"),
    "serious": ("Serious", "Calm and authoritative"),
    "engaging": ("Engaging", "Lively, like a storyteller"),
}

def engine_choices(qwen_python: str = "") -> list[tuple[str, str, bool, str]]:
    from .engines import registry
    qwen_ok = registry.available("qwen", qwen_python)
    return [
        ("kokoro", "Kokoro: fast, light, built-in voices", True, ""),
        ("qwen", "Qwen3-TTS: speaking styles and your own voice (needs the GPU)", qwen_ok,
         "" if qwen_ok else "Not installed: run scripts\\setup_qwen.ps1"),
    ]


QWEN_SPEAKERS = ["Serena", "Vivian", "Ryan", "Aiden", "Uncle_Fu", "Dylan", "Eric", "Ono_Anna", "Sohee"]

SAMPLE_TEXT = ("The marmalade lighthouse stood at the edge of the harbour. Every evening, the old keeper "
               "climbed the stairs and counted the ships that came home.")


def voice_label(v: str) -> str:
    """af_heart -> Heart (US, female)"""
    if v == "custom":
        return "Custom blend"
    if v.startswith("my:"):
        return f"{v[3:]} (your recording)"
    if v.startswith("qwen:"):
        return v[5:].replace("_", " ")
    accent = {"a": "US", "b": "UK", "f": "French"}.get(v[:1], "")
    gender = {"f": "female", "m": "male"}.get(v[1:2], "")
    name = v.split("_", 1)[-1].replace("_", " ").title()
    return f"{name} ({', '.join(x for x in (accent, gender) if x)})"


# --- small building blocks ------------------------------------------------------------

def card(title: str, subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
    f = QFrame(objectName="card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(18, 14, 18, 16)
    lay.setSpacing(8)
    t = QLabel(title, objectName="cardTitle")
    lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle, objectName="muted", wordWrap=True)
        lay.addWidget(s)
    return f, lay


def page(title: str, intro: str) -> tuple[QScrollArea, QVBoxLayout]:
    inner = QWidget()
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(28, 24, 28, 24)
    lay.setSpacing(14)
    h = QLabel(title, objectName="pageTitle")
    lay.addWidget(h)
    if intro:
        lay.addWidget(QLabel(intro, objectName="muted", wordWrap=True))
    scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(inner)
    return scroll, lay


def row(*widgets, stretch_last=False) -> QHBoxLayout:
    h = QHBoxLayout()
    h.setSpacing(8)
    for w in widgets:
        if isinstance(w, int):
            h.addSpacing(w)
        else:
            h.addWidget(w)
    if not stretch_last:
        h.addStretch(1)
    return h


# --- pages ------------------------------------------------------------------------

class VoicePage:
    def __init__(self, win: "MainWindow"):
        self.win, app = win, win.app
        st = app.settings
        self.widget, lay = page("Voice", "Choose who reads to you and how fast. Click ▶ to hear a voice.")

        c, cl = card("Engine", "The voice model that does the reading. More engines are being compared now.")
        self.engine = QComboBox()
        for key, label, enabled, tip in engine_choices(st.qwen_python):
            self.engine.addItem(label, key)
            item = self.engine.model().item(self.engine.count() - 1)
            item.setEnabled(enabled)
            if tip:
                item.setToolTip(tip)
        self.engine.setCurrentIndex(max(0, self.engine.findData(st.engine)))
        cl.addLayout(row(self.engine))
        self.engine_note = QLabel("", objectName="muted", wordWrap=True)
        cl.addWidget(self.engine_note)
        lay.addWidget(c)

        self.qwen_card, cl = card("Qwen voice", "A built-in Qwen speaker (follows the speaking style), or one "
                                                 "of your recordings (cloned).")
        self.qwen_voice = QComboBox(minimumWidth=260)
        self.qwen_play = QPushButton("▶  Preview", objectName="secondary")
        cl.addLayout(row(self.qwen_voice, self.qwen_play))
        lay.addWidget(self.qwen_card)

        from .tts import EN_VOICES, FR_VOICES
        c, cl = card("English voice")
        self.en_card = c
        self.en = QComboBox(minimumWidth=260)
        for v in EN_VOICES + ["custom"]:
            self.en.addItem(voice_label(v), v)
        self.en_play = QPushButton("▶  Preview", objectName="secondary")
        cl.addLayout(row(self.en, self.en_play))
        lay.addWidget(c)

        c, cl = card("French voice")
        self.fr_card = c
        self.fr = QComboBox(minimumWidth=260)
        for v in FR_VOICES:
            self.fr.addItem(voice_label(v), v)
        self.fr_play = QPushButton("▶  Preview", objectName="secondary")
        cl.addLayout(row(self.fr, self.fr_play))
        self.my_voice_note = QLabel("", objectName="muted", wordWrap=True)
        lay.addWidget(c)
        lay.addWidget(self.my_voice_note)

        self.blend_card, cl = card("Custom blend", "Mix two English voices into a new one.")
        self.blend_a, self.blend_b = QComboBox(), QComboBox()
        for combo in (self.blend_a, self.blend_b):
            for v in EN_VOICES:
                combo.addItem(voice_label(v), v)
        self.blend_mix = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=100, singleStep=5, pageStep=25)
        g = QGridLayout()
        g.addWidget(QLabel("Voice A"), 0, 0)
        g.addWidget(self.blend_a, 0, 1)
        g.addWidget(QLabel("Voice B"), 1, 0)
        g.addWidget(self.blend_b, 1, 1)
        mix = QHBoxLayout()
        mix.addWidget(QLabel("More B", objectName="muted"))
        mix.addWidget(self.blend_mix, 1)
        mix.addWidget(QLabel("More A", objectName="muted"))
        g.addWidget(QLabel("Mix"), 2, 0)
        g.addLayout(mix, 2, 1)
        g.setColumnStretch(1, 1)
        cl.addLayout(g)
        lay.addWidget(self.blend_card)

        c, cl = card("Pace", "How fast the voice reads. 1.00× is the voice's natural speed.")
        self.pace_card = c
        self.pace = QSlider(Qt.Orientation.Horizontal, minimum=50, maximum=200, singleStep=5, pageStep=10)
        self.pace.setTickInterval(25)
        self.pace.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.pace_label = QLabel(objectName="value")
        self.pace_label.setMinimumWidth(56)
        h = QHBoxLayout()
        h.addWidget(QLabel("Slower", objectName="muted"))
        h.addWidget(self.pace, 1)
        h.addWidget(QLabel("Faster", objectName="muted"))
        h.addSpacing(10)
        h.addWidget(self.pace_label)
        cl.addLayout(h)
        self.pace_note = QLabel("", objectName="muted", wordWrap=True)
        cl.addWidget(self.pace_note)
        lay.addWidget(c)

        c, cl = card("Try it", "Type or paste any text and hear it with the current voice, pace and style.")
        self.try_text = QPlainTextEdit(SAMPLE_TEXT)
        self.try_text.setFixedHeight(90)
        self.read_btn = QPushButton("Read aloud", objectName="primary")
        self.stop_btn = QPushButton("Stop", objectName="secondary")
        cl.addWidget(self.try_text)
        cl.addLayout(row(self.read_btn, self.stop_btn))
        lay.addWidget(c)
        lay.addStretch(1)

        self.engine.activated.connect(lambda: app.set_setting("engine", self.engine.currentData()))
        self.qwen_voice.activated.connect(lambda: app.set_setting("qwen_voice", self.qwen_voice.currentData(),
                                                                  preview="en"))
        self.qwen_play.clicked.connect(lambda: app.preview("en"))
        self.en.activated.connect(self._pick_en)
        self.blend_a.activated.connect(lambda: app.set_blend("a", self.blend_a.currentData()))
        self.blend_b.activated.connect(lambda: app.set_blend("b", self.blend_b.currentData()))
        self.blend_mix.sliderReleased.connect(lambda: app.set_blend("weight", self.blend_mix.value() / 100))
        self.fr.activated.connect(lambda: app.set_setting("voice_fr", self.fr.currentData(), preview="fr"))
        self.en_play.clicked.connect(lambda: app.preview("en"))
        self.fr_play.clicked.connect(lambda: app.preview("fr"))
        self.pace.valueChanged.connect(lambda v: self.pace_label.setText(f"{v / 100:.2f}×"))
        self.pace.sliderReleased.connect(lambda: app.set_setting("speed", self.pace.value() / 100))
        self.pace.valueChanged.connect(lambda v: None if self.pace.isSliderDown() else
                                       app.set_setting("speed", v / 100))
        self.read_btn.clicked.connect(lambda: app.read_text(self.try_text.toPlainText()))
        self.stop_btn.clicked.connect(lambda: app.stop(chime_=False))
        self.refresh()

    def _pick_en(self):
        self.win.app.set_setting("voice_en", self.en.currentData(), preview="en")
        self.refresh()

    def refresh(self):
        st = self.win.app.settings
        qwen = st.engine == "qwen"
        self.engine.blockSignals(True)
        self.engine.setCurrentIndex(max(0, self.engine.findData(st.engine)))
        self.engine.blockSignals(False)
        for w in (self.en_card, self.fr_card):
            w.setVisible(not qwen)
        if not qwen:
            self.pace_note.setText("")
        elif st.qwen_voice.startswith("my:"):
            self.pace_note.setText("Your own voice reads at the pace of your recording: this slider has no "
                                   "effect on it.")
        else:
            self.pace_note.setText("With Qwen, pace is approximate and works in the Neutral style only (about "
                                   "0.87× to 1.32× the natural length, in steps): with a speaking style, the style "
                                   "sets the pace.")
        self.pace_note.setVisible(bool(self.pace_note.text()))
        self.qwen_card.setVisible(qwen)
        self.engine_note.setText(
            "Qwen3-TTS uses about 4.5 GB of GPU memory while loaded and reads at about 1.2× real time on an "
            "RTX 4060 Laptop. It frees the memory after being idle (Reading page)." if qwen else "")
        self.engine_note.setVisible(qwen)
        self.qwen_voice.blockSignals(True)
        self.qwen_voice.clear()
        for spk in QWEN_SPEAKERS:
            self.qwen_voice.addItem(voice_label("qwen:" + spk), "qwen:" + spk)
        for v in recorder.list_voices():
            self.qwen_voice.addItem(voice_label("my:" + v["name"]), "my:" + v["name"])
        self.qwen_voice.setCurrentIndex(max(0, self.qwen_voice.findData(st.qwen_voice)))
        self.qwen_voice.blockSignals(False)
        self.blend_card.setVisible(st.voice_en == "custom" and not qwen)
        for combo, value in ((self.blend_a, st.custom_blend["a"]), (self.blend_b, st.custom_blend["b"])):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.blockSignals(False)
        self.blend_mix.blockSignals(True)
        self.blend_mix.setValue(int(st.custom_blend["weight"] * 100))
        self.blend_mix.blockSignals(False)
        for combo, value in ((self.en, st.voice_en), (self.fr, st.voice_fr)):
            combo.blockSignals(True)
            i = combo.findData(value)
            combo.setCurrentIndex(i if i >= 0 else 0)
            combo.blockSignals(False)
        self.pace.blockSignals(True)
        self.pace.setValue(int(round(st.speed * 100)))
        self.pace.blockSignals(False)
        self.pace_label.setText(f"{st.speed:.2f}×")
        n = len(recorder.list_voices())
        self.my_voice_note.setText(
            f"You have {n} recorded voice{'s' if n != 1 else ''}. To read with it, choose Qwen3-TTS above "
            "and pick it as the Qwen voice." if n and not qwen else "")
        self.my_voice_note.setVisible(bool(self.my_voice_note.text()))


class StylePage:
    def __init__(self, win: "MainWindow"):
        self.win, app = win, win.app
        self.widget, lay = page("Speaking style", "How the voice sounds: pick a mood, then how strong it is.")

        c, cl = card("Style")
        grid = QGridLayout()
        grid.setSpacing(10)
        self.group = QButtonGroup(exclusive=True)
        self.buttons = {}
        for i, key in enumerate(STYLES):
            title, desc = STYLE_INFO[key]
            b = QPushButton(f"{title}\n{desc}", objectName="styleCard", checkable=True)
            b.setMinimumHeight(64)
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            b.setMinimumWidth(120)
            self.group.addButton(b)
            self.buttons[key] = b
            grid.addWidget(b, i // 2, i % 2)
            b.clicked.connect(lambda _=False, k=key: (app.set_setting("style", k), self.refresh()))
        cl.addLayout(grid)
        lay.addWidget(c)

        self.speaker_card, cl = card("Voice for this style", "Qwen only: a different built-in speaker for each "
                                                             "style, e.g. Ryan for serious, Serena for dreamy.")
        self.style_speaker = QComboBox(minimumWidth=260)
        cl.addLayout(row(self.style_speaker))
        lay.addWidget(self.speaker_card)
        self.style_speaker.activated.connect(
            lambda: app.set_style_speaker(app.settings.style, self.style_speaker.currentData()))

        c, cl = card("Intensity", "How strongly the style shows.")
        self.intensity = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=100, singleStep=5, pageStep=10)
        h = QHBoxLayout()
        h.addWidget(QLabel("Subtle", objectName="muted"))
        h.addWidget(self.intensity, 1)
        h.addWidget(QLabel("Strong", objectName="muted"))
        cl.addLayout(h)
        lay.addWidget(c)

        c, cl = card("Your own instruction", "Describe the voice in your words, e.g. “whispering, like a bedtime "
                                             "story” or “cheerful radio host”. Used by engines that follow written "
                                             "instructions (Qwen3-TTS).")
        self.custom = QLineEdit(placeholderText="e.g. whispering, like a bedtime story")
        cl.addWidget(self.custom)
        lay.addWidget(c)

        self.note = QLabel(objectName="note", wordWrap=True)
        lay.addWidget(self.note)
        self.hear = QPushButton("▶  Hear this style", objectName="primary")
        lay.addLayout(row(self.hear))
        lay.addStretch(1)

        self.intensity.sliderReleased.connect(
            lambda: app.set_setting("style_intensity", self.intensity.value() / 100))
        self.custom.editingFinished.connect(lambda: app.set_setting("custom_style", self.custom.text().strip()))
        self.hear.clicked.connect(lambda: app.preview("en"))
        self.refresh()

    def refresh(self):
        st = self.win.app.settings
        self.buttons[st.style].setChecked(True)
        builtin = st.engine == "qwen" and st.qwen_voice.startswith("qwen:")
        self.speaker_card.setVisible(builtin)
        self.style_speaker.blockSignals(True)
        self.style_speaker.clear()
        self.style_speaker.addItem(f"Same as my Qwen voice ({voice_label(st.qwen_voice)})", "")
        for spk in QWEN_SPEAKERS:
            self.style_speaker.addItem(voice_label("qwen:" + spk), "qwen:" + spk)
        self.style_speaker.setCurrentIndex(max(0, self.style_speaker.findData(st.style_speakers.get(st.style, ""))))
        self.style_speaker.blockSignals(False)
        title = STYLE_INFO[st.style][0]
        self.speaker_card.findChild(QLabel, "cardTitle").setText(f"Voice for “{title}”")
        self.intensity.blockSignals(True)
        self.intensity.setValue(int(st.style_intensity * 100))
        self.intensity.blockSignals(False)
        self.intensity.setEnabled(st.engine != "qwen")
        self.custom.setText(st.custom_style)
        if st.engine == "kokoro":
            self.note.setText("With Kokoro, styles only change the pace (dreamy and sexy are slower, engaging a "
                              "little faster): Kokoro can't change its tone. Choose Qwen3-TTS on the Voice page "
                              "for full styles.")
        elif st.qwen_voice.startswith("my:"):
            self.note.setText("With your own voice, the style comes from how you read your recording: record a "
                              "clip in this style on the My voice page and it will be used.")
        else:
            self.note.setText("With Qwen, each style has one strength (the one that measured clearly audible): "
                              "the intensity slider applies to Kokoro only." if st.style != "neutral" else "")
        self.note.setVisible(bool(self.note.text()))


class MyVoicePage:
    def __init__(self, win: "MainWindow"):
        self.win, app = win, win.app
        self.mic = recorder.MicRecorder()
        self.take: np.ndarray | None = None
        self.widget, lay = page(
            "My voice", "Record yourself reading the text below, and PointRead can learn to read in your voice. "
                        "Recordings stay on this PC.")

        c, cl = card("1. Permission")
        self.consent = QCheckBox("This is my own voice, or I have the speaker's permission to clone it.")
        cl.addWidget(self.consent)
        lay.addWidget(c)

        c, cl = card("2. What to record")
        self.name = QLineEdit("My voice", maxLength=40)
        self.lang = QComboBox()
        self.lang.addItem("English", "en")
        self.lang.addItem("Français", "fr")
        self.style = QComboBox()
        for key in STYLES:
            self.style.addItem(STYLE_INFO[key][0] + (" (record this one first)" if key == "neutral" else ""), key)
        g = QGridLayout()
        g.addWidget(QLabel("Name"), 0, 0)
        g.addWidget(self.name, 0, 1)
        g.addWidget(QLabel("Language"), 1, 0)
        g.addWidget(self.lang, 1, 1)
        g.addWidget(QLabel("Style"), 2, 0)
        g.addWidget(self.style, 2, 1)
        g.setColumnStretch(1, 1)
        cl.addLayout(g)
        cl.addWidget(QLabel("An extra clip for a style lets your voice read in that style: the way you read "
                            "it is what gets copied.", objectName="muted", wordWrap=True))
        lay.addWidget(c)

        c, cl = card("3. Record")
        self.hint = QLabel(objectName="muted", wordWrap=True)
        self.script = QLabel(objectName="script", wordWrap=True)
        self.script.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.rec_btn = QPushButton("●  Record", objectName="record")
        self.meter = QProgressBar(maximum=100, textVisible=False)
        self.meter.setFixedHeight(8)
        self.clock = QLabel("0:00", objectName="value")
        self.verdict = QLabel(objectName="verdict", wordWrap=True)
        self.play_btn = QPushButton("▶  Play", objectName="secondary")
        self.save_btn = QPushButton("Save", objectName="primary")
        self.discard_btn = QPushButton("Discard", objectName="secondary")
        cl.addWidget(self.hint)
        cl.addWidget(self.script)
        h = QHBoxLayout()
        h.addWidget(self.rec_btn)
        h.addWidget(self.meter, 1)
        h.addWidget(self.clock)
        cl.addLayout(h)
        cl.addWidget(self.verdict)
        cl.addLayout(row(self.play_btn, self.save_btn, self.discard_btn))
        lay.addWidget(c)

        c, cl = card("Saved voices")
        self.saved = QListWidget()
        self.saved.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.saved.setFixedHeight(110)
        self.saved_play = QPushButton("▶  Play", objectName="secondary")
        self.saved_delete = QPushButton("Delete", objectName="danger")
        cl.addWidget(self.saved)
        cl.addLayout(row(self.saved_play, self.saved_delete))
        lay.addWidget(c)
        lay.addStretch(1)

        self.timer = QTimer(interval=50, timeout=self._tick)
        self.consent.toggled.connect(self._update_buttons)
        self.lang.currentIndexChanged.connect(self._update_script)
        self.style.currentIndexChanged.connect(self._update_script)
        self.rec_btn.clicked.connect(self._toggle_record)
        self.play_btn.clicked.connect(lambda: self.take is not None and app.play_audio(self.take))
        self.save_btn.clicked.connect(self._save)
        self.discard_btn.clicked.connect(self._discard)
        self.saved_play.clicked.connect(self._play_saved)
        self.saved_delete.clicked.connect(self._delete_saved)
        self._update_script()
        self._discard()
        self.refresh()

    # -- recording --
    def _update_script(self):
        lang, style = self.lang.currentData(), self.style.currentData()
        self.script.setText(recorder.READ_TEXT[lang])
        self.hint.setText(f"Read this aloud. {recorder.STYLE_HINTS[style]} About 15 seconds; "
                          "a quiet room and a headset microphone work best.")

    def _update_buttons(self):
        ok = self.consent.isChecked()
        self.rec_btn.setEnabled(ok)
        has = self.take is not None
        self.play_btn.setEnabled(has and not self.mic.recording)
        self.discard_btn.setEnabled(has and not self.mic.recording)
        self.save_btn.setEnabled(ok and has and not self.mic.recording and bool(self._quality and self._quality.ok))

    def _toggle_record(self):
        if self.mic.recording:
            self.take = self.mic.stop()
            self.timer.stop()
            self.meter.setValue(0)
            self.rec_btn.setText("●  Record again")
            self._quality = recorder.check(self.take)
            if self._quality.ok:
                self.verdict.setText(f"✓ Good recording ({self._quality.seconds:.0f} s). Play it back, then Save.")
                self.verdict.setProperty("state", "ok")
            else:
                self.verdict.setText("✗ " + " ".join(self._quality.problems))
                self.verdict.setProperty("state", "bad")
            self.verdict.style().polish(self.verdict)
        else:
            try:
                self.win.app.stop(chime_=False)
                self.mic.start()
            except Exception as e:
                QMessageBox.warning(self.widget, "Microphone", f"Couldn't start the microphone:\n{e}")
                return
            self.take, self._quality = None, None
            self.verdict.setText("Recording… click Stop when you've read the whole text.")
            self.verdict.setProperty("state", "")
            self.verdict.style().polish(self.verdict)
            self.rec_btn.setText("■  Stop")
            self.timer.start()
        self._update_buttons()

    def _tick(self):
        self.meter.setValue(int(self.mic.level() * 100))
        s = self.mic.elapsed()
        self.clock.setText(f"{int(s) // 60}:{int(s) % 60:02d}")
        if s > recorder.MAX_S:
            self._toggle_record()

    def _save(self):
        if self.take is None:
            return
        path = recorder.save_clip(self.name.text(), self.style.currentData(), self.take, self.lang.currentData())
        self.verdict.setText(f"Saved as “{recorder.safe_name(self.name.text())}” ({self.style.currentText()}).")
        self.verdict.setProperty("state", "ok")
        self.verdict.style().polish(self.verdict)
        self.take = None
        self.rec_btn.setText("●  Record")
        self._update_buttons()
        self.win.refresh()
        return path

    def _discard(self):
        self.take, self._quality = None, None
        self.verdict.setText("")
        self.clock.setText("0:00")
        self.rec_btn.setText("●  Record")
        self._update_buttons()

    # -- saved voices --
    def refresh(self):
        self.saved.clear()
        for v in recorder.list_voices():
            clips = ", ".join(STYLE_INFO.get(k, (k,))[0] for k in v.get("clips", {}))
            item = QListWidgetItem(f"{v['name']}   ·   {clips}   ·   {v.get('created', '')}")
            item.setData(Qt.ItemDataRole.UserRole, v)
            self.saved.addItem(item)
        if not self.saved.count():
            self.saved.addItem(QListWidgetItem("No recordings yet."))
            self.saved.item(0).setFlags(Qt.ItemFlag.NoItemFlags)

    def _selected(self):
        item = self.saved.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _play_saved(self):
        v = self._selected()
        if not v:
            return
        import soundfile as sf
        clips = v.get("clips", {})
        clip = clips.get("neutral") or next(iter(clips.values()), None)
        if clip:
            audio, sr = sf.read(os.path.join(v["dir"], clip["file"]), dtype="float32")
            self.win.app.play_audio(audio)

    def _delete_saved(self):
        v = self._selected()
        if not v:
            return
        if QMessageBox.question(self.widget, "Delete voice",
                                f"Delete “{v['name']}” and all its recordings? This can't be undone.") \
                == QMessageBox.StandardButton.Yes:
            recorder.delete_voice(v["name"])
            self.win.refresh()


class ReadingPage:
    def __init__(self, win: "MainWindow"):
        self.win, app = win, win.app
        from .app import COLOR_PRESETS, HOTKEY_LABELS
        from .settings import HOTKEYS
        self.presets = COLOR_PRESETS
        self.widget, lay = page("Reading", "How you start reading and how the text is highlighted.")

        c, cl = card("Hotkey", "Hold it and point at text, release to hear it. Tap to pause, double-tap to stop.")
        self.hotkey = QComboBox()
        for k in HOTKEYS:
            self.hotkey.addItem(HOTKEY_LABELS[k], k)
        cl.addLayout(row(self.hotkey))
        cl.addWidget(QLabel("With Alt, tapping it alone also opens the menu bar in many apps.", objectName="muted"))
        lay.addWidget(c)

        c, cl = card("Highlight colours")
        self.preset = QComboBox()
        for n in COLOR_PRESETS:
            self.preset.addItem(n)
        self.preset.addItem("Custom")
        self.sentence_btn = QPushButton("Sentence colour…", objectName="secondary")
        self.word_btn = QPushButton("Word colour…", objectName="secondary")
        self.swatch = QLabel(objectName="swatch")
        self.swatch.setMinimumHeight(44)
        self.swatch.setTextFormat(Qt.TextFormat.RichText)
        cl.addLayout(row(self.preset, self.sentence_btn, self.word_btn))
        cl.addWidget(self.swatch)
        lay.addWidget(c)

        c, cl = card("Options")
        self.ocr = QCheckBox("Use OCR when an app has no readable text (PDFs in Chrome, images)")
        self.login = QCheckBox("Start PointRead when I sign in to Windows")
        self.show_start = QCheckBox("Show this window when PointRead starts")
        for w in (self.ocr, self.login, self.show_start):
            cl.addWidget(w)
        lay.addWidget(c)

        c, cl = card("Memory", "An idle voice can be unloaded to give its memory back; it loads again "
                               "(a few seconds) the next time you read.")
        self.idle = {}
        g = QGridLayout()
        for r, (key, label) in enumerate((("qwen_idle_minutes", "Unload Qwen3-TTS when idle for"),
                                          ("kokoro_idle_minutes", "Unload Kokoro when idle for"))):
            combo = QComboBox()
            for mins, text in ((0, "Never"), (5, "5 minutes"), (10, "10 minutes"), (30, "30 minutes"),
                               (60, "1 hour")):
                combo.addItem(text, mins)
            combo.activated.connect(lambda _=0, k=key, cb=combo: app.set_setting(k, float(cb.currentData())))
            self.idle[key] = combo
            g.addWidget(QLabel(label), r, 0)
            g.addWidget(combo, r, 1)
        g.setColumnStretch(2, 1)
        cl.addLayout(g)
        lay.addWidget(c)

        c, cl = card("Files")
        self.open_settings = QPushButton("Open settings file", objectName="secondary")
        self.open_logs = QPushButton("Open log folder", objectName="secondary")
        cl.addLayout(row(self.open_settings, self.open_logs))
        lay.addWidget(c)
        lay.addStretch(1)

        self.hotkey.activated.connect(lambda: app.set_hotkey(self.hotkey.currentData()))
        self.preset.activated.connect(self._preset)
        self.sentence_btn.clicked.connect(lambda: self._pick("sentence"))
        self.word_btn.clicked.connect(lambda: self._pick("word"))
        self.ocr.toggled.connect(lambda on: app.set_setting("ocr_fallback", on))
        self.login.toggled.connect(app.set_start_at_login)
        self.show_start.toggled.connect(lambda on: app.set_setting("show_window_at_start", on))
        self.open_settings.clicked.connect(app.open_settings)
        self.open_logs.clicked.connect(app.open_logs)
        self.refresh()

    def _preset(self):
        name = self.preset.currentText()
        if name in self.presets:
            self.win.app.set_colors(dict(self.presets[name]))
            self.refresh()

    def _pick(self, kind):
        st = self.win.app.settings
        r, g, b, a = rgba(st.colors[kind])
        c = QColorDialog.getColor(QColor(r, g, b, a), self.widget, f"{kind.title()} highlight colour",
                                  QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if c.isValid():
            self.win.app.set_colors({kind: "#{:02X}{:02X}{:02X}{:02X}".format(c.red(), c.green(), c.blue(), c.alpha())})
            self.refresh()

    def refresh(self):
        st = self.win.app.settings
        for w in (self.hotkey, self.preset, self.ocr, self.login, self.show_start):
            w.blockSignals(True)
        self.hotkey.setCurrentIndex(max(0, self.hotkey.findData(st.hotkey)))
        name = next((n for n, c in self.presets.items() if all(st.colors.get(k) == v for k, v in c.items())),
                    "Custom")
        self.preset.setCurrentText(name)
        self.ocr.setChecked(st.ocr_fallback)
        self.login.setChecked(startup.is_enabled())
        self.show_start.setChecked(st.show_window_at_start)
        for w in (self.hotkey, self.preset, self.ocr, self.login, self.show_start):
            w.blockSignals(False)
        for key, combo in self.idle.items():
            combo.blockSignals(True)
            i = combo.findData(int(getattr(st, key)))
            combo.setCurrentIndex(i if i >= 0 else 0)
            combo.blockSignals(False)

        def css(hex_color):
            r, g, b, a = rgba(hex_color)
            return f"rgba({r},{g},{b},{a / 255:.2f})"
        self.swatch.setText(
            f'<span style="font-size:12pt">The keeper <span style="background:{css(st.colors["sentence"])}">'
            f'counted <span style="background:{css(st.colors["word"])}">every</span> ship</span> that came home.</span>')


class AboutPage:
    def __init__(self, win: "MainWindow"):
        self.widget, lay = page("About", "")
        c, cl = card(f"PointRead {__version__}", "Point at any text on your screen, hold Ctrl, and listen. "
                                                  "Fully on your PC: no cloud, no account.")
        rows = [("Hold Ctrl and point", "The sentence under the pointer lights up"),
                ("Release", "Reads from there, highlighting each sentence and word"),
                ("Tap Ctrl", "Pause / resume"),
                ("Double-tap Ctrl", "Stop (or read from the top of what's visible)"),
                ("Play/Pause key", "Pause / resume")]
        g = QGridLayout()
        for i, (k, v) in enumerate(rows):
            g.addWidget(QLabel(k, objectName="key"), i, 0)
            g.addWidget(QLabel(v), i, 1)
        g.setColumnStretch(1, 1)
        cl.addLayout(g)
        lay.addWidget(c)
        c, cl = card("Open source", "GPL v3 or later. Voice: Kokoro-82M (Apache-2.0).")
        b = QPushButton("Project page", objectName="secondary")
        b.clicked.connect(lambda: webbrowser.open("https://github.com/louatizeineb/read_aloud"))
        cl.addLayout(row(b))
        lay.addWidget(c)
        lay.addStretch(1)


# --- window ---------------------------------------------------------------------

class MainWindow(QMainWindow):
    PAGES = ["Voice", "Style", "My voice", "Reading", "About"]

    def __init__(self, app: "App", icon: QIcon | None = None):
        super().__init__()
        self.app = app
        self._told_about_tray = False
        self.setWindowTitle("PointRead")
        if icon:
            self.setWindowIcon(icon)
        self.resize(940, 680)
        self.setMinimumSize(760, 520)
        apply_theme(QApplication.instance())

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QWidget(objectName="sidebar")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(14, 18, 14, 14)
        brand = QLabel("PointRead", objectName="brand")
        sl.addWidget(brand)
        self.status = QLabel("Loading voice…", objectName="status", wordWrap=True)
        sl.addWidget(self.status)
        sl.addSpacing(10)
        self.nav = QListWidget(objectName="nav")
        for name in self.PAGES:
            self.nav.addItem(name)
        sl.addWidget(self.nav, 1)
        self.hint = QLabel("Hold Ctrl and point at text anywhere to hear it.", objectName="muted", wordWrap=True)
        sl.addWidget(self.hint)
        side.setFixedWidth(210)

        self.stack = QStackedWidget()
        self.voice = VoicePage(self)
        self.style_page = StylePage(self)
        self.my_voice = MyVoicePage(self)
        self.reading = ReadingPage(self)
        self.about = AboutPage(self)
        for p in (self.voice, self.style_page, self.my_voice, self.reading, self.about):
            self.stack.addWidget(p.widget)
        h.addWidget(side)
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

    def refresh(self):
        for p in (self.voice, self.style_page, self.my_voice, self.reading):
            p.refresh()

    def set_status(self, text: str, ready: bool):
        self.status.setText(text)
        self.status.setProperty("state", "ok" if ready else "")
        self.status.style().polish(self.status)
        from .app import HOTKEY_LABELS
        self.hint.setText(f"Hold {HOTKEY_LABELS[self.app.settings.hotkey]} and point at text anywhere to hear it.")

    def show_page(self, name: str):
        if name in self.PAGES:
            self.nav.setCurrentRow(self.PAGES.index(name))

    def bring_up(self):
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        """Closing hides to the tray: the hotkey keeps working. Quit from the tray menu."""
        if getattr(self.app, "quitting", False):
            e.accept()          # the app is quitting: really close
            return
        e.ignore()
        if self.my_voice.mic.recording:
            self.my_voice._toggle_record()
        self.hide()
        if not self._told_about_tray:
            self._told_about_tray = True
            self.app.notify("PointRead is still running",
                            "It keeps reading from the tray. Click the tray icon to open this window again.")


# --- theme ----------------------------------------------------------------------

def _dark() -> bool:
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        return False


def apply_theme(qapp: QApplication) -> None:
    if getattr(qapp, "_pointread_themed", False):
        return
    qapp._pointread_themed = True
    qapp.setStyle(QStyleFactory.create("Fusion"))
    dark = _dark()
    c = {
        "bg": "#1f2023" if dark else "#f6f6f7", "panel": "#2a2b2f" if dark else "#ffffff",
        "side": "#18191b" if dark else "#eeeef0", "text": "#ececee" if dark else "#1d1d20",
        "muted": "#9a9aa2" if dark else "#6b6b73", "line": "#3a3b40" if dark else "#e2e2e6",
        "accent": "#f2a91d", "accent_text": "#1d1d20", "ok": "#3fb27f" if dark else "#1f8a5a",
        "bad": "#e5675a" if dark else "#c43d2f", "sel": "#3a3b40" if dark else "#e4e4e8",
    }
    pal = QPalette()
    for role, key in ((QPalette.ColorRole.Window, "bg"), (QPalette.ColorRole.Base, "panel"),
                      (QPalette.ColorRole.AlternateBase, "bg"), (QPalette.ColorRole.Text, "text"),
                      (QPalette.ColorRole.WindowText, "text"), (QPalette.ColorRole.Button, "panel"),
                      (QPalette.ColorRole.ButtonText, "text"), (QPalette.ColorRole.Highlight, "accent"),
                      (QPalette.ColorRole.HighlightedText, "accent_text"), (QPalette.ColorRole.ToolTipBase, "panel"),
                      (QPalette.ColorRole.ToolTipText, "text"), (QPalette.ColorRole.PlaceholderText, "muted")):
        pal.setColor(role, QColor(c[key]))
    qapp.setPalette(pal)
    f = QFont("Segoe UI", 10)
    qapp.setFont(f)
    qapp.setStyleSheet(f"""
    QMainWindow, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {c['bg']}; }}
    #sidebar {{ background: {c['side']}; border-right: 1px solid {c['line']}; }}
    #brand {{ font-size: 15pt; font-weight: 700; }}
    #status {{ color: {c['muted']}; font-size: 9pt; }}
    #status[state="ok"] {{ color: {c['ok']}; }}
    #nav {{ background: transparent; border: none; font-size: 10.5pt; outline: 0; }}
    #nav::item {{ padding: 9px 10px; border-radius: 8px; margin: 1px 0; }}
    #nav::item:selected {{ background: {c['sel']}; color: {c['text']}; font-weight: 600; }}
    #nav::item:hover:!selected {{ background: {c['sel']}; }}
    #pageTitle {{ font-size: 18pt; font-weight: 700; }}
    #muted {{ color: {c['muted']}; }}
    #card {{ background: {c['panel']}; border: 1px solid {c['line']}; border-radius: 12px; }}
    #cardTitle {{ font-size: 11pt; font-weight: 600; }}
    #value {{ font-weight: 600; }}
    #key {{ font-weight: 600; padding-right: 14px; }}
    #script {{ font-size: 12pt; line-height: 150%; padding: 12px 14px; border-radius: 8px;
               background: {c['bg']}; border: 1px solid {c['line']}; }}
    #note {{ color: {c['muted']}; padding: 10px 12px; border-left: 3px solid {c['accent']};
             background: {c['panel']}; border-radius: 6px; }}
    #verdict[state="ok"] {{ color: {c['ok']}; font-weight: 600; }}
    #verdict[state="bad"] {{ color: {c['bad']}; font-weight: 600; }}
    QPushButton {{ padding: 7px 14px; border-radius: 8px; border: 1px solid {c['line']};
                   background: {c['panel']}; }}
    QPushButton:hover {{ border-color: {c['muted']}; }}
    QPushButton:disabled {{ color: {c['muted']}; }}
    QPushButton#primary {{ background: {c['accent']}; color: {c['accent_text']}; border: none; font-weight: 600; }}
    QPushButton#primary:disabled {{ background: {c['line']}; color: {c['muted']}; }}
    QPushButton#record {{ background: {c['bad']}; color: white; border: none; font-weight: 600; min-width: 120px; }}
    QPushButton#record:disabled {{ background: {c['line']}; color: {c['muted']}; }}
    QPushButton#danger {{ color: {c['bad']}; }}
    QPushButton#styleCard {{ text-align: left; padding: 10px 12px; font-size: 10pt; }}
    QPushButton#styleCard:checked {{ border: 2px solid {c['accent']}; background: {c['sel']}; font-weight: 600; }}
    QComboBox, QLineEdit, QPlainTextEdit, QListWidget {{ padding: 6px 8px; border: 1px solid {c['line']};
                   border-radius: 8px; background: {c['panel']}; }}
    QProgressBar {{ border: none; background: {c['line']}; border-radius: 4px; }}
    QProgressBar::chunk {{ background: {c['ok']}; border-radius: 4px; }}
    QSlider::groove:horizontal {{ height: 6px; background: {c['line']}; border-radius: 3px; }}
    QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 3px; }}
    QSlider::handle:horizontal {{ background: {c['panel']}; border: 2px solid {c['accent']}; width: 16px;
                   margin: -6px 0; border-radius: 9px; }}
    """)
