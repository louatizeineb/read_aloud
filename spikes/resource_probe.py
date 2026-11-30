"""Spike: how much CPU, RAM and GPU memory does PointRead use?

Starts PointRead, then samples its process every second through four phases:
startup (until the voice is ready), idle, reading (presses the window's
"Read aloud" button), idle again. Leaves PointRead running unless --quit.

    .venv\\Scripts\\python spikes\\resource_probe.py
    .venv\\Scripts\\python spikes\\resource_probe.py --quit
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
LOG = Path(os.environ["LOCALAPPDATA"]) / "PointRead" / "logs" / "pointread.log"

import psutil  # noqa: E402  (installed with the dev tools)
import uiautomation as auto  # noqa: E402


def app_process():
    """The real interpreter (the venv's python.exe is only a launcher)."""
    procs = [p for p in psutil.process_iter(["cmdline", "exe"])
             if p.info["cmdline"] and p.info["cmdline"][-2:] == ["-m", "pointread"]]
    real = [p for p in procs if ".venv" not in (p.info["exe"] or "").lower()]   # not the launcher
    return real[0] if real else None


def gpu_mb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout
        used, util = (int(x) for x in out.strip().split(","))
        return used, util
    except Exception:
        return None, None


def sample(p, seconds, label, rows):
    p.cpu_percent(None)
    for _ in range(int(seconds)):
        time.sleep(1)
        try:
            cpu = p.cpu_percent(None) / psutil.cpu_count()   # % of the whole machine
            mem = p.memory_info()
            threads = p.num_threads()
        except psutil.NoSuchProcess:
            return
        g, util = gpu_mb()
        rows.append((label, cpu, mem.rss / 2**20, mem.private / 2**20 if hasattr(mem, "private") else 0,
                     threads, g, util))


def summarize(rows):
    print(f"\n{'phase':10s} {'CPU % (machine)':>16s} {'RAM MB':>8s} {'private MB':>10s} {'threads':>7s} "
          f"{'GPU MB':>7s} {'GPU %':>6s}")
    for phase in dict.fromkeys(r[0] for r in rows):
        rs = [r for r in rows if r[0] == phase]
        avg = lambda i: sum(r[i] or 0 for r in rs) / len(rs)
        peak = lambda i: max(r[i] or 0 for r in rs)
        print(f"{phase:10s} {avg(1):7.1f} (max {peak(1):4.1f}) {peak(2):8.0f} {peak(3):10.0f} {peak(4):7d} "
              f"{peak(5):7.0f} {peak(6):6.0f}")


def main():
    if any(p.info["cmdline"] and p.info["cmdline"][-2:] == ["-m", "pointread"]
           for p in psutil.process_iter(["cmdline"])):
        print("PointRead is already running: quit it first (python -m pointread --quit)")
        return 1
    g0, _ = gpu_mb()
    before = LOG.read_text(encoding="utf-8", errors="replace").count("\n") if LOG.exists() else 0
    t0 = time.time()
    subprocess.Popen([str(PY), "-m", "pointread"], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rows = []
    p = None
    while time.time() - t0 < 120:
        p = p or app_process()
        if p:
            sample(p, 1, "startup", rows)
        else:
            time.sleep(0.5)
        new = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[before:]
        if any("voice ready" in line or "voice failed" in line for line in new):
            break
    print(f"voice ready after {time.time() - t0:.1f}s (GPU memory before start: {g0} MB)")
    sample(p, 20, "idle", rows)
    win = next((c for c in auto.GetRootControl().GetChildren() if c.Name == "PointRead"), None)
    btn = win.ButtonControl(Name="Read aloud", searchDepth=30) if win else None
    if btn and btn.Exists(3):
        btn.GetInvokePattern().Invoke()
        sample(p, 15, "reading", rows)
    else:
        print("couldn't find the Read aloud button; skipped the reading phase")
    sample(p, 15, "idle after", rows)
    summarize(rows)
    if "--quit" in sys.argv:
        subprocess.run([str(PY), "-m", "pointread", "--quit"], cwd=ROOT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
