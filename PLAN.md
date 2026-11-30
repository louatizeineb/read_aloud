# One-week plan: from prototype to open-source release

**Goal for the week:** by Wednesday 2 December, Read Aloud works reliably on this PC
(Windows 11, RTX 4060) in the apps you actually use, and the GitHub repo is ready to
make public: README with a demo GIF, license, one-command setup, tests passing in CI.

**Out of scope this week** (see "After the week"): LLM "director", voice cloning,
fine-tuning, a C# rewrite, a signed installer.

Rule for every day: finish with `pytest` green, a short entry in `docs/devlog.md`,
and one git commit per working feature.

---

## Day 1 · Thu 26 Nov: foundations ✅ (done in this session)
- [x] Project folder, Python 3.11 venv, dependencies
- [x] `text.py`: sentence splitting with offsets, cleanup, EN/FR guess + tests
- [x] `capture.py`: UI Automation text under the cursor, paragraph, document to end
- [x] `tts.py`: Kokoro-82M, English + French, word timings
- [x] `player.py`: gapless playback, pause/resume, position, end chime
- [x] `hotkey.py`: Ctrl hold / tap / double-tap, cancelled by Ctrl+C etc.
- [x] `overlay.py` + `app.py`: hover, sentence and word highlight, tray menu
- [x] Spikes: `spikes/capture_probe.py`, `spikes/tts_probe.py`
- [ ] **You, tonight:** run `python -m readaloud` and use it on 3 web pages

**Done when:** holding Ctrl over a paragraph in Edge or Chrome and releasing reads it aloud.

## Day 2 · Fri 27 Nov: app coverage and speed
- Run `spikes/capture_probe.py` in every app you use. Record the results in
  `docs/compat.md` (app → works / partial / no, plus notes): Chrome, Edge,
  Firefox, Word, a PDF in Edge, Acrobat or SumatraPDF, Notepad, VS Code,
  Discord/Slack, Outlook, Kindle.
- Firefox: check if UIA TextPattern works. If not, note it for the OCR fallback (Day 5).
- Switch PyTorch to the CUDA build and measure the real-time factor (RTF: synthesis
  time ÷ audio length; aim for well below 0.3 on the GPU so speech never stalls):
  `pip install torch --index-url https://download.pytorch.org/whl/cu124 --force-reinstall`
- Measure time to first sound after release (aim for under 600 ms). If it's slow,
  synthesize only the first clause of the first sentence, then continue.
- Fix the top three bugs you hit on Day 1.

**Done when:** `docs/compat.md` lists 10+ apps and first sound arrives in under 600 ms.

## Day 3 · Sat 28 Nov: highlight precision
- Check the overlay at 100%, 125% and 150% display scaling, and on a second monitor.
  Fix any rectangle offsets.
- Word highlight: verify the timings line up. For French (no timings from Kokoro),
  spread the sentence duration across words by character count as a first pass.
- Scrolling: re-query rectangles on every word, so the highlight disappears when the
  text scrolls off-screen and comes back when it scrolls back.
- Make sure the overlay never steals focus or clicks, never shows in Alt+Tab, and
  hides itself when the target window is minimized.
- Performance: if `rects()` is slow in Chrome on long pages, cache sentence ranges.

**Done when:** in Chrome and Word, the highlight stays on the right word at 125%
scaling while you scroll up and down during reading.

## Day 4 · Sun 29 Nov: reading quality
- Text cleanup rules: numbers, dates, times, money, units, ordinals, Roman
  numerals in headings, acronyms (NASA vs N.A.S.A.), emails, file paths.
  Add a test for each rule.
- Skip page clutter: cookie banners, "Share", "Subscribe", nav menus. Start with a
  denylist of short lines that appear repeatedly.
- Pacing: longer pause after headings and list items; read list bullets as
  "First, …".
- Language: replace the stopword guess with `lingua-language-detector` (EN/FR only,
  low accuracy mode), and keep proper nouns from flipping the language.
