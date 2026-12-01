"""Bench for issue #3: do the speaking styles really change the voice?

Renders every style x intensity with Qwen3-TTS 1.7B CustomVoice (2 speakers,
3 takes each because generation samples), measures each clip, and writes
out/bench/styles/index.html for listening plus report.json.

Measures (speech part only, silence at the ends trimmed):
    rate      characters per second            (pace)
    pitch     median F0 in Hz                  (low / high voice)
    range     F0 spread in semitones           (flat / expressive)
    loud      RMS level of voiced frames, dB   (soft / projected)
    pauses    share of near-silent frames      (flowing / halting)
    bright    median spectral centroid, Hz     (breathy-dark / bright)

    out\\bench\\fastqwen\\Scripts\\python spikes\\bench\\style_matrix.py
"""
import html
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import librosa  # noqa: E402
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from faster_qwen3_tts import FasterQwen3TTS  # noqa: E402

from pointread.styles import INSTRUCT, instruction  # noqa: E402

OUT = ROOT / "out" / "bench" / "styles"
OUT.mkdir(parents=True, exist_ok=True)
SR = 24000
TAKES = 3
SPEAKERS = ["Serena", "Ryan"]
STYLES = ["neutral", "dreamy", "sexy", "serious", "engaging"]
INTENSITIES = [0.2, 0.5, 0.9]
TEXTS = {
    "en": ("English", "The old keeper climbed the stairs every evening, counted the ships that came home, "
                      "and wrote their names in a small blue notebook."),
    "fr": ("French", "Le lendemain, elle est partie très tôt pour éviter la pluie, et personne ne l'a vue "
                     "quitter le village."),
}


def features(audio: np.ndarray, text: str) -> dict:
    a = np.asarray(audio, dtype=np.float32)
    trimmed, _ = librosa.effects.trim(a, top_db=35)
    dur = len(trimmed) / SR
    f0, voiced, _ = librosa.pyin(trimmed, fmin=60, fmax=450, sr=SR, frame_length=1024)
    f0 = f0[voiced & ~np.isnan(f0)]
    rms = librosa.feature.rms(y=trimmed, frame_length=1024, hop_length=256)[0]
    db = 20 * np.log10(rms + 1e-9)
    cen = librosa.feature.spectral_centroid(y=trimmed, sr=SR, n_fft=1024, hop_length=256)[0]
    return {
        "rate": len(text) / max(dur, 0.1),
        "pitch": float(np.median(f0)) if len(f0) else 0.0,
        "range": float(np.std(12 * np.log2(f0 / np.median(f0)))) if len(f0) > 10 else 0.0,
        "loud": float(np.mean(db[db > np.max(db) - 30])),
        "pauses": float(np.mean(db < np.max(db) - 35)),
        "bright": float(np.median(cen[db > np.max(db) - 30])),
        "dur": dur,
    }


