# PointRead

[![CI](https://github.com/louatizeineb/read_aloud/actions/workflows/ci.yml/badge.svg)](https://github.com/louatizeineb/read_aloud/actions/workflows/ci.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

**Point at any text on your Windows screen, hold Ctrl, and listen.** PointRead reads it in a
natural voice, fully on your PC (no cloud, no account), and highlights each sentence and
word in place as it goes.

<!-- DEMO GIF: record ~20 s with ScreenToGif (hold Ctrl over a paragraph in Chrome, release,
     let it read with the highlight, tap Ctrl to pause), save as docs/demo.gif, then
     uncomment the next line. -->
<!-- ![PointRead reading a web page with sentence and word highlight](docs/demo.gif) -->

## Gestures

| Gesture | What happens |
|---|---|
| Hold **Ctrl** and point | The paragraph under the pointer lights up |
| Release | Reads from that paragraph to the end, highlighting each sentence and word |
| Tap **Ctrl** | While reading: pause / resume |
| Double-tap **Ctrl** | While reading: stop. Otherwise: read from the top of what's visible |
| Hold **Ctrl** and point elsewhere while reading | Jump there |
| **Play/Pause** media key | While reading: pause / resume |

Ctrl used in a shortcut (Ctrl+C, Ctrl+click…) never triggers reading. The key can be
switched to Right Ctrl or Alt in the tray menu.

## What it reads well
- **Web pages, Word, Notepad** through Windows UI Automation, with exact word positions
  ([compatibility table](docs/compat.md)). PDFs in Chrome, images of text and other apps
  with no accessible text fall back to the built-in **Windows OCR**.
- **English and French**, detected per paragraph. A French quote inside an English
  article is read in French.
- **Real-world text:** times (10:00 → "ten o'clock"), dates, units, Roman numerals
  ("World War II", "Louis XIV"), emails, file paths, "St." as Saint or Street. List
  items are read as "First, … Second, … Finally, …", and page clutter ("Share",
  "Subscribe", cookie banners) is skipped.

## Requirements
- Windows 10 or 11
- Python 3.10–3.12 (3.11 recommended); the setup script finds it
- Disk: several GB with an NVIDIA GPU (CUDA PyTorch is large), about 1.5 GB without
- An NVIDIA GPU is optional. On an RTX 4060 the voice runs about 20× faster than real
  time, and on a modern CPU about real time

## Install
Two commands in PowerShell:
```powershell
git clone https://github.com/louatizeineb/read_aloud.git; cd read_aloud
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```
`setup.ps1` creates `.venv`, installs PyTorch (the CUDA build when it finds an NVIDIA
GPU; `-Cpu` forces the CPU build), the dependencies, the spaCy English model and the
voice model (about 330 MB), then starts PointRead. A tray icon appears; when its menu
says "Ready", hold Ctrl and point at text.

Afterwards:
- Start: `.venv\Scripts\pythonw.exe -m pointread`, or tick **Start at login** in the tray menu
- Quit: tray menu → Quit, or `.venv\Scripts\python.exe -m pointread --quit`
- Settings (voice, speed, hotkey, colours, OCR): the tray menu, saved to `%APPDATA%\PointRead\settings.json`
- Logs: `%LOCALAPPDATA%\PointRead\logs\pointread.log` (start with `--debug` for more detail)

### Standalone build
`powershell -ExecutionPolicy Bypass -File scripts\build.ps1` builds `dist\PointRead\PointRead.exe`
with PyInstaller from your `.venv` (about 4.5 GB with CUDA PyTorch, about 1 GB with CPU).
The voice model is downloaded on first run, with progress in the tray tooltip. A
published build must follow the GPL; see [third-party licenses](docs/THIRD_PARTY.md).

## Voices
Choose the voice on the **Voice** page of the PointRead window (click ▶ to hear it).

- **Kokoro** (installed by `setup.ps1`): fast and light, 13 English voices + French, and a
  **Custom blend** of two voices. Speaking styles only change its pace.
- **Qwen3-TTS** (optional, NVIDIA GPU): real **speaking styles** (dreamy, sexy, serious,
  engaging, or your own instruction) and **your own voice** from a recording on the
  **My voice** page. Install it once:
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\setup_qwen.ps1
  ```
  It uses about 4.5 GB of GPU memory while loaded and reads at about 1.2× real time on an
  RTX 4060 Laptop; it unloads after 10 idle minutes (Reading page).

Each voice engine runs in its own process (`pointread/engines`): the app itself stays at
about 100 MB with no GPU use, engines with conflicting dependencies coexist, and stopping
an engine gives all of its memory back.

## How it works
1. **Capture** (`capture.py`): UI Automation finds the text under the pointer and its
   on-screen position. In Chromium browsers it reads from the whole document, not
   just one paragraph. No text there? `ocr.py` screenshots the area and runs Windows OCR.
2. **Prepare** (`text.py`, `normalize.py`): sentences, headings, list items, clutter,
   language, and text rewritten the way a person would say it.
3. **Speak** (`tts.py`, `player.py`): Kokoro-82M synthesizes a few sentences ahead of
   playback; the first sound comes about 0.1–0.5 s after you release Ctrl.
4. **Highlight** (`overlay.py`): click-through windows (one per monitor) draw the
   sentence and word, re-queried every word and at least every 250 ms, so the
   highlight follows scrolling.

## Known limitations
- English and French only.
- French word highlight uses estimated timings (Kokoro gives none for French).
- PDFs in Edge are read correctly but without highlight boxes (Edge reports no positions).
- OCR boxes come from a screenshot, so they don't follow scrolling.
- VS Code's editor only exposes text with its screen-reader mode on.
- Tested on Windows 11 at 125% scaling; other scalings and multiple monitors are handled
  in code but untested.

## Roadmap
- Mini player that floats near the text (play/pause, speed, skip)
- Browser extension for cleaner page text
- Optional local LLM "director" for novels (narrator vs character voices)
- More languages
- A smaller, signed installer (C#/.NET port with ONNX Runtime)

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md). App-compatibility reports are especially welcome.

## License
[GPL v3 or later](LICENSE). Third-party components and their licenses:
[docs/THIRD_PARTY.md](docs/THIRD_PARTY.md).
