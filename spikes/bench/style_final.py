"""Bench for issue #3's bar, with the wordings now in pointread/styles.py.

Both speakers, English and French, neutral + each style at subtle (0.2) and
strong (0.8), 3 takes. Checks: strong is clearly different from neutral
(distance > 2 take-to-take spreads) for every speaker and language, and subtle
is closer to neutral than strong. Also: do English pace words still work when
added to a Chinese style instruction? Writes out/bench/style_final/index.html.

    out\\bench\\fastqwen\\Scripts\\python spikes\\bench\\style_final.py
"""
import html
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from faster_qwen3_tts import FasterQwen3TTS  # noqa: E402

from pointread.styles import instruction, pace_words  # noqa: E402
from style_matrix import FEATS, SR, TEXTS, features  # noqa: E402

OUT = ROOT / "out" / "bench" / "style_final"
OUT.mkdir(parents=True, exist_ok=True)
TAKES = 3
SPEAKERS = ["Serena", "Ryan"]
STYLES = ["dreamy", "sexy", "serious", "engaging"]
model = None


def render(spk, lang, ins, tag, rows):
    lname, text = TEXTS[lang]
    for take in range(TAKES):
        chunks = [np.asarray(a).reshape(-1) for a, sr, _ in model.generate_custom_voice_streaming(
            text=text, speaker=spk, language=lname, instruct=ins or None, chunk_size=8)]
        audio = np.concatenate(chunks)
        name = f"{spk}_{lang}_{tag}_t{take}.wav"
        sf.write(OUT / name, audio, SR)
        rows.append({"speaker": spk, "lang": lang, "tag": tag, "take": take, "file": name, "instruct": ins,
                     **features(audio, text)})


def main():
    global model
    model = FasterQwen3TTS.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice")
    model.warmup()
    for _ in model.generate_custom_voice_streaming(text="Ready.", speaker="Serena", language="English"):
        pass
    rows, t0 = [], time.time()
    for spk in SPEAKERS:
        for lang in ("en", "fr"):
            render(spk, lang, "", "neutral", rows)
            for style in STYLES:
                for lvl, inten in (("subtle", 0.2), ("strong", 0.8)):
                    render(spk, lang, instruction(style, inten), f"{style}-{lvl}", rows)
            print(f"  {spk} {lang} done ({time.time() - t0:.0f} s)", flush=True)
    # pace words on top of a Chinese style instruction (Serena, English)
    for tag, ins in (("pace-none", instruction("dreamy", 0.8)),
                     ("pace-slow", instruction("dreamy", 0.8) + " " + pace_words(0.8)),
                     ("pace-fast", instruction("dreamy", 0.8) + " " + pace_words(1.3))):
        render("Serena", "en", ins, tag, rows)
    (OUT / "report.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    analyze(rows)


def analyze(rows):
    spread = {}
    for f in FEATS:
        sds = [statistics.pstdev([r[f] for r in rows if (r["speaker"], r["lang"], r["tag"]) == k])
               for k in {(r["speaker"], r["lang"], r["tag"]) for r in rows}]
        spread[f] = max(statistics.mean(sds), 1e-6)

    def mean(spk, lang, tag):
        sel = [r for r in rows if r["speaker"] == spk and r["lang"] == lang and r["tag"] == tag]
        return {f: statistics.mean(r[f] for r in sel) for f in FEATS}

    def dist(a, b):
        return float(np.sqrt(sum(((a[f] - b[f]) / spread[f]) ** 2 for f in FEATS)))

    ok_all, results = True, []
    print("\ndistance from neutral (take-to-take spreads; > 2 = clearly different): subtle / strong")
    for style in STYLES:
        line = []
        for spk in SPEAKERS:
            for lang in ("en", "fr"):
                base = mean(spk, lang, "neutral")
                d_sub, d_str = dist(mean(spk, lang, f"{style}-subtle"), base), dist(mean(spk, lang, f"{style}-strong"), base)
                clear, ordered = d_str > 2, d_sub < d_str
                ok_all &= clear
                results.append({"style": style, "speaker": spk, "lang": lang, "subtle": d_sub, "strong": d_str,
                                "clear": clear, "ordered": ordered})
                line.append(f"{spk[:1]}/{lang} {d_sub:3.1f}/{d_str:3.1f}{'' if clear else ' !'}{'' if ordered else ' ~'}")
        print(f"  {style:9s} " + "   ".join(line))
    n_ord = sum(r["ordered"] for r in results)
    print(f"\nstrong clearly different everywhere: {ok_all}; subtle < strong in {n_ord}/{len(results)} cases")
    durs = {t: statistics.mean(r["dur"] for r in rows if r["tag"] == t) for t in ("pace-none", "pace-slow", "pace-fast")}
    if durs["pace-none"]:
        print("pace words with a Chinese style instruction: slow {:.2f}x, fast {:.2f}x the length".format(
            durs["pace-slow"] / durs["pace-none"], durs["pace-fast"] / durs["pace-none"]))
    (OUT / "analysis.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    page(rows)


def page(rows):
    parts = ["<!doctype html><meta charset=utf-8><title>PointRead speaking styles</title><style>body{font:15px "
             "system-ui;max-width:1200px;margin:2rem auto}td,th{border:1px solid #8884;padding:.4rem}table{border-"
             "collapse:collapse}audio{width:200px;height:30px}</style><h1>Speaking styles: neutral, subtle, strong</h1>"
             "<p>Qwen3-TTS 1.7B CustomVoice. First take of each. Listen for: does each style sound clearly "
             "different from neutral, is strong stronger than subtle, and is the English/French accent unaffected?</p>"]
    for spk in SPEAKERS:
        for lang in ("en", "fr"):
            n = next(r for r in rows if r["speaker"] == spk and r["lang"] == lang and r["tag"] == "neutral" and r["take"] == 0)
            parts.append(f"<h2>{spk}, {'English' if lang == 'en' else 'French'}</h2>"
                         f"<p>neutral <audio controls preload=none src='{n['file']}'></audio></p>"
                         "<table><tr><th>style</th><th>subtle</th><th>strong</th></tr>")
            for style in STYLES:
                cells = "".join(
                    f"<td><audio controls preload=none src='{r['file']}'></audio></td>"
                    for lvl in ("subtle", "strong")
                    for r in [next(x for x in rows if x["speaker"] == spk and x["lang"] == lang
                                   and x["tag"] == f"{style}-{lvl}" and x["take"] == 0)])
                parts.append(f"<tr><td><b>{html.escape(style)}</b></td>{cells}</tr>")
            parts.append("</table>")
    (OUT / "index.html").write_text("".join(parts), encoding="utf-8")
    print(f"wrote {OUT / 'index.html'}")


if __name__ == "__main__":
    if "--analyze" in sys.argv:
        analyze(json.loads((OUT / "report.json").read_text(encoding="utf-8")))
    else:
        main()
