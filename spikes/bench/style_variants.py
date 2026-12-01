"""Bench for issue #3: which instruction wording moves Qwen's voice the most?

For each style, four wordings are rendered (2 speakers x 3 takes, English text):
    A  the current long English sentence (pointread/styles.py)
    B  short English attributes
    C  Chinese, the format of Qwen's own examples
    D  Chinese with "very" (特别 / 非常)
Each clip is measured (same features as style_matrix.py) and scored by its
distance from the neutral reading, in units of the typical take-to-take spread.

    out\\bench\\fastqwen\\Scripts\\python spikes\\bench\\style_variants.py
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

from pointread.styles import INSTRUCT  # noqa: E402
from style_matrix import FEATS, SR, TEXTS, features  # noqa: E402

OUT = ROOT / "out" / "bench" / "style_variants"
OUT.mkdir(parents=True, exist_ok=True)
TAKES = 3
SPEAKERS = ["Serena", "Ryan"]
VARIANTS = {
    "dreamy": {
        "A": INSTRUCT["dreamy"],
        "B": "Dreamy, soft, slow, airy voice.",
        "C": "用梦幻、轻柔、缓慢的语气说话，像在做白日梦一样",
        "D": "用特别梦幻、特别轻柔、非常缓慢的语气说话，像在做白日梦一样",
    },
    "sexy": {
        "A": INSTRUCT["sexy"],
        "B": "Low, slow, breathy, intimate, seductive voice.",
        "C": "用低沉、温柔、带气声的亲密语气慢慢地说",
        "D": "用非常低沉、非常温柔、带明显气声的亲密诱惑的语气慢慢地说",
    },
    "serious": {
        "A": INSTRUCT["serious"],
        "B": "Serious, firm, authoritative, measured voice.",
        "C": "用严肃、冷静、权威的语气说话，像新闻播音员",
        "D": "用非常严肃、非常冷静、特别权威的语气说话，像新闻播音员",
    },
    "engaging": {
        "A": INSTRUCT["engaging"],
        "B": "Lively, enthusiastic, expressive storyteller voice.",
        "C": "用生动、热情、富有表现力的讲故事的语气说话",
        "D": "用特别生动、非常热情、极富表现力的讲故事的语气说话",
    },
}


def render(model, spk, instruct, tag, rows):
    lname, text = TEXTS["en"]
    for take in range(TAKES):
        chunks = [np.asarray(a).reshape(-1) for a, sr, _ in model.generate_custom_voice_streaming(
            text=text, speaker=spk, language=lname, instruct=instruct or None, chunk_size=8)]
        audio = np.concatenate(chunks)
        name = f"{spk}_{tag}_t{take}.wav"
        sf.write(OUT / name, audio, SR)
        rows.append({"speaker": spk, "tag": tag, "take": take, "file": name, "instruct": instruct,
                     **features(audio, text)})


def main():
    model = FasterQwen3TTS.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice")
    model.warmup()
    for _ in model.generate_custom_voice_streaming(text="Ready.", speaker="Serena", language="English"):
        pass
    rows, t0 = [], time.time()
    for spk in SPEAKERS:
        render(model, spk, "", "neutral", rows)
        for style, vs in VARIANTS.items():
            for v, ins in vs.items():
                render(model, spk, ins, f"{style}-{v}", rows)
                print(f"  {spk} {style}-{v}  ({time.time() - t0:.0f} s)", flush=True)
    (OUT / "report.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    analyze(rows)


def analyze(rows):
    # typical take-to-take spread per feature, pooled over every setting
    spread = {}
    for f in FEATS:
        sds = []
        for key in {(r["speaker"], r["tag"]) for r in rows}:
            vals = [r[f] for r in rows if (r["speaker"], r["tag"]) == key]
            if len(vals) > 1:
                sds.append(statistics.pstdev(vals))
        spread[f] = max(statistics.mean(sds), 1e-6)
    best = {}
    for spk in SPEAKERS:
        base = {f: statistics.mean(r[f] for r in rows if r["speaker"] == spk and r["tag"] == "neutral") for f in FEATS}
        print(f"\n{spk}: distance from neutral (in take-to-take spreads; >2 = clearly different)")
        for style, vs in VARIANTS.items():
            scores = {}
            for v in vs:
                sel = [r for r in rows if r["speaker"] == spk and r["tag"] == f"{style}-{v}"]
                mean = {f: statistics.mean(r[f] for r in sel) for f in FEATS}
                dist = float(np.sqrt(sum(((mean[f] - base[f]) / spread[f]) ** 2 for f in FEATS)))
                top = sorted(FEATS, key=lambda f: -abs(mean[f] - base[f]) / spread[f])[:2]
                desc = ", ".join(f"{f} {mean[f] - base[f]:+.1f}" for f in top)
                scores[v] = dist
                print(f"  {style:9s} {v}: {dist:4.1f}   ({desc})")
            best.setdefault(style, []).append(scores)
    print("\nAverage over both speakers:")
    winners = {}
    for style, per_spk in best.items():
        avg = {v: statistics.mean(s[v] for s in per_spk) for v in per_spk[0]}
        winners[style] = max(avg, key=avg.get)
        print(f"  {style:9s} " + "  ".join(f"{v} {avg[v]:.1f}" for v in avg) + f"   -> {winners[style]}")
    (OUT / "winners.json").write_text(json.dumps(winners), encoding="utf-8")
    page(rows)


def page(rows):
    parts = ["<!doctype html><meta charset=utf-8><title>Style wordings</title><style>body{font:15px system-ui;"
             "max-width:1300px;margin:2rem auto}td,th{border:1px solid #8884;padding:.4rem;vertical-align:top}"
             "table{border-collapse:collapse}audio{width:180px;height:30px}.m{color:#888;font-size:12px}</style>"
             "<h1>Which wording makes the style audible?</h1>"]
    for spk in SPEAKERS:
        n = next(r for r in rows if r["speaker"] == spk and r["tag"] == "neutral")
        parts.append(f"<h2>{spk}</h2><p>neutral: <audio controls preload=none src='{n['file']}'></audio></p>"
                     "<table><tr><th>style</th><th>A long English</th><th>B short English</th>"
                     "<th>C Chinese</th><th>D Chinese, very</th></tr>")
        for style, vs in VARIANTS.items():
            cells = []
            for v, ins in vs.items():
                r = next(r for r in rows if r["speaker"] == spk and r["tag"] == f"{style}-{v}" and r["take"] == 0)
                cells.append(f"<td><audio controls preload=none src='{r['file']}'></audio>"
                             f"<div class=m>{html.escape(ins[:60])}</div></td>")
            parts.append(f"<tr><td><b>{style}</b></td>{''.join(cells)}</tr>")
        parts.append("</table>")
    (OUT / "index.html").write_text("".join(parts), encoding="utf-8")


if __name__ == "__main__":
    if "--analyze" in sys.argv:
        analyze(json.loads((OUT / "report.json").read_text(encoding="utf-8")))
    else:
        main()
