# Devlog

## Mon 30 Nov 2026 (resuming after Day 1)
- Found that Thursday's dependency install had stopped partway: kokoro, spacy and
  transformers were missing, so the app had never run.
- `pyproject.toml`: added a build-system and `packages = ["readaloud"]` so
  `pip install -e .[dev]` works (setuptools refused because `spikes/` looked like a package).
- TTS probe on the CPU build of torch: RTF ≈ 1.0 for English and 1.8 for French. That is too slow, so
  switching to the CUDA build (cu128) for the RTX 4060.
- text.py fixes: no split after `?"` when the next word is lowercase
  (`"Where were you?" asked Maria`), and citation removal no longer leaves `Maria .`.
- CUDA torch 2.11.0+cu128 installed. RTF is now 0.03–0.05 for English and 0.20 for French on the RTX 4060.
- App smoke test: starts with no errors, and the voice is ready on cuda in 9.6 s. HTTP client loggers
  are silenced below WARNING so `--debug` stays readable.
- Not yet done: the hands-on test (hold Ctrl over a paragraph in Edge or Chrome).

### Day 2 work (same day)
- New `spikes/compat_probe.py`: opens `spikes/compat/sample.*` in each app, finds a
  marker sentence through UIA and runs the real capture path there. Results in
  `docs/compat.md`.
- **Bug fixed (capture.py):** in Chrome, Edge and Opera every paragraph has its own
  TextPattern, so reading stopped at the end of the first paragraph. `_text_pattern_ancestor` now
  prefers the outermost Document with TextPattern. Chrome and Opera now read to the end of the page.
- Works: Chrome, Opera, Word, Notepad (and Edge before/after, by the same logic). Partial: PDF in
  Edge (text but no boxes). No: PDF in Chrome, VS Code editor (needs
  screen-reader mode). Chat and mail apps are left for a manual check with `capture_probe.py`.
- `spikes/latency_probe.py`: first-sentence synthesis on the GPU is 67 ms for 6 words, 169 ms for 25 words
  and 372 ms for 55 words. Adding capture (8–80 ms), first sound stays under 600 ms. The first French sentence
  cost an extra ~590 ms to load the pipeline, so app.py now warms up French at startup.
- Watch out: Edge sometimes ignores `--user-data-dir` and opens in the running profile.

### Day 3 work (same day): highlight precision
- Display here is a single 1920×1080 monitor at **125%**, the target setting. Qt runs
  per-monitor DPI aware with scaling off, so Qt pixels = physical pixels = UIA pixels.
- `overlay.py`: one overlay window **per monitor** instead of one spanning all of them
  (a spanning window gets resized by Windows when monitors have different scaling).
  Also sets WS_EX_TRANSPARENT | NOACTIVATE | TOOLWINDOW explicitly on top of Qt's flags.
- `capture.py`: boxes are clipped to the visible document area (`clip_rects`) and are empty
  while the window is minimized. The cached text cursor now also moves backwards, so
  re-queries cost 2–7 ms instead of walking from the start of the page.
- `app.py`: sentence and word boxes are re-queried together on every word change and at least
  every 250 ms, so they follow scrolling and vanish/return with the text.
- `tts.py`: `estimate_words` spreads French audio across words by character count, skipping
  leading/trailing silence and adding time after punctuation. French now has word highlight.
- New `spikes/highlight_check.py` (Chrome and `word`): grabs the screen with the overlay
  drawn and checks pixels, focus, click-through, Alt+Tab styles, scrolling, minimizing.
  **13/13 in Chrome (3 runs) and 13/13 in Word at 125%.**
- Note: Chrome updates accessibility positions up to ~1 s after a smooth scroll; the
  250 ms re-query catches up on its own.
- Not tested: 100% / 150% scaling and a second monitor (none attached). Run
  `highlight_check.py` after changing the scaling in Settings → Display.