def main():
    model = FasterQwen3TTS.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice")
    model.warmup()
    for _ in model.generate_custom_voice_streaming(text="Ready.", speaker="Serena", language="English"):
        pass
    rows, t0 = [], time.time()
    jobs = []
    for spk in SPEAKERS:
        for style in STYLES:
            for inten in ([0.5] if style == "neutral" else INTENSITIES):
                for lang in ("en", "fr"):
                    if lang == "fr" and inten != 0.5:
                        continue                     # French: middle intensity only
                    jobs.append((spk, style, inten, lang))
    print(f"{len(jobs)} settings x {TAKES} takes", flush=True)
    for n, (spk, style, inten, lang) in enumerate(jobs, 1):
        lname, text = TEXTS[lang]
        ins = instruction(style, inten)
        for take in range(TAKES):
            chunks = [np.asarray(a).reshape(-1) for a, sr, _ in model.generate_custom_voice_streaming(
                text=text, speaker=spk, language=lname, instruct=ins or None, chunk_size=8)]
            audio = np.concatenate(chunks)
            name = f"{spk}_{style}_{int(inten * 10)}_{lang}_t{take}.wav"
            sf.write(OUT / name, audio, SR)
            rows.append({"speaker": spk, "style": style, "intensity": inten, "lang": lang, "take": take,
                         "file": name, "instruct": ins, **features(audio, text)})
        print(f"  {n}/{len(jobs)} {spk} {style} {inten} {lang}  ({time.time() - t0:.0f} s)", flush=True)
    (OUT / "report.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    analyze(rows)
    page(rows)


FEATS = ["rate", "pitch", "range", "loud", "pauses", "bright"]
UNITS = {"rate": "ch/s", "pitch": "Hz", "range": "st", "loud": "dB", "pauses": "", "bright": "Hz"}


def stats(rows, **kw):
    sel = [r for r in rows if all(r[k] == v for k, v in kw.items())]
    return {f: (statistics.mean(r[f] for r in sel), statistics.pstdev([r[f] for r in sel])) for f in FEATS}, len(sel)


def analyze(rows):
    """Per speaker: each style vs neutral. A feature counts as a clear change when the
    difference of means exceeds 2x the larger take-to-take spread (and isn't tiny)."""
    out = []
    for spk in SPEAKERS:
        for lang in ("en", "fr"):
            base, nb = stats(rows, speaker=spk, style="neutral", lang=lang)
            if not nb:
                continue
            print(f"\n{spk} / {lang}: neutral = " + ", ".join(f"{f} {base[f][0]:.1f}" for f in FEATS))
            for style in STYLES[1:]:
                for inten in (INTENSITIES if lang == "en" else [0.5]):
                    st, ns = stats(rows, speaker=spk, style=style, intensity=inten, lang=lang)
                    if not ns:
                        continue
                    clear = []
                    for f in FEATS:
                        d = st[f][0] - base[f][0]
                        noise = max(st[f][1], base[f][1], 1e-6)
                        floor = {"rate": 0.6, "pitch": 6, "range": 0.3, "loud": 1.0, "pauses": 0.03, "bright": 80}[f]
                        if abs(d) > 2 * noise and abs(d) > floor:
                            clear.append(f"{f} {d:+.1f}{UNITS[f]}")
                    out.append({"speaker": spk, "lang": lang, "style": style, "intensity": inten, "clear": clear})
                    print(f"  {style:9s} {inten:.1f}: " + (", ".join(clear) if clear else "NO CLEAR CHANGE"))
    (OUT / "analysis.json").write_text(json.dumps(out, indent=2), encoding="utf-8")


def page(rows):
    parts = ["<!doctype html><meta charset=utf-8><title>PointRead: speaking styles</title>"
             "<style>body{font:15px system-ui;max-width:1300px;margin:2rem auto;padding:0 1rem}"
             "table{border-collapse:collapse;width:100%}td,th{border:1px solid #8884;padding:.4rem;vertical-align:top}"
             "audio{width:190px;height:30px}.m{color:#888;font-size:12px}</style>"
             "<h1>Speaking styles (Qwen3-TTS 1.7B CustomVoice)</h1>"
             "<p class=m>First take of each setting. Intensity 0.2 = subtle, 0.5 = normal, 0.9 = strong.</p>"]
    for spk in SPEAKERS:
        parts.append(f"<h2>{spk}</h2><table><tr><th>Style</th>" +
                     "".join(f"<th>English {i}</th>" for i in INTENSITIES) + "<th>French 0.5</th></tr>")
        for style in STYLES:
            cells = []
            for inten, lang in [(i, "en") for i in INTENSITIES] + [(0.5, "fr")]:
                r = next((r for r in rows if r["speaker"] == spk and r["style"] == style and r["lang"] == lang
                          and r["intensity"] == (0.5 if style == "neutral" else inten) and r["take"] == 0), None)
                if r and not (style == "neutral" and lang == "en" and inten != 0.5):
                    cells.append(f"<td><audio controls preload=none src='{r['file']}'></audio>"
                                 f"<div class=m>{r['rate']:.1f} ch/s · {r['pitch']:.0f} Hz · range {r['range']:.1f} st</div></td>")
                else:
                    cells.append("<td></td>")
            parts.append(f"<tr><td><b>{style}</b><div class=m>{html.escape(INSTRUCT[style][:70])}</div></td>"
                         + "".join(cells) + "</tr>")
        parts.append("</table>")
    (OUT / "index.html").write_text("".join(parts), encoding="utf-8")
    print(f"\nwrote {OUT / 'index.html'}")


if __name__ == "__main__":
    if "--analyze" in sys.argv:
        rows = json.loads((OUT / "report.json").read_text(encoding="utf-8"))
        analyze(rows)
        page(rows)
    else:
        main()
