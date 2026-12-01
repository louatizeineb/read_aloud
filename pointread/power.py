"""Is the PC running on battery? (Windows GetSystemPowerStatus; no extra dependency.)

Laptop GPUs often drop to a fraction of their power on battery, and Qwen3-TTS, only
about 1.6x faster than real time on a 45 W RTX 4060 Laptop, then can't keep up.
"""
from __future__ import annotations

import ctypes
import sys


class _Status(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


def on_battery() -> bool:
    """True only when Windows says the charger is unplugged (False when unknown or no battery)."""
    if sys.platform != "win32":
        return False
    st = _Status()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            return False
    except Exception:
        return False
    return st.ACLineStatus == 0


SLOW_RATIO = 1.15     # audio seconds per second of work; below this Qwen barely keeps up


def slow_message(ratio: float, battery: bool) -> str:
    why = ("the PC is on battery, which slows the GPU down" if battery
           else "another app is probably using the GPU")
    return (f"Qwen3-TTS is running slowly ({ratio:.2f}x real time), so there may be pauses: {why}. "
            "Plug in, close GPU-heavy apps, or switch to Kokoro for smooth reading.")
