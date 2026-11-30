"""Which Python runs which engine, and whether an engine is installed."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def qwen_candidates(configured: str = "") -> list[Path]:
    out = []
    if configured:
        out.append(Path(configured))
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    out.append(local / "PointRead" / "engines" / "qwen" / "Scripts" / "python.exe")   # scripts/setup_qwen.ps1
    out.append(ROOT / "out" / "bench" / "fastqwen" / "Scripts" / "python.exe")         # the benchmark env
    return out


def python_for(engine: str, configured_qwen: str = "") -> Path | None:
    """The interpreter that runs `engine`, or None if it isn't installed."""
    if engine in ("kokoro", "fake"):
        return Path(sys.executable)
    if engine == "qwen":
        return next((p for p in qwen_candidates(configured_qwen) if p.exists()), None)
    return None


def available(engine: str, configured_qwen: str = "") -> bool:
    return python_for(engine, configured_qwen) is not None
