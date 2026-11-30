# App compatibility

How well PointRead can read and highlight text in each app. Measured with
`spikes/compat_probe.py`, which opens `spikes/compat/sample.*`, finds the sentence
"The marmalade lighthouse…" and runs the real capture path (`paragraph_at`,
`read_from_point`, `Target.rects`) at that spot on screen.

**Works** = reads from the paragraph under the pointer to the end of the document,
with paragraph and word highlight boxes. **Partial** = reads, but something is
missing. **No** = nothing useful to read.

Tested 30 Nov 2026 · Windows 11 (French UI) · 100% scaling · after the
Chromium fix in `capture._text_pattern_ancestor`.

| App | Status | Read time | Notes |
|---|---|---|---|
| Chrome (web page) | ✅ Works | 8 ms | Each paragraph is its own TextPattern element; reading now uses the outer Document. |
| Opera (web page) | ✅ Works | 17 ms | Same as Chrome (Chromium). |
| Edge (web page) | ✅ Expected to work | 13 ms | Before the fix it read the right paragraph but stopped at its end, like Chrome and Opera. Not re-run after the fix (see the note below). |
| Word (.rtf, compatibility mode) | ✅ Works | 25 ms | EditControl with full TextPattern. |
| Notepad (Windows 11) | ✅ Works | 80 ms | |
| PDF in Edge | 🟡 Partial | 15 ms | Reads the right text to the end, but returns **no bounding boxes**, so nothing is highlighted. |
| PDF in Chrome | ✅ Works (OCR) | ~240 ms | No text through TextPattern, so the OCR fallback reads it: right paragraph, accents kept, word boxes (`spikes/ocr_check.py`). Boxes don't follow scrolling. |
| Image of text (in Chrome) | ✅ Works (OCR) | ~300 ms | Empty TextPattern, so it falls back to OCR. |
| VS Code (editor) | ❌ No (by default) | – | The Monaco editor only exposes text when screen-reader mode is on (`"editor.accessibilitySupport": "on"`). Retest with it on. |
| Firefox | – | – | Not installed. |
| Kindle for PC | – | – | Not installed. Should go through the OCR fallback (big pane, no text). |
| Acrobat / SumatraPDF | – | – | Not installed. |
| Slack | – | – | Not installed. |

## Still to test by hand
These apps show private content (chats, mail), so the automated probe skips them. Run
`.venv\Scripts\python spikes\capture_probe.py`, hover over a message for a couple
of seconds in each app, and fill in the table.

| App | Status | Notes |
|---|---|---|
| Outlook (classic) | | |
| Outlook (new, `olk`) | | WebView2, so probably like Edge |
| Teams | | WebView2 |
| Discord | | Electron (Chromium) |
| WhatsApp | | |
| Notion | | Electron (Chromium) |
| Word (.docx, normal mode) | | Tested only as .rtf |

## Notes
- The Edge web page and the Edge PDF were opened in a separate throwaway profile, but
  twice Edge handed the window to the instance already running (the title said "Personal").
  Close Edge before running `compat_probe.py edge`.
- One-off COM errors (`Catastrophic failure`, `An event was unable to invoke any
  of the subscribers`) came up while windows were loading. capture.py catches them
  inside `read_from_point`, but app.py should retry once (Day 6: robustness).
- Highlight precision at 125%: Chrome and Word pass `spikes/highlight_check.py` (13/13). 100%, 150% and a second monitor are not tested yet.