### Day 4 work (same day): reading quality
- Probed Kokoro's G2P first. misaki (English) already reads money, %, decimals,
  ordinals, years, decades and acronyms (NASA as a word, FBI / N.A.S.A. spelled).
  It gets times (10:00 → "ten zero zero"), ISO dates, units, Roman numerals, paths,
  "Nov", "2 March" and long ALL-CAPS names wrong. espeak (French) misreads 2e, XIXe, 9h30, 30/11/2026, °C, "Louis XIV".
- New `readaloud/normalize.py` (EN + FR) for exactly those cases, called from
  `clean_for_speech`. Context rules: "St. Paul" → Saint / "Main St." → Street,
  "Dr. Smith" → Doctor / "Elm Dr." → Drive, "a 4 kW array" → kilowatt (singular).
- `text.py` structure pass: list bullets/numbers are stripped from the highlighted
  span and read as "First, … Second, … Finally, …" (FR: Premièrement…Enfin);
  headings detected; clutter skipped (denylist, cookie banners, short lines
  repeated 3+ times). Pauses: heading 0.65 s, list item 0.35 s, paragraph 0.45 s,
  sentence 0.15 s. Checked against a real Chrome capture: Chrome does include "•" and "1.".
- Language: lingua (EN/FR, low-accuracy mode) with proper nouns and acronyms masked.
  A paragraph decides when it's clear; short lines take the next paragraph's language;
  a single sentence only switches at 90%+ confidence.
- `tests/torture.txt` (20 paragraphs: encyclopedia, novel, news, recipe, French article) +
  `spikes/torture_render.py` → `out/torture.wav` (4.4 min). The printed spoken text reads
  correctly, and a listen-through on 30 Nov found no wrong readings. Day 4 "done when" met.
- Tests: 77 passing.

### Day 5 work (same day): settings, voices, OCR fallback
- `readaloud/settings.py`: `%APPDATA%\ReadAloud\settings.json` with voice per language,
  speed, hotkey (Ctrl / Right Ctrl / Alt), highlight colours (RRGGBBAA), custom blend,
  OCR on/off. Bad values fall back to defaults, a corrupt file is moved to
  `settings.broken.json`, saves are atomic. Nothing is written until something changes.
- Tray menu rebuilt on top of it: English/French voice (clicking one plays a sample
  sentence), Custom blend (voice A, voice B, mix 25/50/75%, "Hear the blend"), Speed,
  Hotkey (switches live: `CtrlGestures.set_hotkey`), Highlight colours (Amber, Blue, Green, Pink),
  OCR toggle, Open settings file.
- Voice blend: `weight·A + (1−weight)·B` voice tensors, which Kokoro accepts directly; cached per mix.
- **Restart check:** a real `App` changed 6 settings through the tray handlers, quit;
  a second process loaded all 6, and the hotkey listener was on Right Ctrl. (APPDATA pointed at a scratch folder.)
- `readaloud/ocr.py`: GDI capture (leaves out our layered overlay) → Windows.Media.Ocr
  (`winrt-*` packages; `winsdk` is archived) → lines grouped into paragraphs → word boxes on screen.
  Mixed pages: paragraphs in the other language (EN/FR) are re-read with that engine, so
  French keeps its accents. Installed OCR languages here: ar-SA, en-US, fr-FR.
- `capture.py`: no TextPattern (or empty text) over a big area (≥200×100) → OCR; small
  controls still read their name. OCR targets get word/line boxes (`merge_line_rects`).
- `spikes/ocr_check.py`: **14/14** on a PDF in Chrome and a PNG of text. Reads from the right paragraph to the end,
  "très tôt pour éviter" intact, word box = OCR box, one box per line. read_from_point takes 200–380 ms.
- Bugs found on the way: GDI handles truncated without ctypes argtypes (64-bit);
  merging word boxes broke when word tops differed by 1 px; Chrome now titles a PDF window
  with the PDF's own title, and the window can open minimized.
