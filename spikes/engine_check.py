"""Spike: the engine architecture end to end (issue #1), in the real app.

Uses a scratch settings folder. Checks: app process stays light with the voice in
an engine process; first audio time; live switch Kokoro -> Qwen (old engine
exits); a styled Qwen reading; idle unload frees GPU memory; the next reading
reloads the engine by itself; switch back. You'll hear a few short sentences.

    .venv\\Scripts\\python spikes\\engine_check.py
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="pointread-engine-check-")
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from pointread import app as A  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def gpu_mb():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout.strip()
    return int(out) if out.isdigit() else -1


def rss_mb(pid):
    """A process and its children (an engine's venv launcher starts the real interpreter)."""
    from pointread.engines.client import process_tree_rss_mb
    return process_tree_rss_mb(pid)


qapp = QApplication(sys.argv[:1])
gpu0 = gpu_mb()
a = A.App(qapp)
a.window.hide()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.02)


def wait(cond, sec):
    end = time.time() + sec
    while time.time() < end:
        pump(0.1)
        if cond():
            return True
    return False


def read_and_time(text, max_s=60):
    """Read text from the window box; seconds until the first audio, and whether it finished."""
    a.read_text(text)
    t0 = time.time()
    first = wait(lambda: a.player.busy, 60) and time.time() - t0
    done = wait(lambda: a.session is None and not a.player.busy, max_s)
    return first, done


print(f"GPU memory before start: {gpu0} MB")
check("Kokoro engine ready", wait(lambda: a.engines.ready, 120), a.engines.state)
app_mb, k_pid = psutil.Process().memory_info().rss / 2**20, a.engines.client.pid   # the app alone (engines are its children)
check("app process stays light", app_mb < 250, f"app {app_mb:.0f} MB, Kokoro engine process {rss_mb(k_pid):.0f} MB")
check("no PyTorch in the app process", "torch" not in sys.modules)
first, done = read_and_time("Kokoro reads this sentence from its own process.")
check("Kokoro reading", bool(first) and done, f"first audio after {first:.2f} s" if first else "no audio")

a.set_setting("engine", "qwen")
t = time.time()
check("switched to Qwen: engine ready", wait(lambda: a.engines.ready and a.engines.name == "qwen", 240),
      f"{time.time() - t:.0f} s to load, state {a.engines.state}")
check("Kokoro engine process exited", not psutil.pid_exists(k_pid))
q_pid = a.engines.client.pid
gpu_q = gpu_mb()
check("Qwen holds GPU memory in its own process", gpu_q - gpu0 > 1000,
      f"GPU {gpu_q} MB (+{gpu_q - gpu0}), Qwen engine process {rss_mb(q_pid):.0f} MB, "
      f"app {psutil.Process().memory_info().rss / 2**20:.0f} MB")
a.set_setting("style", "dreamy")
firsts = []
for k, text in enumerate(("This sentence is read by Qwen, in a dreamy style.",
                          "A second sentence, to see whether the first one was slower.",
                          "And a third one, with a slightly different length than the others.")):
    first, done = read_and_time(text)
    firsts.append(first)
    check(f"Qwen styled reading {k + 1}", bool(first) and done, f"first audio after {first:.2f} s" if first else "no audio")

a.settings.qwen_idle_minutes = 0.05            # 3 s, for the test
pump(4)
stopped = a.engines.check_idle()
pump(2)
gpu_after = gpu_mb()
check("idle Qwen engine unloaded", stopped and a.engines.state == "stopped" and not psutil.pid_exists(q_pid))
check("GPU memory given back", gpu_after - gpu0 < 300, f"GPU {gpu_after} MB (baseline {gpu0} MB)")

t = time.time()
first, done = read_and_time("After being unloaded, Qwen loads again by itself.", max_s=240)
check("next reading reloads Qwen by itself", bool(first) and done,
      f"first audio after {first:.1f} s (includes loading)" if first else "no audio")

a.settings.qwen_idle_minutes = 10
a.set_setting("engine", "kokoro")
check("switched back to Kokoro", wait(lambda: a.engines.ready and a.engines.name == "kokoro", 120))
a.quit()
pump(1)
print(f"\n{sum(results)}/{len(results)} checks passed")
os._exit(0 if all(results) else 1)
