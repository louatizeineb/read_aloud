"""Spike: automated app-compatibility check for capture.py.

For each app it opens a test document (spikes/compat/sample.*), finds the
sentence "The marmalade lighthouse..." through UI Automation, then runs the
real capture path at that spot on screen, the same calls the app makes when you
hold Ctrl and release:

    paragraph_at(x, y)      hover highlight
    read_from_point(x, y)   text from that paragraph to the end
    target.rects(...)       word highlight boxes

Browsers run with a throwaway profile, so your own sessions are untouched.
Each window it opens is closed again afterwards. Don't touch the mouse or keyboard while it runs.

    .venv\\Scripts\\python spikes\\compat_probe.py            # all apps
    .venv\\Scripts\\python spikes\\compat_probe.py chrome word
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uiautomation as auto  # noqa: E402
import uiautomation.uiautomation  # noqa: E402,F401

from pointread import capture  # noqa: E402

FIX = ROOT / "spikes" / "compat"
MARK = "marmalade lighthouse"
END = "stop here"
PROFILE = Path(tempfile.gettempdir()) / "pointread-compat-profiles"
LOCAL = Path(os.environ["LOCALAPPDATA"])


def _uri(p: Path) -> str:
    return p.resolve().as_uri()


def _browser(exe: str, name: str, page: Path) -> list[str]:
    return [exe, f"--user-data-dir={PROFILE / name}", "--no-first-run", "--no-default-browser-check",
            "--new-window", _uri(page)]


CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
OPERA = str(LOCAL / "Programs" / "Opera" / "opera.exe")
WORD = r"C:\Program Files\Microsoft Office\Root\Office16\WINWORD.EXE"
CODE = str(LOCAL / "Programs" / "Microsoft VS Code" / "Code.exe")

# name -> (command, window-title substring)
CASES = {
    "chrome": (_browser(CHROME, "chrome", FIX / "sample.html"), "Read Aloud compat page"),
    "edge": (_browser(EDGE, "edge", FIX / "sample.html"), "Read Aloud compat page"),
    "opera": (_browser(OPERA, "opera", FIX / "sample.html"), "Read Aloud compat page"),
    "chrome-pdf": (_browser(CHROME, "chrome-pdf", FIX / "sample.pdf"), "sample.pdf"),
    "edge-pdf": (_browser(EDGE, "edge-pdf", FIX / "sample.pdf"), "sample.pdf"),
    "word": ([WORD, "/q", str(FIX / "sample.rtf")], "sample"),
    "notepad": (["notepad.exe", str(FIX / "sample.txt")], "sample.txt"),
    "vscode": ([CODE, "-n", str(FIX / "sample.md")], "sample.md"),
}


def _windows() -> dict[int, auto.Control]:
    out = {}
    c = auto.GetRootControl().GetFirstChildControl()
    while c is not None:  # walk one by one: a window mid-load can make GetChildren fail
        try:
            out[c.NativeWindowHandle] = c
            c = c.GetNextSiblingControl()
        except Exception:
            break
    return out


def _wait_window(before: set[int], title, timeout: float = 25) -> auto.Control | None:
    """First new window whose title contains `title` (a string or a tuple of options)."""
    titles = (title,) if isinstance(title, str) else tuple(title)
    end = time.time() + timeout
    while time.time() < end:
        for h, w in _windows().items():
            try:
                if h not in before and any(t.lower() in (w.Name or "").lower() for t in titles):
                    return w
            except Exception:
                pass
        time.sleep(0.5)
    # Apps that open files as tabs (Notepad, VS Code) may reuse a window.
    for w in _windows().values():
        if any(t.lower() in (w.Name or "").lower() for t in titles):
            return w
    return None


_DONT_SAVE = ("don't save", "don’t save", "ne pas enregistrer", "nicht speichern")


def _close(win: auto.Control) -> None:
    try:
        win.GetWindowPattern().Close()
    except Exception:
        return
    for _ in range(6):  # answer an "unsaved changes" prompt on our own test file
        time.sleep(0.5)
        try:
            for b in win.GetChildren() + [c for c in _iter(win)]:
                if b.ControlTypeName == "ButtonControl" and (b.Name or "").lower() in _DONT_SAVE:
                    b.GetInvokePattern().Invoke()
                    return
        except Exception:
            return


def _iter(win, depth: int = 6):
    for c, d in auto.WalkControl(win, maxDepth=depth):
        yield c


def _text_elements(win: auto.Control) -> list[auto.Control]:
    uia = auto.uiautomation._AutomationClient.instance().IUIAutomation
    cond = uia.CreatePropertyCondition(auto.PropertyId.IsTextPatternAvailableProperty, True)
    arr = win.Element.FindAll(7, cond)  # TreeScope_Subtree
    return [auto.Control.CreateControlFromElement(arr.GetElement(i)) for i in range(arr.Length if arr else 0)]


def _find_mark(win: auto.Control, timeout: float = 15):
    """Screen point inside the marker sentence, found through any TextPattern element."""
    end = time.time() + timeout
    seen = 0
    while time.time() < end:
        els = _text_elements(win)
        seen = max(seen, len(els))
        for el in els:
            try:
                p = el.GetPattern(auto.PatternId.TextPattern)
                r = p.DocumentRange.FindText(MARK, False, False)
                rects = capture._rects(r) if r else []
                if rects:
                    left, top, right, bottom = rects[0]
                    return (left + 6, (top + bottom) // 2), el.ControlTypeName, seen
            except Exception:
                continue
        time.sleep(1)
    return None, None, seen


def probe(name: str) -> dict:
    cmd, title = CASES[name]
    if not Path(cmd[0]).exists() and cmd[0] != "notepad.exe":
        return {"app": name, "result": "not installed"}
    res: dict = {"app": name}
    before = set(_windows())
    t0 = time.time()
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    win = _wait_window(before, title)
    if win is None:
        return {**res, "result": "window not found"}
    res["window"] = win.Name[:60]
    try:
        win.SetActive(waitTime=0)
        win.GetWindowPattern().SetWindowVisualState(auto.WindowVisualState.Maximized)
        win.SetTopmost(True)  # keep other windows from covering the probe point
    except Exception:
        pass
    time.sleep(3)
    try:
        pt, owner_type, n_text = _find_mark(win)
        res["textpattern_elements"] = n_text
        res["open_s"] = round(time.time() - t0, 1)
        if pt is None:
            res["result"] = "NO: marker not found via TextPattern"
            r = win.BoundingRectangle
            pt = ((r.left + r.right) // 2, (r.top + r.bottom) // 2)
            res["note"] = "fallback probe at window centre"
        x, y = pt
        win.SetActive(waitTime=0)
        time.sleep(0.5)
        ctrl = auto.ControlFromPoint(x, y)
        owner, pattern = capture._text_pattern_ancestor(ctrl) if ctrl else (None, None)
        res["under_cursor"] = ctrl.ControlTypeName if ctrl else None
        res["owner"] = owner.ControlTypeName if owner else None
        t = time.perf_counter()
        para = capture.paragraph_at(x, y)
        res["paragraph_ms"] = round((time.perf_counter() - t) * 1000)
        res["para_rects"] = len(para)
        t = time.perf_counter()
        target = capture.read_from_point(x, y)
        res["read_ms"] = round((time.perf_counter() - t) * 1000)
        if target is None:
            res.setdefault("result", "NO: nothing readable")
            return res
        text = target.text
        res["mode"] = "TextPattern" if target.base is not None else "fallback (whole element)"
        res["starts"] = text.strip()[:45].replace("\r", " ").replace("\n", " | ")
        res["chars"] = len(text)
        starts_ok = text.lstrip().startswith("The marmalade")
        ends_ok = END in text
        t = time.perf_counter()
        word_rects = target.rects(text.find("marmalade"), text.find("marmalade") + 9) if "marmalade" in text else []
        res["word_ms"] = round((time.perf_counter() - t) * 1000)
        res["word_rects"] = len(word_rects)
        if "result" not in res:
            if target.base is not None and starts_ok and ends_ok and word_rects:
                res["result"] = "works"
            elif target.base is not None:
                res["result"] = "partial: " + ", ".join(
                    s for s, ok in (("wrong start", starts_ok), ("no end", ends_ok), ("no word rects", word_rects))
                    if not ok)
            else:
                res["result"] = "partial: no TextPattern, reads whole element"
        return res
    finally:
        try:
            win.SetTopmost(False)
        except Exception:
            pass
        _close(win)
        time.sleep(1.5)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    names = sys.argv[1:] or list(CASES)
    rows = []
    with capture.uia_thread_context():
        for n in names:
            print(f"--- {n}", flush=True)
            try:
                r = probe(n)
            except Exception as e:
                import traceback; traceback.print_exc()
                r = {"app": n, "result": f"probe crashed: {e!r}"}
            for k, v in r.items():
                print(f"  {k}: {v}", flush=True)
            rows.append(r)
    print("\n| App | Result | Under cursor → owner | Read | Notes |\n|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['app']} | {r.get('result')} | {r.get('under_cursor')} → {r.get('owner')} | "
              f"{r.get('read_ms', '')} ms | starts “{r.get('starts', '')}”, {r.get('chars', '')} chars, "
              f"{r.get('para_rects', '')} para rects, {r.get('word_rects', '')} word rects |")


if __name__ == "__main__":
    main()


def _browser_fresh(cmd: list[str]) -> list[str]:
    """The same browser command with a unique page address, so the browser doesn't restore
    the scroll position a previous run left."""
    sep = "&" if "?" in cmd[-1] else "?"
    return cmd[:-1] + [f"{cmd[-1]}{sep}run={int(time.time() * 1000)}"]
