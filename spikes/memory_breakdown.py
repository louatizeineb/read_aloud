"""Spike: where does PointRead's memory go? Loads the app's parts one at a time
and reports RAM (working set / committed) and GPU memory after each step.

    .venv\\Scripts\\python spikes\\memory_breakdown.py          # voice on the GPU
    .venv\\Scripts\\python spikes\\memory_breakdown.py cpu      # voice on the CPU
"""
import gc
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psutil  # noqa: E402

P = psutil.Process()
device = "cpu" if "cpu" in sys.argv else "cuda"
rows, last = [], None


def gpu_mb():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout.strip()
    return int(out) if out.isdigit() else 0


def step(name, fn=lambda: None):
    global last
    t = time.perf_counter()
    fn()
    gc.collect()
    m = P.memory_full_info()
    now = (m.rss / 2**20, m.private / 2**20, gpu_mb())
    d = [a - b for a, b in zip(now, last)] if last else [0, 0, 0]
    rows.append((name, *now, *d, time.perf_counter() - t))
    last = now


keep = {}
step("python + numpy", lambda: __import__("numpy"))
step("PyQt6 + QApplication", lambda: keep.update(app=__import__("PyQt6.QtWidgets", fromlist=["x"]).QApplication([])))
step("uiautomation, pynput, sounddevice", lambda: [__import__(m) for m in ("uiautomation", "pynput", "sounddevice")])
step("text rules + lingua detector", lambda: (__import__("pointread.text", fromlist=["x"]).guess_lang(
    "Bonjour, ceci est une phrase en français pour charger le détecteur.")))
step("import torch", lambda: __import__("torch"))
if device == "cuda":
    step("CUDA context", lambda: __import__("torch").zeros(1, device="cuda"))


def load_model():
    from pointread.tts import Synth
    keep["s"] = Synth(device=device)


step(f"Kokoro model on {device}", load_model)
step("English pipeline (misaki + spaCy)", lambda: keep["s"].synth("Hello there, this loads English.", "en"))
step("French pipeline (espeak)", lambda: keep["s"].synth("Bonjour, ceci charge le français.", "fr"))
step("a long English sentence", lambda: keep["s"].synth(
    "The marmalade lighthouse stood at the edge of the harbour, and every evening the old keeper climbed "
    "the hundred and twelve stairs to count the ships that came home before the storm.", "en"))

print(f"\nvoice on: {device}")
print(f"{'step':38s} {'RAM MB':>7s} {'commit MB':>9s} {'GPU MB':>7s} | {'+RAM':>6s} {'+commit':>8s} {'+GPU':>6s} {'secs':>5s}")
for name, rss, priv, g, drss, dpriv, dg, secs in rows:
    print(f"{name:38s} {rss:7.0f} {priv:9.0f} {g:7d} | {drss:+6.0f} {dpriv:+8.0f} {dg:+6d} {secs:5.1f}")
