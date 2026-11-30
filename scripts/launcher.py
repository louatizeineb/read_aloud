"""Entry point for the PyInstaller build (it can't run a package's __main__ with relative imports)."""
import os
import sys

if sys.stdout is None or sys.stderr is None:
    # Windowed build: no console, so stdout/stderr are None and anything that prints
    # (logging, loguru inside kokoro, tqdm) would fail. Send it to a file instead.
    log_dir = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "PointRead", "logs")
    os.makedirs(log_dir, exist_ok=True)
    stream = open(os.path.join(log_dir, "console.log"), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or stream
    sys.stderr = sys.stderr or stream

from pointread.app import main  # noqa: E402

sys.exit(main())