- Build a 20-paragraph "torture test" text file (Wikipedia, a novel, a news
  article, a recipe, a French article) and listen to it end to end.

**Done when:** the torture test plays without a single obviously wrong reading.

## Day 5 · Mon 30 Nov: voices, settings, OCR fallback
- Settings file at `%APPDATA%\ReadAloud\settings.json`: voice per language, speed,
  hotkey (Ctrl, Alt or Right-Ctrl), highlight colours. The tray menu writes to it.
- Voice preview in the tray: clicking a voice plays a short sample sentence.
- Voice blending (Kokoro lets you average two voices): give it a "custom" slot.
- OCR fallback for apps without UIA text (Kindle, images, some PDF viewers):
  `winsdk` → `Windows.Media.Ocr` on a screenshot of the window, with word boxes
  for the highlight.
- Optional, time-boxed to 2 hours: try Chatterbox for an expressive "storyteller"
  voice and compare it with Kokoro.

**Done when:** Kindle for PC or an image of text can be read via OCR, and the settings
survive a restart.

## Day 6 · Tue 1 Dec: robustness and packaging
- Single instance (a second launch just shows a tray message), start-at-login toggle
  (Startup shortcut), a clean quit.
- Crash safety: wrap every UIA call (done), restart the UIA worker if it hangs for
  more than 2 seconds, and log every unhandled exception.
- Media keys: Play/Pause pauses reading.
- Build a standalone folder with PyInstaller (`scripts/build.ps1`). Test it on a fresh
  Windows user account. Download the model on first run with a progress tooltip.
- `scripts/setup.ps1`: one command that creates the venv, installs CUDA or CPU torch
  depending on the GPU, and pre-downloads the model.

**Done when:** a new Windows user can go from `git clone` to hearing speech with
two commands.

## Day 7 · Wed 2 Dec: open-source release
- Pick the final name (check it's free on GitHub and PyPI, and not a trademark).
- `README.md`: a 20-second demo GIF (ScreenToGif), gestures table, requirements,
  install, known limitations, roadmap. `LICENSE` (MIT), `CONTRIBUTING.md`,
  `docs/compat.md`.
- **License audit** (important):
  - Kokoro weights: Apache-2.0, fine to ship.
  - `misaki` / `espeak-ng` (used for French and unknown English words): espeak-ng is
    **GPL-3.0**. Fine for a source-only repo. If you ship a bundled .exe that includes
    it, the bundle must comply with the GPL, or you need to swap the French G2P
    (the step that turns spelling into pronunciation).
  - PyQt6 is GPL-3.0 too. Either license your app GPL-3.0, or switch to PySide6
    (LGPL) before the release. Decide this today.
- GitHub Actions CI: run `pytest` on `windows-latest`.
- Tag `v0.1.0`, write release notes and publish. Share it on r/software,
  r/accessibility and Hacker News "Show HN".

**Done when:** the public repo has a green CI badge, a demo GIF, and a v0.1.0 release.

---

## After the week (backlog)
1. **LLM "director"** (optional): a local Qwen or Gemma model via Ollama takes a
   paragraph and returns `{speaker, emotion, emphasis, pause}` as JSON. Use it for
   novels (narrator vs character voices) and for skipping clutter. Prompt it; don't
   fine-tune it.
2. **Your own voice:** record about 1 hour of clean speech, transcribe it with Whisper,
   and fine-tune Piper or StyleTTS2 (or clone zero-shot with F5-TTS or Chatterbox).
   Only clone voices you have consent to use.
3. **Mini-player pill** that floats near the text: play/pause, speed, skip sentence.
4. **Browser extension** for cleaner page text (reader-mode extraction) and exact
   word positions.
5. **Port the core to C#/.NET** (FlaUI + ONNX Runtime with DirectML): faster
   startup, smaller download, a proper signed MSIX installer.
