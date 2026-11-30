# Third-party components and licenses

PointRead is licensed under the GNU GPL v3 or later (see [LICENSE](../LICENSE)).
It builds on the components below. Licenses were read from the installed package
metadata on 30 Nov 2026; check the projects themselves for the authoritative text.

| Component | What it does here | License |
|---|---|---|
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) (weights, downloaded on first run) | The voice | Apache-2.0 |
| kokoro | Runs the voice model | Apache-2.0 |
| misaki | English/French text to phonemes | Apache-2.0 |
| espeak-ng (via espeakng-loader) | French and unknown English words | GPL-3.0-or-later |
| phonemizer-fork | espeak-ng bindings | GPL-3.0-or-later |
| PyQt6 | Tray icon, overlay | GPL-3.0-only |
| Qt 6 (PyQt6-Qt6) | Qt libraries | LGPL-3.0 |
| PyTorch | Neural network runtime | BSD-3-Clause |
| spaCy, en_core_web_sm | English tokenization for misaki | MIT |
| transformers, huggingface_hub | Model code, model download | Apache-2.0 |
| lingua-language-detector | English/French detection | Apache-2.0 |
| num2words | Numbers as words | LGPL |
| uiautomation, comtypes | Reading on-screen text (UI Automation) | Apache-2.0, MIT |
| winrt-* (pywinrt) | Windows OCR | MIT |
| pynput | Global hotkey | LGPL-3.0 |
| sounddevice, soundfile | Audio | MIT, BSD-3-Clause |
| numpy | Arrays | BSD-3-Clause and others |

## Binary builds
`scripts\build.ps1` bundles all of the above into `dist\PointRead`. Because PyQt6,
espeak-ng and phonemizer are GPL, a published build is a GPL-covered work: ship it
with the LICENSE file and point to the corresponding source (this repository at the
same tag). The voice weights are not bundled; they're downloaded from Hugging Face
on first run.
