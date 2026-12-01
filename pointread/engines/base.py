"""What an engine implements. Kept free of heavy imports."""
from __future__ import annotations

from typing import Callable, Iterator

import numpy as np

Words = list[tuple[str, float, float]]   # (word, start s, end s), relative to the request start


class Engine:
    name = "base"
    sample_rate = 24_000

    def __init__(self, progress: Callable[[str], None]):
        """Load the model. May take a while; report downloads through `progress`."""
        self.progress = progress

    def info(self) -> dict:
        """Shown to the app on "ready": device, voices, what the engine can do."""
        return {}

    def stream(self, req: dict) -> Iterator[tuple[np.ndarray, Words]]:
        """Yield (float32 mono audio at `sample_rate`, word timings) chunks for req["text"]."""
        raise NotImplementedError

    def idle(self) -> None:
        """Called when the request queue empties (e.g. release cached GPU memory)."""


def hf_cache_dir():
    import os
    from pathlib import Path
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    return home / "hub"


def offline_if_cached(repos: dict[str, list[str]]) -> bool:
    """Set HF_HUB_OFFLINE=1 when every listed file of every repo is already on disk.
    Otherwise each load asks huggingface.co whether the files changed: ~5 s slower
    for Qwen (20.5 s -> 15.8 s measured) and impossible offline. Must run before
    huggingface_hub is imported (it reads the variable at import time)."""
    import os
    root = hf_cache_dir()
    for repo, files in repos.items():
        snaps = root / ("models--" + repo.replace("/", "--")) / "snapshots"
        if not snaps.is_dir() or not any(all((s / f).exists() for f in files) for s in snaps.iterdir()):
            return False
    os.environ["HF_HUB_OFFLINE"] = "1"
    return True


def raise_priority() -> None:
    """Above-normal CPU priority for the engine process (Windows), so a busy CPU
    steals less time from the generation loop."""
    import sys
    if sys.platform == "win32":
        import ctypes
        ABOVE_NORMAL = 0x00008000
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), ABOVE_NORMAL)
