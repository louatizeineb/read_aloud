"""Control-key gestures: hold, tap, double-tap.

  hold   Ctrl held > HOLD_S with no other key/click -> on_hold_start, then on_hold_end
  tap    short press, no second tap within DOUBLE_S   -> on_tap
  double two short presses within DOUBLE_S             -> on_double_tap

Any other key or mouse click while Ctrl is down (Ctrl+C, Ctrl+click...) cancels
the gesture, so normal shortcuts never trigger reading.
Callbacks run on listener/timer threads; the app must marshal to its UI thread.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from pynput import keyboard, mouse

HOLD_S = 0.30
DOUBLE_S = 0.33

KEYSETS = {
    "ctrl": {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r},
    "right_ctrl": {keyboard.Key.ctrl_r},
    # Note: tapping Alt alone also opens the menu bar in many apps.
    "alt": {keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr},
}

Callback = Callable[[], None]


class CtrlGestures:
    def __init__(self, on_hold_start: Callback, on_hold_end: Callback,
                 on_tap: Callback, on_double_tap: Callback,
                 on_hold_cancel: Callback | None = None, hotkey: str = "ctrl",
                 on_media_play_pause: Callback | None = None):
        self.on_hold_start, self.on_hold_end = on_hold_start, on_hold_end
        self.on_tap, self.on_double_tap = on_tap, on_double_tap
        self.on_hold_cancel = on_hold_cancel or (lambda: None)
        self.on_media_play_pause = on_media_play_pause or (lambda: None)
        self._down = False
        self._tainted = False      # another key/click happened during this press
        self._holding = False
        self._press_id = 0
        self._last_tap = 0.0
        self._tap_timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._keys = KEYSETS.get(hotkey, KEYSETS["ctrl"])
        self._kb = keyboard.Listener(on_press=self._press, on_release=self._release)
        self._ms = mouse.Listener(on_click=self._click)

    def set_hotkey(self, hotkey: str) -> None:
        """Switch the gesture key at runtime ("ctrl", "right_ctrl" or "alt")."""
        with self._lock:
            self._keys = KEYSETS.get(hotkey, KEYSETS["ctrl"])
            self._down = self._holding = False

    def start(self) -> None:
        self._kb.start()
        self._ms.start()

    def stop(self) -> None:
        self._kb.stop()
        self._ms.stop()

    # -- events -------------------------------------------------------------
    def _press(self, key):
        if key == keyboard.Key.media_play_pause:
            # Not suppressed: the key still reaches music players. The app only
            # acts on it while it is reading.
            self.on_media_play_pause()
            return
        with self._lock:
            if key in self._keys:
                if self._down:          # auto-repeat
                    return
                self._down, self._tainted, self._holding = True, False, False
                self._press_id += 1
                pid = self._press_id
                threading.Timer(HOLD_S, self._hold_check, args=(pid,)).start()
            elif self._down:
                self._taint()

    def _click(self, _x, _y, _button, pressed):
        if pressed:
            with self._lock:
                if self._down:
                    self._taint()

    def _taint(self):
        self._tainted = True
        if self._holding:
            self._holding = False
            threading.Thread(target=self.on_hold_cancel, daemon=True).start()

    def _hold_check(self, pid: int):
        with self._lock:
            if self._down and pid == self._press_id and not self._tainted:
                self._holding = True
                self._cancel_tap_timer()
                self._last_tap = 0.0
            else:
                return
        self.on_hold_start()

    def _release(self, key):
        if key not in self._keys:
            return
        fire = None
        with self._lock:
            if not self._down:
                return
            self._down = False
            if self._holding:
                self._holding = False
                fire = self.on_hold_end
            elif not self._tainted:
                now = time.monotonic()
                if now - self._last_tap < DOUBLE_S:
                    self._cancel_tap_timer()
                    self._last_tap = 0.0
                    fire = self.on_double_tap
                else:
                    self._last_tap = now
                    self._tap_timer = threading.Timer(DOUBLE_S, self._single_tap)
                    self._tap_timer.start()
        if fire:
            fire()

    def _single_tap(self):
        with self._lock:
            self._tap_timer = None
            self._last_tap = 0.0
        self.on_tap()

    def _cancel_tap_timer(self):
        if self._tap_timer:
            self._tap_timer.cancel()
            self._tap_timer = None