- Skipped: the optional Chatterbox "storyteller" voice comparison (time-boxed extra).
- Limits: OCR boxes come from a screenshot, so they don't follow scrolling. Hover over
  an OCR-only app highlights the whole area, not the paragraph.
- Tests: 90 passing.

### Day 6 work (same day): robustness and packaging
- **Single instance:** a QLocalServer per Windows user. A second launch shows a tray
  message and exits (about 1 s). `--quit` asks the running instance to quit cleanly.
- **Start at login:** tray toggle that creates/removes a Startup-folder shortcut
  (`readaloud/startup.py`, via WScript.Shell; pythonw from source, the exe when frozen).
- **Clean quit:** `_shutdown` on `aboutToQuit` (also covers logoff) stops hooks, audio,
  timers, tray and the socket.
- **UIA watchdog:** a job past its timeout (2 s; 8 s for reads that may OCR) is abandoned,
  a new UIA thread starts, and abandoned/queued callbacks get None so no flag waits forever.
  Tested in `tests/test_watchdog.py`.
- **Exceptions:** `sys.excepthook` + `threading.excepthook` log everything. Without the hook,
  PyQt6 aborts the whole app on an exception in a slot. It caught a real bug right away
  (a missing method), logged instead of crashing.
- **Media key:** Play/Pause toggles pause while reading (not suppressed, so music players still get it).
- **First run:** missing model files are downloaded before loading, with progress in the tray
  tooltip and status line plus a balloon. Tested in the exe with an empty cache: 314 MB, ready in 47 s.
- `scripts/setup.ps1`: Python 3.10–3.12 → venv → CUDA or CPU torch (nvidia-smi) → deps →
  spaCy `en_core_web_sm` (misaki downloaded it silently before) → voice model → launch.
  Tested from scratch into a new venv: works, CUDA detected. Note: the first try failed because of the
  260-character path limit in a very long scratch folder, so the script now warns about long paths.
- `scripts/build.ps1` + `scripts/launcher.py`: PyInstaller onedir, `dist\ReadAloud\ReadAloud.exe`,
  4.5 GB with CUDA torch. The launcher redirects stdout/stderr (None in a windowed build).
  The exe starts, speaks on CUDA, handles the second launch and `--quit`, and has an empty error log.
  The very first launch took 78 s (DLL scanning); later ones load torch in ~4 s.
- Since the build: `hf_xet` added to the bundle (the exe fell back to plain HTTP), the
  symlink warning silenced, and `$args` renamed in build.ps1. **Not rebuilt since.**
- Not done: testing on a fresh Windows user account (needs an account created by you).
- Tests: 93 passing.

### Day 7 (same day): release
- **Name: PointRead** (free on PyPI; 8 GitHub repos use the name). "Read Aloud" clashed with
  Edge's built-in feature and a popular Chrome extension. Package `readaloud` → `pointread`,
  folders `%APPDATA%\PointRead` / `%LOCALAPPDATA%\PointRead`, exe `PointRead.exe`.
  Trademark search not done (EUIPO/USPTO).
- **License: GPL-3.0-or-later.** Audit from package metadata: PyQt6 GPL-3.0-only,
  espeak-ng and phonemizer GPL-3.0+, the rest permissive or LGPL (`docs/THIRD_PARTY.md`).
  LICENSE is the verbatim GPL-3.0 text shipped with PyQt6.
- README rewritten (gestures, what it reads, install, voices, how it works,
  limitations, roadmap); CONTRIBUTING.md; release notes in `docs/release-notes/v0.1.0.md`.
- CI: `.github/workflows/ci.yml` (first run on GitHub: success), pytest on windows-latest for Python 3.10/3.11/3.12 with
  only the light dependencies (no torch/Kokoro). The same recipe passed 93/93 locally in a fresh venv.
- Git: repo initialised, one commit (the earlier days had no repo), annotated tag
  `v0.1.0`; pushed to github.com/louatizeineb/read_aloud. Commits use the GitHub noreply address.
