"""Spike: what can UI Automation read under the mouse?

Run it, then hover over text in different apps (Chrome, Edge, Word, a PDF,
Notepad, VS Code, Discord...). Every second it prints the app, the control
type, whether TextPattern is available, and the paragraph text.
Ctrl+C to quit. Paste the output into docs/compat.md as you test apps.

    .venv\\Scripts\\python spikes\\capture_probe.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uiautomation as auto  # noqa: E402

from pointread import capture  # noqa: E402


def main():
    last = None
    with capture.uia_thread_context():
        while True:
            x, y = capture.cursor_pos()
            if (x, y) != last:
                last = (x, y)
                t0 = time.perf_counter()
                ctrl = auto.ControlFromPoint(x, y)
                owner, pattern = capture._text_pattern_ancestor(ctrl) if ctrl else (None, None)
                para = capture.paragraph_at(x, y)
                target = capture.read_from_point(x, y, max_chars=300)
                ms = (time.perf_counter() - t0) * 1000
                print(f"\n[{capture._app_name(ctrl) if ctrl else '?'}] "
                      f"{ctrl.ControlTypeName if ctrl else None} "
                      f"textpattern={'yes (' + owner.ControlTypeName + ')' if pattern else 'NO'} "
                      f"rects={len(para)} {ms:.0f} ms")
                if target:
                    print("  " + target.text[:200].replace("\r", " ").replace("\n", " | "))
            time.sleep(1)


if __name__ == "__main__":
    main()
