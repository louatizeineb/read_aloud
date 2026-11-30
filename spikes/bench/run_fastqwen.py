"""Bench: Qwen3-TTS through faster-qwen3-tts (CUDA graphs + streaming) on this GPU.

For each model: load + warm-up time, peak GPU memory, RAM, and for every
sentence the time to first audio (TTFA), speed vs real time, and whether
playback would ever run dry (a gap you'd hear) if chunks are played as they come.

    out\\bench\\fastqwen\\Scripts\\python spikes\\bench\\run_fastqwen.py [cv17] [base06] [base17]
"""
import gc
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import psutil  # noqa: E402
import soundfile as sf  # noqa: E402
import torch  # noqa: E402
from faster_qwen3_tts import FasterQwen3TTS  # noqa: E402

from cases import INSTRUCT, LANG_NAMES, REF_TEXT, REFS, RESULTS, TEXTS  # noqa: E402

OUT = RESULTS / "fastqwen"
OUT.mkdir(parents=True, exist_ok=True)
PROC = psutil.Process()

MODELS = {
    "cv17": ("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice", "custom"),
    "base06": ("Qwen/Qwen3-TTS-12Hz-0.6B-Base", "clone"),
    "base17": ("Qwen/Qwen3-TTS-12Hz-1.7B-Base", "clone"),
}
which = sys.argv[1:] or list(MODELS)


def stream(model, kind, text, lang, chunk_size, style):
    """Run one streaming generation; return timing and the audio."""
    t0 = time.perf_counter()
    if kind == "custom":
        gen = model.generate_custom_voice_streaming(text=text, speaker="Serena", language=LANG_NAMES[lang],
                                                    instruct=INSTRUCT[style] or None, chunk_size=chunk_size)
    else:
        gen = model.generate_voice_clone_streaming(text=text, language=LANG_NAMES[lang],
                                                   ref_audio=str(REFS / "ref_neutral.wav"), ref_text=REF_TEXT,
                                                   chunk_size=chunk_size)
    chunks, arrivals, sr = [], [], 24000
    for audio, sr, _timing in gen:
        arrivals.append(time.perf_counter() - t0)
        chunks.append(np.asarray(audio, dtype=np.float32).reshape(-1))
    total = time.perf_counter() - t0
    audio = np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
    dur = len(audio) / sr
    # Playback starts when the first chunk arrives. A gap happens when a chunk
    # arrives after the previous audio has finished playing.
    play_end, gaps, gap_s = arrivals[0] if arrivals else 0.0, 0, 0.0
    for t_arr, c in zip(arrivals, chunks):
        if t_arr > play_end + 1e-3:
            gaps += 1
            gap_s += t_arr - play_end
            play_end = t_arr
        play_end += len(c) / sr
    return {"ttfa_ms": round(arrivals[0] * 1000) if arrivals else None, "total_s": round(total, 2),
            "audio_s": round(dur, 2), "rtf": round(total / dur, 3) if dur else None,
            "x_realtime": round(dur / total, 2) if total else None, "chunks": len(chunks),
            "gaps": gaps,
            "gap_s": round(gap_s, 2)}, audio, sr


report = {}
for key in which:
    repo, kind = MODELS[key]
    gc.collect()
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    rss0 = PROC.memory_info().rss
    t = time.perf_counter()
    model = FasterQwen3TTS.from_pretrained(repo)
    load_s = time.perf_counter() - t
    t = time.perf_counter()
    model.warmup()
    # first real call also captures graphs for the prompt shape: do one throwaway
    stream(model, kind, "Warm up sentence for graph capture.", "en", 8, "neutral")
    warm_s = time.perf_counter() - t
    rows = []
    for tid, (lang, text) in TEXTS.items():
        for chunk_size in (8, 12):
            style = "dreamy" if kind == "custom" and tid == "en_story" else "neutral"
            r, audio, sr = stream(model, kind, text, lang, chunk_size, style)
            r.update(text_id=tid, chunk_size=chunk_size, style=style)
            rows.append(r)
            sf.write(OUT / f"{key}__{tid}__c{chunk_size}__{style}.wav", audio, sr)
            print(f"{key:7s} {tid:9s} chunk {chunk_size:2d}  TTFA {r['ttfa_ms']:5d} ms  "
                  f"{r['x_realtime']:4.2f}x real time (RTF {r['rtf']:.2f})  gaps {r['gaps']} ({r['gap_s']} s)",
                  flush=True)
    report[key] = {"model": repo, "load_s": round(load_s, 1), "warmup_s": round(warm_s, 1),
                   "gpu_peak_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2),
                   "gpu_reserved_gb": round(torch.cuda.max_memory_reserved() / 1e9, 2),
                   "ram_mb": round(PROC.memory_info().rss / 2**20), "ram_added_mb": round((PROC.memory_info().rss - rss0) / 2**20),
                   "rows": rows}
    print(f"{key}: load {load_s:.1f}s, warm-up {warm_s:.1f}s, GPU peak {report[key]['gpu_peak_gb']} GB "
          f"(reserved {report[key]['gpu_reserved_gb']} GB), process RAM {report[key]['ram_mb']} MB", flush=True)
    model = None
    gc.collect()
    torch.cuda.empty_cache()
(OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
