"""Build out/bench/index.html: every bench clip with a player, grouped for comparison.

    .venv\\Scripts\\python spikes\\bench\\build_report.py
"""
import html
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cases import INSTRUCT, OUT, REF_TEXT, RESULTS, STYLES, TEXTS  # noqa: E402

TEXT_TITLES = {"en_story": "English story", "en_news": "English news (numbers)", "fr_story": "French story"}


def load_rows():
    rows, meta = [], {}
    for f in sorted(RESULTS.glob("*/results.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        rows += data["rows"]
        meta[f.parent.name] = {k: v for k, v in data.items() if k != "rows"}
    return rows, meta


def player(row):
    return (f'<audio controls preload="none" src="{html.escape(row["file"])}"></audio>'
            f'<div class="m">RTF {row["rtf"]} · {row["audio_s"]} s</div>')


def main():
    rows, meta = load_rows()
    by_text = defaultdict(list)
    for r in rows:
        by_text[r["text_id"]].append(r)

    parts = [f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>PointRead: voice model comparison</title>
<style>
:root {{ color-scheme: light dark; --line: #8884; --muted: #888; }}
body {{ font: 15px/1.5 system-ui, sans-serif; max-width: 1400px; margin: 2rem auto; padding: 0 1rem; }}
h1 {{ margin-bottom: .2rem }} h2 {{ margin-top: 2.5rem; border-bottom: 1px solid var(--line); padding-bottom: .3rem }}
p.lead {{ color: var(--muted); margin-top: 0 }}
table {{ border-collapse: collapse; width: 100%; margin: .8rem 0 }}
th, td {{ border: 1px solid var(--line); padding: .45rem .55rem; vertical-align: top; text-align: left }}
th {{ font-weight: 600; font-size: 13px }}
td.style {{ font-weight: 600; white-space: nowrap }}
audio {{ width: 210px; height: 32px }}
.m {{ color: var(--muted); font-size: 12px }}
.text {{ font-style: italic; color: var(--muted) }}
.wrap {{ overflow-x: auto }}
code {{ font-size: 12px }}
</style>
<h1>Voice model comparison</h1>
<p class="lead">Same texts, same styles, every engine. RTF = synthesis time ÷ audio length on the RTX 4060
(below 1 = faster than real time; PointRead needs well below 0.5 to read without stalls).</p>
"""]

    # speed summary
    parts.append("<h2>Speed and memory</h2><table><tr><th>Model</th><th>Clips</th><th>Median RTF</th>"
                 "<th>Slowest RTF</th><th>Load (first run includes download) / peak GPU memory</th></tr>")
    by_model = defaultdict(list)
    for r in rows:
        by_model[r["model"]].append(r)
    for model, rs in by_model.items():
        rtfs = [r["rtf"] for r in rs if r["rtf"]]
        eng = meta.get(rs[0]["engine"], {})
        extra = ""
        if "loads" in eng:
            key = next((k for k in eng["loads"] if k.split("-")[-1].lower() in model.lower().replace(" ", "")
                        and "GPU" not in k), None)
            gpu = next((v for k, v in eng["loads"].items() if "GPU" in k and key and k.startswith(key)), None)
            extra = f"{eng['loads'].get(key, '?')} s / {gpu} GB" if key else ""
        elif "load_s" in eng:
            extra = f"{eng['load_s']} s / {eng.get('gpu_peak_gb')} GB"
        parts.append(f"<tr><td>{html.escape(model)}</td><td>{len(rs)}</td><td>{statistics.median(rtfs):.2f}</td>"
                     f"<td>{max(rtfs):.2f}</td><td>{extra}</td></tr>")
    parts.append("</table>")

    # reference clips
    refs = sorted((OUT / "refs").glob("*.wav"))
    if refs:
        parts.append("<h2>Reference clips (stand-ins for “your voice”)</h2>"
                     f'<p class="text">“{html.escape(REF_TEXT)}”</p><table><tr>')
        for f in refs:
            parts.append(f'<td><b>{f.stem}</b><br><audio controls preload="none" src="refs/{f.name}"></audio></td>')
        parts.append("</tr></table><p class='m'>ref_neutral is a synthetic Kokoro voice; ref_dreamy/ref_serious were "
                     "made by Qwen CustomVoice (Serena) to test whether a reference read in a style carries that "
                     "style into the clone.</p>")

    # per text: rows = style, columns = (model, voice)
    for tid, (lang, text) in TEXTS.items():
        rs = by_text.get(tid, [])
        if not rs:
            continue
        cols = []
        for r in rs:
            c = (r["model"], r["voice"])
            if c not in cols:
                cols.append(c)
        parts.append(f"<h2>{TEXT_TITLES.get(tid, tid)}</h2><p class='text'>“{html.escape(text)}”</p>"
                     "<div class='wrap'><table><tr><th>Style</th>")
        parts += [f"<th>{html.escape(m)}<br><span class='m'>{html.escape(v)}</span></th>" for m, v in cols]
        parts.append("</tr>")
        for style in STYLES:
            cells = []
            for c in cols:
                hit = next((r for r in rs if (r["model"], r["voice"]) == c and r["style"] == style), None)
                cells.append(f"<td>{player(hit)}</td>" if hit else "<td></td>")
            if any(c != "<td></td>" for c in cells):
                parts.append(f"<tr><td class='style'>{style}</td>{''.join(cells)}</tr>")
        parts.append("</table></div>")

    parts.append("<h2>Style instructions used</h2><table>")
    for style in STYLES:
        parts.append(f"<tr><td class='style'>{style}</td><td>{html.escape(INSTRUCT[style]) or '(none)'}</td></tr>")
    parts.append("</table><p class='m'>Chatterbox has no named styles: each style is approximated with its "
                 "exaggeration / cfg knobs (see the clip notes in results.json).</p>")
    out = OUT / "index.html"
    out.write_text("".join(parts), encoding="utf-8")
    print(f"wrote {out} ({len(rows)} clips)")


if __name__ == "__main__":
    main()
