"""Helpers shared by the bench runners (each runner runs in its engine's own venv)."""
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cases import RESULTS  # noqa: E402


class Recorder:
    def __init__(self, engine: str):
        self.engine = engine
        self.dir = RESULTS / engine
        self.dir.mkdir(parents=True, exist_ok=True)
        self.rows = []

    def save(self, name: str, audio, sr: int, gen_s: float, **meta):
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        path = self.dir / f"{name}.wav"
        sf.write(path, audio, sr)
        dur = len(audio) / sr
        row = {"engine": self.engine, "file": f"results/{self.engine}/{path.name}", "gen_s": round(gen_s, 2),
               "audio_s": round(dur, 2), "rtf": round(gen_s / dur, 3) if dur else None, **meta}
        self.rows.append(row)
        print(f"  {name:45s} {dur:5.1f}s audio in {gen_s:5.2f}s  RTF {row['rtf']}", flush=True)
        return path

    def write(self, **extra):
        """Merge with earlier runs: rerunning part of a bench replaces only its own clips."""
        path = self.dir / "results.json"
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"rows": []}
        mine = {r["file"] for r in self.rows}
        rows = [r for r in old.get("rows", []) if r["file"] not in mine] + self.rows
        merged = {k: v for k, v in old.items() if k != "rows"}
        for k, v in extra.items():
            merged[k] = {**merged.get(k, {}), **v} if isinstance(v, dict) and isinstance(merged.get(k), dict) else v
        path.write_text(json.dumps({"rows": rows, **merged}, indent=2), encoding="utf-8")


def timed(fn):
    t = time.perf_counter()
    out = fn()
    return out, time.perf_counter() - t


def gpu_peak_gb():
    try:
        import torch
        return round(torch.cuda.max_memory_allocated() / 1e9, 2)
    except Exception:
        return None
