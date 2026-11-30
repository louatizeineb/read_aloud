# Contributing to PointRead

Thanks for helping! Bug reports, app-compatibility results and pull requests are all welcome.

## Set up
```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -NoLaunch
.venv\Scripts\python -m pytest
```
Run the app from source with `.venv\Scripts\python -m pointread --debug` (logs go to
`%LOCALAPPDATA%\PointRead\logs\pointread.log`). `python -m pointread --quit` stops a running copy.

## Where things are
| Path | What |
|---|---|
| `pointread/app.py` | Tray, gestures, reading loop, highlight refresh, single instance, watchdog |
| `pointread/capture.py` | UI Automation: text and boxes under the pointer; OCR fallback |
| `pointread/ocr.py` | Windows OCR: capture, paragraphs, word boxes |
| `pointread/text.py` | Sentence splitting, headings, lists, clutter, language |
| `pointread/normalize.py` | Times, dates, units, Roman numerals… as spoken words (EN/FR) |
| `pointread/tts.py` | Kokoro voices, blends, word timings, first-run download |
| `pointread/overlay.py` | Click-through highlight windows (one per monitor) |
| `spikes/` | Hands-on checks that drive real apps (see below) |
| `docs/compat.md` | Which apps work, and how well |

## Checks that drive real apps
These open windows on your screen; don't touch the mouse while they run.
- `spikes\compat_probe.py [app…]`: can we read and highlight text in each app?
- `spikes\highlight_check.py [word]`: are the boxes on the right pixels, do they follow scrolling?
- `spikes\ocr_check.py`: the OCR fallback on a PDF and an image
- `spikes\torture_render.py`: how the reading-quality test text will be spoken
- `spikes\capture_probe.py`: hover anywhere and see what UI Automation exposes

## Reporting an app that doesn't work
Run `spikes\capture_probe.py`, hover over the text for a few seconds, and paste the
output (minus anything private) into an issue, with the app name and version.

## Pull requests
- Keep `pytest` green and add a test for new text rules (`tests/test_normalize.py` has one per rule).
- One feature per pull request; explain what you checked by hand.
- By contributing you agree that your contribution is licensed under the GPL v3 or later.