- Left for the owner: demo GIF (placeholder in the README), publishing the GitHub
  Release from the tag, posting on r/software, r/accessibility and Show HN.

## After v0.1.0: first hands-on feedback
- **Reading started at the top of the page.** `read_from_point` expanded the pointer to the
  app's own "paragraph" unit, which Edge's PDF viewer and many div-based web pages make huge.
  New `capture.sentence_at`: read about 1,500 characters before and 800 after the pointer, find the
  sentence with our own splitter, and start there. The hover highlight now shows that sentence.
  The OCR path does the same (`ocr_sentence_start`).
- **Pause at every line end.** Apps that hand over visual lines (PDF viewers) put a line
  break mid-sentence, and each one ended a sentence (+0.45 s, sometimes treated as a "heading").
  New `text.logical_blocks` joins soft breaks. A break stays hard after . ! ? : ;, before a bullet,
  at a blank line, and after a short line.
- `spikes/start_check.py`: 8/8 twice (Chrome with nested divs, Word, hard-wrapped Notepad).
  highlight_check 13/13, 96 unit tests.
- **Highlight misaligned in browsers.** `spikes/drift_check.py` compares boxes with each Chrome
  text element's own short range (whole-document FindText was a bad reference: it drifts
  itself, ~100 px by the end of a short page, so an earlier fix built on it was reverted).
  Result: counting characters is exact on a static page, but text inserted *between* the reading start
  and the current word (ads, lazy content) shifts later boxes: 3 of 14 off. Now each position is
  **counted, then checked**: read the characters actually there; on a mismatch, find the expected text
  nearby and remember the correction. Result: 0 of 14 off (mid-text insertion and top insertion).
  Also dropped the 1 px slivers a range starting at a `<br>` reports at the previous line's end.
- **Highlight stayed over other tabs and apps.** A background Chrome tab keeps reporting boxes
  (at wrong positions) and doesn't flag itself off-screen. Now `Target.is_shown` hit-tests the
  box centre and requires it to belong to the document being read (catches other tabs and covering
  windows), and `tick()` hides the highlight within 30 ms when the window isn't in front.
  highlight_check: 18/18 in Chrome (new: another tab, closing it, covered by Notepad), 16/16 in Word.
