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