- Not tested: Edge (it opens in the user's own profile), real ad-heavy sites, Bluetooth audio latency.

## Issue #1: voice engines in their own process
- `pointread/engines/`: framed protocol over the child's stdin/stdout (`protocol.py`), an
  engine host (`python -m pointread.engines.host <engine>`), Kokoro and Qwen3-TTS adapters,
  a model-free fake engine for tests, `EngineClient` (start, stream, cancel, crash detection,
  restart on demand, kill the whole process tree if hung) and `EngineManager` (one engine at a
  time, idle unload, fallback to Kokoro). `scripts/setup_qwen.ps1` builds Qwen's environment
  with the version pins found while benchmarking.
- The window: engine choice (Qwen enabled when installed), Qwen voice (built-in speakers +
  your recordings), honest notes per engine, idle-unload settings on the Reading page.
- **Measured** (`spikes/engine_check.py`, RTX 4060 Laptop):
  - app process **97–107 MB**, no PyTorch (it was 2.3 GB with Kokoro inside);
  - Kokoro engine process 2.07 GB RAM; first audio 0.20–0.21 s;
  - Qwen engine process 1.9 GB RAM + 4.5 GB GPU; load 19–29 s; first audio **0.91 s for the
    first request after loading, then 0.44–0.46 s**, about 1.5× real time when it has the GPU
    alone (`EngineClient` direct, 5 requests);
  - switching engines live: the old engine process exits;
  - idle unload: Qwen process stopped, **GPU memory back to 0 MB**; the next reading reloads it.
- Found on the way:
  - A run where the user's own PointRead had a second Qwen engine loaded gave 4–40 s to
    first audio: two 4.5 GB engines on an 8 GB GPU spill into system RAM. Qwen now refuses
    to load with less than 4.8 GB free and the app falls back to Kokoro with a clear message.
  - A venv's python.exe is a launcher: killing it orphaned the real engine, so the whole
    process tree is now killed.
  - An engine exits quietly when the app is gone, instead of logging tracebacks.
  - The real `App` wasn't covered by any test (a leftover signal hookup broke startup), so
    there's now an app smoke test.
- Tests: 118, including 12 engine-process tests with the fake engine.

## Issue #2: Qwen live reading
- **First request after loading** was 0.83 s instead of 0.44 s (one-time setup on the first
  real generation). The engine now does one short generation while loading: 0.44 s from the
  first request (`spikes/bench/qwen_tuning.py`, 4 requests each way).
- **Pace with Qwen:** it has no speed control, but pace words in the instruction steer it.
  Medians of 5: "very slowly" 1.35× longer, "slowly" 1.12×, "quickly" 0.96×, "very quickly" 0.88×.
  The slider maps to those steps for built-in speakers; the window says it's approximate,
  and that it doesn't affect cloned voices (which take no instruction).
- **Word highlight with Qwen** (no timestamps):
  - While a sentence streams, words are placed from a speaking rate learned per voice and style.
  - Once the sentence is complete, its timings are recomputed from the real audio (length,
    speech bounds, pauses at punctuation) and written into the chunks already queued.
  - Accuracy against Kokoro's true word timings (25 sentences, 354 words): median word-start
    error 0.18 s (90th pct 0.54 s) from the finished audio, against 0.33 s (1.34 s) for the rate guess.
  - Qwen generates ahead of playback, so 35 of 37 sentences got the refined timings before
    being heard (the first one or two keep the rate guess).
- **Gaps** are now counted by the player (audio callbacks that run dry mid-reading) and
  logged per reading.
- **#2's bar** (`spikes/qwen_long_read.py`, RTX 4060 Laptop, engaging style, Serena):
  first audio 0.57 s; 74 sentences / 8.2 min of audio with **0 gaps**; engine first chunk per
  sentence median 0.48 s, max 0.88 s. A second, 37-sentence run: 0.57 s, 0 gaps.
- Not covered here: reading live with your own cloned voice (the 0.6B Base model) belongs to #4.
- Tests: 124.

## Issue #3: speaking styles that change the tone
- **Measured first** (`spikes/bench/style_matrix.py`: 2 speakers × styles × intensities, 3 takes,
  acoustic features). The old long English instructions barely moved Serena (dreamy and sexy
  within take-to-take noise, ~10-15% changes); Ryan followed them much more. The
  "Subtly…/Strongly…" prefixes changed nothing consistently.
- **Four wordings compared per style** (`style_variants.py`): long English, short English,
  Chinese (Qwen's own example format), and Chinese with 特别/非常. Scored by distance from
  neutral in take-to-take spreads. Chinese "very" won dreamy, sexy and engaging (worst speaker
  2.1-2.8 → 3.6-4.9); the long English sentence stayed best for serious.
- **Final check** (`style_final.py`, both speakers, English and French, 3 takes): every style is
  **clearly different from neutral in all 16 cases** (distance 2.6-6.2).
- **Intensity doesn't hold up with Qwen:** milder wordings were milder in only 11 of 16 cases.
  Qwen always uses the strong wording, and the slider is off for Qwen (still used for Kokoro's pace).
- **Pace with Qwen** (`pace_chinese.py`): works in the Neutral style, Chinese words a bit better
  (1.32× / 0.87×). With a style it's mostly ignored (0.89-1.10×), and the window says so.
  A real speed control for Qwen would need time-stretching: follow-up.
- **Speaker per style** (`style_speakers` setting, Style page): e.g. Ryan for serious, Serena for
  dreamy; built-in Qwen voices only; your own voice is never overridden.
- Listening check (`out/bench/style_final/index.html`): the user confirmed the styles sound right and the accents are unaffected.
- Tests: 125.

## Reading past code, tables and chat clutter; units and symbols (1 Dec)
- **Reported:** reading stopped at a code block in the Claude app ("...logs go" and nothing
  after), "45 W" was read as "W", times were read wrong.
- **Why it stopped:** the captured text carried code lines, table cells and the chat app's own
  buttons ("Copy", "Fork from here", "3 hours ago", "Ran 2 commands"), and one sentence the
  engine choked on ended the whole reading.
- **Now:** every line gets a kind (text, code, table, clutter). Code and table runs become one
  block, played as a single soft tick; clutter is dropped; prose around them is never joined
  with them. Commands (`python ...`, `notepad $env:...`, PowerShell Verb-Noun), paths and the
  line after a code line with `$`, `=`, `--flag` count as code.
- **App structure:** tables come from UI Automation (Chromium exposes `<table>` as a Table
  element), worked around a uiautomation bug in `RangeFromChild`. Chrome does not expose
  `<pre><code>` as "code" elements, so code blocks rely on the text rules (they catch them).
- **Engine errors:** a failing sentence is logged and skipped; three in a row stop the reading.
- **Normalizer (EN/FR):** units (W, min, h, fps, px, dB, Mbps...), ranges ("2-4" → "2 to 4",
  "à" in French), symbols (×, ≈, ~, →, ±, ≥, ≤), seconds ("12 s", decades kept: "1990s"),
  Windows paths and env vars read as their last name ("...\logs" → "logs").
- **Checked:** Chrome page with prose, code, a table, code, prose: both paragraphs after the
  blocks are read ("It runs at 45 watts for 12 seconds."); the Claude window text plan skips the
  interface and reads units right.
- **Known limit:** the Claude app renders only part of a long chat ("Load later messages"), so
  reading ends where the rendered text ends.
- Also in this change (Qwen latency work, continuing): models load offline when cached
  (20.5 s → 15.8 s), engine processes run at above-normal priority. `spikes/qwen_stress.py`:
  1.65× real time normally, 1.60× under CPU load, 1.10× under GPU load, 0 gaps each.
- Tests: 151.

## Qwen: fewer cold starts, steadier playback, slowness warnings (1 Dec)
- **Where the latency came from:** a cold start (~16 s: process, torch, weights, CUDA graphs)
  after every 10 idle minutes, and a 45 W laptop GPU with little headroom: Qwen runs at
  1.4-1.65x real time alone, 1.1x next to a moderate GPU load, 0.76x next to a heavy one.
  A busy CPU barely matters (1.60x).
- **Kokoro as a bridge while Qwen loads: measured and dropped.** Kokoro on the CPU takes 12 s
  to load (about as long as Qwen) and 1.7 GB of RAM to keep on standby. It would only help if
  kept running all the time, at that cost.
- **Idle unload 10 → 30 minutes** by default (settings version 2; a saved 10 becomes 30, any
  other value is kept). 0 still means never.
- **Rebuffer after a gap:** when playback runs dry mid-reading, it waits for 0.8 s of audio
  before going on. `spikes/qwen_stress.py` (same chunks, both modes): heavy GPU load
  166 gaps → 37, same total pause; normal and moderate load 0 gaps either way.
- **Warnings, once per run:** on battery when a Qwen reading starts; and when Qwen's median
  speed over recent sentences is under 1.15x *and* pauses have been heard (says why: battery or
  another GPU app, and suggests Kokoro). Battery state from GetSystemPowerStatus (`power.py`).
- Tests: 154.

## Highlight that follows the reading (1 Dec)
- **Reported:** the highlight drifted a little more with every sentence until it was on a
  paragraph not being read; asked for: scroll by itself at the end of the page, vanish while
  the user scrolls and come back at the reading, pause when the window is minimized and go on
  when it's restored.
- **The drift:** `spikes/book_align.py` (a 30,000-character chapter, every sentence checked).
  Chrome web page 575/575 right, but **Chrome's PDF viewer 291/356 wrong**: it gives "\r\n" at
  the end of every visual line yet moves its cursor over it in one step, so each line pushed
  the highlight one character further. The existing check could only fix ±2 characters.
  Now each target measures once how its app counts "\r\n" and converts offsets to cursor
  steps: PDF in Chrome 356/356, Edge PDF 244/244, Chrome page 575/575; 3 ms per sentence
  (was 81 ms with the corrections).
- **Following** (`follow.py`, fed by every highlight refresh, now every 0.15 s):
  - the sentence's box moving without us scrolling (or leaving the view between two looks)
    = the user scrolling: highlight hidden until the page is still for 0.45 s;
  - the user stopped with the reading out of view: stay hidden, never pull the page back;
    follow again as soon as the reading is even partly in view, or after 6 s left alone;
  - otherwise a sentence running past the bottom turns the page.
- **How to scroll:** Chrome's `TextRange.ScrollIntoView` moves the page but then reports no
  boxes for any text until a real wheel scroll (and doesn't move at all for text far below).
  The document's ScrollPattern page down / page up keeps boxes valid and turns the page like a
  reader: the bottom line ends near the top. Apps without one get ScrollIntoView. Text Chrome
  gives no box for is placed above/below with the visible ranges (raw `CompareEndpoints`: the
  uiautomation wrapper passes the wrong object, like `RangeFromChild`).
- **Minimized:** reading pauses, and resumes on restore (unless you had paused it yourself).
- `spikes/follow_check.py` (Chrome): 60/60 sentences highlighted with the page turning by
  itself, hidden during a wheel scroll and not pulled back, back on return, minimized → no boxes.
- Tests: 166.

## Page furniture, numbered rules, written forms (1 Dec)
- **Reported:** page numbers, headers and footers were read; "1. Form the possessive singular
  of nouns with ’s" was read "First, form … nouns withs".
- **Page furniture** (`text.page_furniture`, `mask_page_furniture`): what Chrome's PDF viewer
  really gives (`spikes/book_align.py chrome pdf headers dump`) is the header and footer as
  lines between two pages' text ("12/1/26, 4:50 PM Book check", "file:///…/book.html 1/17").
  Blanked (same length, so highlight offsets hold): lone page numbers in paged text ("12",
  "Page 3", "3 of 20", "- 7 -", "xii"), and short lines repeated far apart whose numbers change
  (a counter) or, in paged text, that aren't sentences. Paged = Chrome's PDF line breaks
  ("\r\r\n") or rising page numbers. "Chapter 1/2/3…" are kept. The gap left becomes one line
  break, so a sentence cut by a page break is joined back.
- **Wrapped dash:** a PDF line starting with "— not right away" after an unfinished line
  continues the sentence (it was taken for a bullet list item).
- **Numbered items** are read with their number ("1. Form…"), not "First, …" (bullets keep
  First/Second/Finally).
- **Written forms** (probed with misaki + its espeak fallback, as the app runs it): a lone
  "’s" → "apostrophe s", "s’" → "s apostrophe" (real possessives untouched); pp./p./Fig./Ch./
  Vol./Eq./approx./cf./et al./Jr.; ≠ and =; x², 10³, 2⁸; m², ft³; footnote marks (word¹)
  dropped; C#; #1; "5 ft 2 in". French: p./pp./fig./chap./vol./env./cf./n°/§, ≠, =, ², ½.
  Lines in capitals are read as words ("ELEMENTARY RULES OF USAGE" had "O F"), Roman numerals kept.
  Already fine with the fallback: et cetera, Ltd, ½, §, °C, Henry VIII, U.S., Ph.D.
- Tests: 171.
